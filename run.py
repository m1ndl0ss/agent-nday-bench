"""Entry point: python run.py --pilot | --full | preflight | fetch | status."""

import sys

from ndaybench.cli import main

if __name__ == "__main__":
    sys.exit(main())
