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
    enabled: true
    source:
      type: git
      url: https://github.com/dgreid/crosvm.git
      branch: topic/block-speed
  - name: vhost-user-hotplug
    enabled: true
    source:
      type: git
      url: https://github.com/dgreid/crosvm.git
      branch: topic/vhost-user-hotplug
  - name: mesa-seccomp
    enabled: true
    source:
      type: git
      url: https://github.com/dummyforgtv-cyber/crosvm.git
      branch: topic/mesa-seccomp
```

- `name`: branch becomes `feature/<name>`. Letters, digits, `. _ -`.
- `enabled`: default true. Disabled entries are listed in the summary but not fetched or merged.
- Gerrit source: `change` is the top CL. The latest patchset is resolved via the Gerrit REST API,
  and every commit from the merge-base with upstream up to that patchset is replayed, so the whole
  stack comes along.
- Git source: `url` and `branch`.
- Optional `base`: commit where the feature starts, if the merge-base with upstream is wrong (for
  example a stack that contains merges from upstream).

With all four entries enabled, the integration commit is an octopus merge with five parents:
`upstream`, `feature/uring-cancel`, `feature/block-speed`, `feature/vhost-user-hotplug` and
`feature/mesa-seccomp`.

To add a feature, add an entry on `stack-config` and push. That push triggers restack.

## Restack (`.github/workflows/restack.yml`, `tools/restack.py`)

Runs daily at 14:17 UTC (6:17 AM PST), on `workflow_dispatch`, and on pushes to `stack-config`.

1. Fast-forward `upstream` from Gerrit (falls back to the GitHub mirror `google/crosvm`).
1. Refresh each enabled feature from its source.
1. Replay the feature commits onto `upstream` (cherry-pick of the stack range, which unlike
   `git rebase` keeps patches that upstream already contains) and push `feature/<name>`.
1. Build the integration commit on `upstream` with `git merge --no-ff <all feature heads>`. With one
   feature this is an ordinary two-parent merge; with two or more it is an octopus merge. If the
   octopus fails, features are merged one at a time with `rerere` enabled. A feature that still
   conflicts is left out.
1. Add the tooling commit and force-push `master` (`--force-with-lease`). The tooling commit also
   regenerates the status section at the top of README.md, between `<!-- stack-status:start -->` and
   `<!-- stack-status:end -->`, preserving upstream's README below it.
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
- `linux_x86_64`: `./tools/presubmit --no-delta --no-parallel linux_x86_64` (clippy, builds and unit
  tests), the same group as the linux_x86_64 builder. `/dev/kvm` is not passed to this job, so the
  VM integration tests are skipped here and run in `vm_integration` instead. Blocking.
- `vm_integration`: `./tools/run_tests --verbose --platform x86_64 --dut=vm --no-unit-tests` with
  `/dev/kvm`. This is the VM integration suite, including the e2e tests. Informational
  (`continue-on-error: true`): a failure is visible on the job but does not fail the run.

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
- VM integration tests are flaky on GitHub-hosted runners. Guests stall (guest kernel RCU stall
  warnings, `Failed to read response from guest` / `closure timed out`), and batches of unrelated
  e2e tests fail or time out. Of the completed `linux_x86_64` jobs that ran the VM tests, some
  passed and some failed on the same commits, on both `master` and `feature/uring-cancel`. Capping
  nextest at 2 test threads (`test-threads = 2` in `.config/nextest.toml`, workspace only) reduced
  the damage but did not stop it: `feature/uring-cancel` still failed `pmem_ext2`,
  `pmem_ext2_manyfiles` and three `vhost_user_console_*` tests, all of which passed on an earlier
  run of the same commit. So the VM suite moved to the separate `vm_integration` job, which is
  informational. Unit tests, clippy and builds stay blocking in `linux_x86_64`.
