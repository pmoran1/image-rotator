"""What rotation and duplicates both rely on."""
import os

# Parallel jobs: at most six, and always leave a couple of cores for everything else.
WORKERS = max(1, min(6, (os.cpu_count() or 2) - 2))
