#!/usr/bin/env python3
# Copyright 2026 The ChromiumOS Authors
# Use of this source code is governed by a BSD-style license that can be
# found in the LICENSE file.

"""Continuously rebase crosvm feature branches onto upstream and rebuild master.

Branch model (see STACK.md):
  upstream      exact fast-forward mirror of Gerrit crosvm main
  feature/<n>   each enabled feature, refreshed from its source and rebased onto upstream
  master        upstream + octopus merge of all enabled features, plus a tooling commit
  stack-config  source of truth for stack.yaml, STACK.md, tools/restack.py, workflows
  rerere-cache  persisted git rerere conflict resolutions

Run locally from a clone of the stack repo (it checks out commits; use a dedicated clone):
  python3 tools/restack.py [--dry-run] [--no-issues]
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

try:
    import yaml  # type: ignore[import-untyped]
except ImportError:  # pragma: no cover
    yaml = None  # type: ignore[assignment]

CONFIG_BRANCH = "stack-config"
RERERE_BRANCH = "rerere-cache"
UPSTREAM_BRANCH = "upstream"
MAIN_BRANCH = "master"
TOOLING_PATHS = ["stack.yaml", "STACK.md", "tools/restack.py", ".github/workflows"]
ISSUE_LABEL = "restack-conflict"
GERRIT_HOST = "https://chromium-review.googlesource.com"
GERRIT_GIT = "https://chromium.googlesource.com"

DRY_RUN = False


def log(msg):
    print(f"[restack] {msg}", flush=True)


def git(*args, check=True):
    res = subprocess.run(
        ["git", *args], text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE
    )
    if check and res.returncode != 0:
        raise RuntimeError(
            f"git {' '.join(args)} failed ({res.returncode}):\n{res.stdout}\n{res.stderr}"
        )
    return res


def out(*args):
    return git(*args).stdout.strip()


def rev(ref):
    r = git("rev-parse", "--verify", "-q", ref + "^{commit}", check=False)
    return r.stdout.strip() if r.returncode == 0 else None


def is_ancestor(a, b):
    return git("merge-base", "--is-ancestor", a, b, check=False).returncode == 0


def remote_ref(remote, branch):
    return rev(f"refs/remotes/{remote}/{branch}")


def push(remote, src, dst_branch, lease_expected):
    """Push src to dst_branch with --force-with-lease against the value fetched at start."""
    if DRY_RUN:
        log(f"dry-run: would push {out('rev-parse', '--short', src)} -> {dst_branch}")
        return
    git(
        "push",
        f"--force-with-lease=refs/heads/{dst_branch}:{lease_expected or ''}",
        remote,
        f"{src}:refs/heads/{dst_branch}",
    )
    log(f"pushed {dst_branch} <- {out('rev-parse', '--short', src)}")


def parse_config(text):
    if yaml is not None:
        return yaml.safe_load(text)
    return json.loads(text)


def http_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "crosvm-stack-restack"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        body = resp.read().decode()
    if body.startswith(")]}'"):
        body = body.split("\n", 1)[1]
    return json.loads(body)


def fetch_feature_source(feat):
    src = feat["source"]
    kind = src["type"]
    if kind == "gerrit":
        project = src.get("project", "crosvm/crosvm")
        change = int(src["change"])
        quoted = urllib.request.quote(project, safe="")
        info = http_json(
            f"{GERRIT_HOST}/changes/{quoted}~{change}?o=CURRENT_REVISION&o=ALL_REVISIONS"
        )
        cur = info["current_revision"]
        ps = info["revisions"][cur]["_number"]
        ref = f"refs/changes/{change % 100:02d}/{change}/{ps}"
        url = src.get("git", f"{GERRIT_GIT}/{project}")
        git("fetch", "--no-tags", url, f"+{ref}:refs/restack/src")
        tip = rev("refs/restack/src")
        if tip != cur:
            raise RuntimeError(
                f"fetched {tip} but Gerrit reports current revision {cur}"
            )
        return tip, f"Gerrit {change} ps{ps} ({info.get('status')})"
    if kind == "git":
        url = src["url"]
        branch = src["branch"]
        git("fetch", "--no-tags", url, f"+refs/heads/{branch}:refs/restack/src")
        return rev("refs/restack/src"), f"{url} {branch}"
    raise RuntimeError(f"unknown source type {kind!r}")


def feature_base(tip, upstream, explicit_base):
    """Commit the feature stack sits on: merge-base with upstream unless config sets base."""
    if explicit_base:
        base = rev(str(explicit_base))
        if not base:
            raise RuntimeError(f"configured base {explicit_base} not found")
        if not is_ancestor(base, tip):
            raise RuntimeError(
                f"configured base {explicit_base} is not an ancestor of the feature tip"
            )
        return base
    return out("merge-base", tip, upstream)


def replay(base, tip, onto):
    """Replay base..tip onto onto. Returns (new_tip, None) or (None, error)."""
    if out("rev-list", "--merges", f"{base}..{tip}"):
        return (
            None,
            "feature range contains merge commits; set an explicit base or linearize",
        )
    git("checkout", "-q", "--detach", onto)
    r = git("cherry-pick", "--no-gpg-sign", f"{base}..{tip}", check=False)
    if r.returncode != 0:
        conflicts = out("diff", "--name-only", "--diff-filter=U")
        git("cherry-pick", "--abort", check=False)
        git("reset", "-q", "--hard")
        if conflicts:
            return None, "rebase conflict in: " + ", ".join(conflicts.splitlines())
        return (
            None,
            "cherry-pick failed: " + (r.stderr.strip().splitlines() or ["?"])[-1],
        )
    return out("rev-parse", "HEAD"), None


def restore_rerere(remote):
    git_dir = Path(out("rev-parse", "--absolute-git-dir"))
    rr = git_dir / "rr-cache"
    if rr.exists():
        shutil.rmtree(rr)
    rr.mkdir(parents=True)
    if remote_ref(remote, RERERE_BRANCH):
        archive = subprocess.run(
            ["git", "archive", f"refs/remotes/{remote}/{RERERE_BRANCH}"],
            stdout=subprocess.PIPE,
            check=True,
        )
        subprocess.run(["tar", "-x", "-C", str(rr)], input=archive.stdout, check=True)
        log(f"restored rerere cache from {RERERE_BRANCH}")
    git("config", "rerere.enabled", "true")
    git("config", "rerere.autoupdate", "true")
    return rr


def save_rerere(remote, rr):
    if not any(rr.iterdir()):
        log("rerere cache empty; not saving")
        return
    with tempfile.TemporaryDirectory() as td:
        env = dict(os.environ, GIT_INDEX_FILE=str(Path(td) / "index"))
        subprocess.run(
            ["git", "--work-tree", str(rr), "add", "-A", "-f", "."],
            cwd=rr,
            env=env,
            check=True,
        )
        tree = subprocess.run(
            ["git", "write-tree"],
            env=env,
            stdout=subprocess.PIPE,
            text=True,
            check=True,
        ).stdout.strip()
    parent = remote_ref(remote, RERERE_BRANCH)
    if parent and out("rev-parse", f"{parent}^{{tree}}") == tree:
        log("rerere cache unchanged")
        return
    args = ["commit-tree", tree, "-m", "stack: rerere cache"]
    if parent:
        args += ["-p", parent]
    push(remote, out(*args), RERERE_BRANCH, parent)


def merge_in_progress():
    return (Path(out("rev-parse", "--absolute-git-dir")) / "MERGE_HEAD").exists()


def unresolved():
    return [p for p in out("diff", "--name-only", "--diff-filter=U").splitlines() if p]


def try_merge(feature_sha, message):
    r = git("merge", "--no-ff", "--no-edit", "-m", message, feature_sha, check=False)
    if r.returncode == 0:
        return True, None
    left = unresolved()
    if merge_in_progress() and not left:
        git("commit", "--no-edit", "--no-gpg-sign")
        return True, "resolved by rerere"
    conflicts = (
        ", ".join(left) or (r.stderr.strip().splitlines() or ["merge failed"])[-1]
    )
    git("merge", "--abort", check=False)
    git("reset", "-q", "--hard")
    return False, conflicts


def build_main(upstream, included):
    """included: list of (name, sha). Returns (sha, strategy, dropped{name: reason})."""
    git("checkout", "-q", "--detach", upstream)
    if not included:
        return upstream, "upstream only (no features merged)", {}
    if len(included) == 1:
        name, sha = included[0]
        ok, why = try_merge(sha, f"stack: merge {name} into upstream")
        if ok:
            return out("rev-parse", "HEAD"), "single-feature --no-ff merge", {}
        return (
            upstream,
            "feature failed to merge; master = upstream",
            {name: f"merge conflict: {why}"},
        )
    names = " ".join(n for n, _ in included)
    r = git(
        "merge",
        "--no-ff",
        "--no-edit",
        "-m",
        f"stack: octopus merge of {names}",
        *[sha for _, sha in included],
        check=False,
    )
    if r.returncode == 0:
        return out("rev-parse", "HEAD"), "octopus", {}
    log("octopus merge failed; falling back to sequential merges with rerere")
    git("merge", "--abort", check=False)
    git("reset", "-q", "--hard", upstream)
    dropped = {}
    for name, sha in included:
        ok, why = try_merge(sha, f"stack: merge {name} into upstream")
        if ok:
            if why:
                log(f"{name}: {why}")
        else:
            dropped[name] = f"merge conflict: {why}"
            log(f"{name}: merge conflict: {why}")
    return (
        out("rev-parse", "HEAD"),
        "sequential merges with rerere (octopus failed)",
        dropped,
    )


def overlay_tooling(remote, main_sha):
    cfg = remote_ref(remote, CONFIG_BRANCH)
    if not cfg:
        raise RuntimeError(f"{CONFIG_BRANCH} branch not found on {remote}")
    git("checkout", "-q", "--detach", main_sha)
    existing = out("ls-tree", "-r", "--name-only", main_sha).splitlines()
    for p in TOOLING_PATHS:
        clash = [e for e in existing if e == p or e.startswith(p + "/")]
        if clash:
            raise RuntimeError(
                f"upstream contains {clash[0]}, which collides with stack tooling"
            )
    present = [p for p in TOOLING_PATHS if out("ls-tree", "--name-only", cfg, "--", p)]
    git("checkout", cfg, "--", *present)
    git("add", "-f", "--", *present)
    tree = out("write-tree")
    commit = out(
        "commit-tree",
        tree,
        "-p",
        main_sha,
        "-m",
        f"stack: tooling from {CONFIG_BRANCH}@{cfg[:12]}\n\n"
        "Adds stack.yaml, STACK.md, tools/restack.py and workflows on top of the\n"
        "regenerated integration branch. Edit them on stack-config, not here.",
    )
    return commit


def gh_available():
    return shutil.which("gh") is not None and bool(
        os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    )


def gh(*args, check=True):
    res = subprocess.run(
        ["gh", *args], text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE
    )
    if check and res.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args)} failed: {res.stderr}")
    return res.stdout.strip()


def sync_issues(repo, failures, successes):
    if DRY_RUN:
        return
    gh(
        "label",
        "create",
        ISSUE_LABEL,
        "--repo",
        repo,
        "--color",
        "d73a4a",
        "--description",
        "Feature failed to rebase or merge during restack",
        check=False,
    )
    existing = json.loads(
        gh(
            "issue",
            "list",
            "--repo",
            repo,
            "--label",
            ISSUE_LABEL,
            "--state",
            "open",
            "--limit",
            "200",
            "--json",
            "number,title",
        )
        or "[]"
    )
    by_name = {}
    for i in existing:
        m = re.match(r"restack-conflict: (\S+)", i["title"])
        if m:
            by_name[m.group(1)] = i["number"]
    for name, detail in failures.items():
        title = f"restack-conflict: {name}"
        body = (
            f"Feature {name} failed during restack.\n\n{detail}\n\n"
            f"Run: {os.environ.get('RUN_URL', 'local')}"
        )
        if name in by_name:
            gh("issue", "edit", str(by_name[name]), "--repo", repo, "--body", body)
            log(f"updated issue #{by_name[name]} for {name}")
        else:
            url = gh(
                "issue",
                "create",
                "--repo",
                repo,
                "--title",
                title,
                "--label",
                ISSUE_LABEL,
                "--body",
                body,
            )
            log(f"opened issue for {name}: {url}")
    for name in successes:
        if name in by_name and name not in failures:
            gh(
                "issue",
                "close",
                str(by_name[name]),
                "--repo",
                repo,
                "--comment",
                f"{name} rebased and merged cleanly again.",
            )
            log(f"closed issue #{by_name[name]} for {name}")


def main():
    global DRY_RUN
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument(
        "--remote", default="origin", help="remote holding the stack branches"
    )
    ap.add_argument(
        "--config",
        default=None,
        help="local config file (default: stack.yaml on stack-config)",
    )
    ap.add_argument(
        "--dry-run",
        action="store_true",
        help="do everything except push and issue changes",
    )
    ap.add_argument("--no-issues", action="store_true")
    ap.add_argument(
        "--repo",
        default=os.environ.get("GITHUB_REPOSITORY"),
        help="owner/repo for issues",
    )
    ap.add_argument("--summary", default=os.environ.get("GITHUB_STEP_SUMMARY"))
    args = ap.parse_args()
    DRY_RUN = args.dry_run
    remote = args.remote

    git(
        "config", "user.name", os.environ.get("GIT_AUTHOR_NAME", "crosvm-stack restack")
    )
    git(
        "config",
        "user.email",
        os.environ.get("GIT_AUTHOR_EMAIL", "crosvm-stack@users.noreply.github.com"),
    )

    git("fetch", "--no-tags", remote, f"+refs/heads/*:refs/remotes/{remote}/*")

    if args.config:
        cfg = parse_config(Path(args.config).read_text())
    else:
        cfg_sha = remote_ref(remote, CONFIG_BRANCH)
        if not cfg_sha:
            sys.exit(f"no {CONFIG_BRANCH} branch on {remote}")
        cfg = parse_config(out("show", f"{cfg_sha}:stack.yaml"))

    up_cfg = cfg.get("upstream", {}) or {}
    up_url = up_cfg.get("url", f"{GERRIT_GIT}/crosvm/crosvm")
    up_fallback = up_cfg.get("fallback_url")
    up_branch = up_cfg.get("branch", "main")

    # 1. upstream mirror
    up_src = up_url
    try:
        git(
            "fetch",
            "--no-tags",
            up_url,
            f"+refs/heads/{up_branch}:refs/restack/upstream",
        )
    except RuntimeError as e:
        if not up_fallback:
            raise
        log(f"fetch from {up_url} failed, trying fallback {up_fallback}: {e}")
        git(
            "fetch",
            "--no-tags",
            up_fallback,
            f"+refs/heads/{up_branch}:refs/restack/upstream",
        )
        up_src = up_fallback
    upstream = rev("refs/restack/upstream")
    old_upstream = remote_ref(remote, UPSTREAM_BRANCH)
    if (
        old_upstream
        and old_upstream != upstream
        and not is_ancestor(old_upstream, upstream)
    ):
        sys.exit(
            f"{up_src} {up_branch} is not a fast-forward of mirror {old_upstream[:12]}; refusing"
        )
    if old_upstream != upstream:
        push(remote, upstream, UPSTREAM_BRANCH, old_upstream)
    else:
        log("upstream unchanged")
    log(f"upstream = {upstream} (from {up_src})")

    rr = restore_rerere(remote)

    results = []
    included = []
    failures = {}
    successes = {}

    # 2-3. refresh and rebase each enabled feature
    for feat in cfg.get("features", []) or []:
        name = feat["name"]
        if not re.fullmatch(r"[A-Za-z0-9._-]+", name):
            sys.exit(f"invalid feature name {name!r}")
        branch = f"feature/{name}"
        enabled = bool(feat.get("enabled", True))
        res = {"name": name, "branch": branch, "enabled": enabled}
        results.append(res)
        if not enabled:
            res["status"] = "disabled"
            continue
        old_feature = remote_ref(remote, branch)
        try:
            tip, desc = fetch_feature_source(feat)
            res["source"] = desc
            res["source_sha"] = tip
            base = feature_base(tip, upstream, feat.get("base"))
            res["base"] = base
            count = int(out("rev-list", "--count", f"{base}..{tip}"))
            res["commits"] = count
            if count == 0:
                raise RuntimeError("no commits on top of upstream (already merged?)")
            if is_ancestor(upstream, tip) and not feat.get("base"):
                # Already based on current upstream: keep the source commits unchanged.
                new_tip, err = tip, None
            else:
                new_tip, err = replay(base, tip, upstream)
            if err:
                res["status"] = "rebase-failed"
                res["detail"] = err
                failures[name] = f"{desc}\n{err}"
                log(f"{name}: {err}")
                continue
            res["sha"] = new_tip
            if old_feature != new_tip:
                push(remote, new_tip, branch, old_feature)
            else:
                log(f"{branch} unchanged")
            res["status"] = "rebased"
            included.append((name, new_tip))
        except Exception as e:
            res["status"] = "error"
            res["detail"] = str(e).replace("\n", " ")
            failures[name] = str(e)
            log(f"{name}: error: {e}")
            git("cherry-pick", "--abort", check=False)

    # 4. build master
    main_sha, strategy, dropped = build_main(upstream, included)
    for name, why in dropped.items():
        failures[name] = why
        for r in results:
            if r["name"] == name:
                r["status"] = "merge-failed"
                r["detail"] = why
    merged_names = [n for n, _ in included if n not in dropped]
    for n in merged_names:
        successes[n] = True
        for r in results:
            if r["name"] == n:
                r["status"] = "merged"
    parents = out("rev-list", "--parents", "-n", "1", main_sha).split()[1:]
    log(f"integration commit {main_sha} via {strategy}; parents={len(parents)}")

    # 5. tooling commit + push master
    final_main = overlay_tooling(remote, main_sha)
    old_main = remote_ref(remote, MAIN_BRANCH)
    skip = False
    if old_main:
        old_parents = out("rev-list", "--parents", "-n", "1", old_main).split()[1:]
        if (
            out("rev-parse", f"{old_main}^{{tree}}")
            == out("rev-parse", f"{final_main}^{{tree}}")
            and old_parents
            and old_parents[0] == main_sha
        ):
            skip = True
    if skip:
        log("master unchanged; not pushing")
        final_main = old_main
    else:
        push(remote, final_main, MAIN_BRANCH, old_main)

    save_rerere(remote, rr)

    # 6. issues
    if not args.no_issues and args.repo and gh_available():
        try:
            sync_issues(args.repo, failures, successes)
        except Exception as e:
            log(f"issue sync failed: {e}")
    elif failures:
        log(f"failures (issues not synced): {failures}")

    # 7. summary
    lines = [
        "## Restack summary",
        "",
        f"- upstream: {upstream} (from {up_src})",
        f"- master: {final_main}" + (" (unchanged, not pushed)" if skip else ""),
        f"- integration commit: {main_sha} via {strategy} ({len(parents)} parents)",
        f"- merged features: {', '.join(merged_names) or 'none'}",
        "",
        "| feature | enabled | source | source SHA | feature branch SHA | commits | status |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in results:
        detail = f": {r['detail']}" if r.get("detail") else ""
        lines.append(
            f"| {r['name']} | {'yes' if r['enabled'] else 'no'} | {r.get('source', '')} | "
            f"{r.get('source_sha', '')[:12]} | {r.get('sha', '')[:12]} | {r.get('commits', '')} | "
            f"{r['status']}{detail} |"
        )
    summary = "\n".join(lines)
    print(summary)
    if args.summary:
        with open(args.summary, "a") as f:
            f.write(summary + "\n")

    ci_refs = [MAIN_BRANCH] + [r["branch"] for r in results if r.get("sha")]
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            f.write(f"main_sha={final_main}\n")
            f.write(f"upstream_sha={upstream}\n")
            f.write(f"ci_refs={json.dumps(ci_refs)}\n")
            f.write(f"had_failures={'true' if failures else 'false'}\n")


if __name__ == "__main__":
    main()
