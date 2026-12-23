# Publish reviewed utility results by batch

Each utility can run directly against sources or hand versioned JSON to the next stage. We publish a completed batch only after its sample review and replace results only for the batch's reviewed coverage. This lets the owner inspect the effect of each stage and rerun a new or corrected folder without replacing work across the collection, at the cost of tracking coverage and resuming paused runs.
