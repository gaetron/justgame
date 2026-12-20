#!/usr/bin/env python3
"""just game - libreria di webgame offline."""
import sys

if sys.version_info < (3, 8):
    sys.exit("just game richiede Python 3.8 o superiore.")

from launcher.app import run

if __name__ == "__main__":
    sys.exit(run())
