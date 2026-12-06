"""Ponto de entrada dos executáveis gerados pelo PyInstaller."""

import sys

from lumicontrol.cli import main

if __name__ == "__main__":
    sys.exit(main())
