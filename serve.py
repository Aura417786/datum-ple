"""Start the evaluator-facing protocol server."""

import taskbridge
from harness import solve

if __name__ == "__main__":
    taskbridge.run(solve)
