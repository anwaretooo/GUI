"""Entry point used by PyInstaller (and handy for double-click runs)."""
import sys

from stm32gui.__main__ import main

if __name__ == "__main__":
    sys.exit(main())
