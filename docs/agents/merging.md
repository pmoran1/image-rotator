# Branches, checks and merging

## Pushing

- Run `scripts/setup` once per clone to install the local push guard.
- Work on a `feature/` or `fix/` branch. Open a pull request that names its issue, such as `Closes #2`.
- Push directly to `main` only at the owner's request. Use `ALLOW_MAIN=1 git push` for that push.
- Keep the owner's Photos, videos and databases outside Git. Store synthetic media fixtures under `tests/fixtures/`.

## Merging

When the owner asks for a merge, run `scripts/merge-pr <number>`. The pull request must be open, ready for review and target `main`. Resolve review threads and wait for passing checks before merging.

| Check | What it does |
| --- | --- |
| Secrets | Gitleaks scans the full Git history. |
| Code scan | Semgrep scans code and GitHub Actions workflows. |
| No family photos | The shared media check accepts media fixtures under `tests/fixtures/`. |

The merge command checks these jobs, other failing checks, and unresolved review threads. It pins the head commit when requesting a squash merge. When adding a required check, update its workflow and the required list in the merge command.
