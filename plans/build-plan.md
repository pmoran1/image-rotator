# Image Rotator build plan

The [spec (#1)](https://github.com/pmoran1/image-rotator/issues/1) and its GitHub tickets define the work and acceptance criteria. The [design plan](design-plan.md) describes the utility, and the [glossary](../GLOSSARY.md) supplies its terms.

## Goal

Turn scanned Photos upright, let the owner review the proposed turns, and publish verified ancestry for corrected copies.

## Build order

| Stage | Issue | Ready when |
| --- | --- | --- |
| Review proposed turns | [#2](https://github.com/pmoran1/image-rotator/issues/2) | The owner can sample proposed turns and Photos left as scanned and reopen the review. |
| Release a verified export | [#3](https://github.com/pmoran1/image-rotator/issues/3) | Corrected copies are verified before the ancestry is published. |
| Resume from a local caller | [#4](https://github.com/pmoran1/image-rotator/issues/4) | A caller can start a batch, reopen the review and find its verified publication. |

GitHub's native blocker links decide which tickets can start. Use the issue's acceptance criteria if the plan differs.

## Material for checking by hand

Automated tests use synthetic fixtures. Use the owner's Photos only in their local evaluation workspace.

Use a small synthetic batch with upright, quarter-turn and upside-down cases. Check lossless and re-encoded outputs, legacy answers and interrupted exports.
