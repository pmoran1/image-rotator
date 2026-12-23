# Image Rotator design plan

Turn scanned Photos upright and prepare optional corrected copies for the image pipeline. The current `rotate` workflow provides the starting point. This plan adds a reviewed JSON handoff and defines the migration of duplicate checking to its own utility. [Current commands and outputs](../README.md)

## Inputs and review

- Use an existing project and a local JPEG or PNG scan folder. In a full pipeline run, take a selected batch from the collection. Report unsupported and unreadable files so later stages can still use the original sources where possible.
- Keep the existing model, confidence threshold and degrees anticlockwise convention. Human angle decisions take precedence. The draft shows the current guesses and queues doubtful rotations for individual review.
- Before exporting or publishing, show saved run statistics for elapsed time, Photos processed and skipped, rotations proposed, and cases needing review. Draw random samples from the proposed rotations and from Photos left as scanned. Let the owner correct angles or leave cases open, save the sample outcomes, and resume the review later.
- Use the existing path-based journal for old projects, including manual answers. For new answers, record the content identity of the source so future runs apply each answer only to the bytes that were reviewed.

## Export and handoff

After review, save to a new `rotated/` export using the existing lossless paths where available. Record whether each rotation was lossless or re-encoded. Copy Photos that need no rotation, and unresolved Photos the owner chooses to include, as exact bytes. Preserve the original sources and the relative folder hierarchy of the export.

Publish versioned JSON outside the sources with the producer, reviewed coverage and a mapping from each changed copy's content hash to the hash of the source bytes used to make it. An exact copy retains its original Photo identity. Publish once the referenced output is complete and verified. A failed export or an unavailable input leaves the previous publication usable. Existing reports remain useful to people and older projects. [Shared JSON contract](https://github.com/pmoran1/photo-box/issues/11)

The next utility can take the selected rotated files and their lineage, or run against original inputs. In a mixed collection, keep unprocessed, unsupported and untouched sources available to later stages. Photo Box uses the ancestry to carry the user's labels when the corrected copy takes over. [Corrected-copy rules](https://github.com/pmoran1/photo-box/issues/1)

## Duplicate checker migration

`image-duplicate-checker` owns visual duplicate discovery, keep choices and cleaned exports in the new pipeline. The current `duplicates` command remains usable while its matching, review answers and export behavior are brought across and checked against old projects. The rotation publication describes ancestry only. Start the new checker with a rotation handoff or with the original folder. [Image Duplicate Checker](https://github.com/pmoran1/image-duplicate-checker)

## Acceptance checks

- Run `rotate` directly on a scan folder and as the first stage of a full run. Resume a saved review and confirm the sampled decisions and stats are still present.
- Use synthetic inputs for upright, manual override, uncertain, lossless and re-encoded cases. Check source bytes, exact-copy hashes and the direction of the changed-copy ancestry.
- Interrupt an export and retry. A downstream reader can continue to use the previous published handoff until the replacement files and JSON are complete.
- Open an existing rotation project and run the legacy duplicate workflow during migration. Both still read their existing review files.
