"""Run the project's offline CI gate from a local checkout."""

import subprocess
import sys
from pathlib import Path


def main():
    root = Path(__file__).resolve().parent
    for args in (
        ["-m", "unittest", "discover", "-s", "tests", "-v"],
        ["-m", "evals", "--report", "runs/evals/replay.json"],
    ):
        result = subprocess.run([sys.executable, *args], cwd=root)
        if result.returncode:
            return result.returncode
    return 0


if __name__ == "__main__":
    sys.exit(main())
