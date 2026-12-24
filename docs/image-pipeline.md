# Image pipeline handoff

Read the selected scan folder or pipeline batch. A corrected copy becomes the selected source only when the owner adopts its verified export.

Publish reviewed rotation coverage and the ancestry of each changed copy. A byte-identical copy retains the original Photo identity.

## Review and publication

- Keep source files read-only and create exports in fresh destinations outside the sources.
- Save review answers and samples so the owner can reopen the same batch. Record the producer, input revisions, completed coverage and relevant model settings in the result or report.
- Validate the reviewed result and its referenced files before atomic publication. Preserve the previous verified publication through interruption or source loss.
- Replace results only for completed coverage. Treat an explicitly empty result as a deliberate clear. Keep unreadable or unprocessed Photos outside completed coverage.
- Use the versioned runner request, progress and report contract when running as a stage. Keep the command and review usable from a standalone project.

## References

- [Utility spec](https://github.com/pmoran1/image-rotator/issues/1) and [design plan](../plans/design-plan.md)
- [Read-only sources ADR](adr/0001-preserve-source-photos.md) and [reviewed batches ADR](adr/0002-publish-reviewed-batches.md)
