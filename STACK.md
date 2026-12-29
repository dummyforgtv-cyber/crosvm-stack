# crosvm-stack

An upstream mirror of [crosvm](https://chromium.googlesource.com/crosvm/crosvm) plus a continuously
rebuilt integration branch: every enabled pending feature branch, rebased onto current upstream and
combined with an octopus merge.

## Branches

| branch             | contents                                                                                                                                                    |
| ------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `upstream`         | Exact fast-forward mirror of Gerrit `main`. Never modified otherwise; restack refuses a non-fast-forward.                                                   |
| `feature/<name>`   | One branch per enabled feature, refreshed from its source and rebased onto `upstream` on every run. Force-pushed with `--force-with-lease`.                 |
| `master` (default) | `upstream` + octopus merge of all enabled features that rebased and merged cleanly, plus one tooling commit on top. Regenerated and force-pushed every run. |
| `stack-config`     | Source of truth for `stack.yaml`, `STACK.md`, `tools/restack.py` and `.github/workflows/`. Edit configuration here.                                         |
| `rerere-cache`     | Saved `git rerere` conflict resolutions, used by the sequential-merge fallback. Created on first use.                                                       |

### Why a tooling commit on `master`

Scheduled workflows only run from the default branch, and the default branch here is the regenerated
`master`. So the workflows, README and script cannot live only on `stack-config`. Instead,
`stack-config` is the source of truth, and every restack copies those files onto `master` as a final
commit (`stack: tooling from stack-config@...`). Changes pushed to `master` directly are overwritten
on the next run. `master` stays browsable and CI on `master` sees the same workflow files.

## Configuration: `stack.yaml`

```yaml
upstream:
  url: https://chromium.googlesource.com/crosvm/crosvm
  fallback_url: https://github.com/google/crosvm.git
  branch: main

features:
  - name: uring-cancel
    enabled: true
    source:
      type: gerrit
      change: 9053346      # top CL of the stack
  - name: block-speed
    enabled: false
    source:
      type: git
      url: https://github.com/dgreid/crosvm.git
      branch: topic/block-speed
```

- `name`: branch becomes `feature/<name>`. Letters, digits, `. _ -`.
- `enabled`: default true. Disabled entries are listed in the summary but not fetched or merged.
- Gerrit source: `change` is the top CL. The latest patchset is resolved via the Gerrit REST API,
  and every commit from the merge-base with upstream up to that patchset is replayed, so the whole
  stack comes along.
- Git source: `url` and `branch`.
- Optional `base`: commit where the feature starts, if the merge-base with upstream is wrong (for
  example a stack that contains merges from upstream).

To add a feature, add an entry on `stack-config` and push. That push triggers restack.

## Restack (`.github/workflows/restack.yml`, `tools/restack.py`)

Runs every 3 hours, on `workflow_dispatch`, and on pushes to `stack-config`.

1. Fast-forward `upstream` from Gerrit (falls back to the GitHub mirror `google/crosvm`).
1. Refresh each enabled feature from its source.
1. Replay the feature commits onto `upstream` (cherry-pick of the stack range, which unlike
   `git rebase` keeps patches that upstream already contains) and push `feature/<name>`.
1. Build the integration commit on `upstream` with `git merge --no-ff <all feature heads>`. With one
   feature this is an ordinary two-parent merge; with two or more it is an octopus merge. If the
   octopus fails, features are merged one at a time with `rerere` enabled. A feature that still
   conflicts is left out.
1. Add the tooling commit and force-push `master` (`--force-with-lease`).
1. Open or update an issue labeled `restack-conflict` for each feature that failed to rebase or
   merge; close it when the feature succeeds again.
1. Write a job summary with the upstream SHA, each feature's SHA and status, and the `master` SHA.
1. Call the CI workflow for `master` and each refreshed feature branch, because pushes made with
   `GITHUB_TOKEN` do not trigger workflows.

Run it locally from a dedicated clone (it checks out commits and detaches HEAD):

```
pip install pyyaml
GH_TOKEN=... python3 tools/restack.py --dry-run --no-issues
```

## CI (`.github/workflows/ci.yml`)

Runs on pushes to `master` and `feature/*`, on pull requests, and when called by restack. Jobs run
inside the crosvm dev container (`gcr.io/crosvm-infra/crosvm_dev`, version from
`tools/impl/dev_container/version`), with submodules checked out recursively:

- `health_checks`: `./tools/presubmit --no-delta --no-parallel health_checks` (format, clippy-free
  checks, cargo doc, python checks), the same group as crosvm's health_check builder.
- `linux_x86_64`: `./tools/presubmit --no-delta --no-parallel linux_x86_64` (clippy, builds, unit
  tests, and VM integration tests when `/dev/kvm` is writable), the same group as the linux_x86_64
  builder.

### CI notes

- Both presubmit groups run with `--no-parallel`. crosvm's parallel presubmit runner
  (`tools/impl/presubmit.py`, `execute_tasks_parallel`) submits
  `executor.submit(lambda: t.execute())` in a comprehension. The lambda looks up `t` when the worker
  thread runs it, not when it is submitted, so a task that starts late runs whichever check the loop
  variable points at by then (usually the last one). Checks that no worker picks up in time never
  start. They are reported as "did not finish" with no logs, and the job fails. On the first run
  this hit `mdbook`, `markdown_format`, `line_endings` and `file_ends_with_newline` on both `master`
  and `feature/uring-cancel`. The serial runner (`--no-parallel`) does not have this bug. No check
  is skipped.
- `tools/restack.py` carries the ChromiumOS copyright header and is black-formatted because the
  tooling commit on `master` is checked by the copyright, python_format and python_types checks. The
  `yaml` import has type-ignore comments because the dev container has no PyYAML stubs.
- Before `linux_x86_64`, CI appends `test-threads = 2` to `.config/nextest.toml` in the workspace
  only. On GitHub-hosted runners the VM e2e tests were flaky at the default parallelism: guests
  stalled (guest kernel RCU stall warnings, `closure timed out`) and batches of unrelated e2e tests
  failed or timed out. Across the first three runs, 3 of 5 completed `linux_x86_64` jobs failed this
  way, on `master` and on `feature/uring-cancel` alike. The same commits passed on other runs.
  `run_tests` copies `.config/nextest.toml` into the integration test package, so the limit applies
  inside the test VM. Unit tests, clippy and builds stay blocking, and so does e2e.
