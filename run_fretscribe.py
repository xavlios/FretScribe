"""PyInstaller entry point (it needs a script, not `-m`). No args opens the GUI."""
import sys

from fretscribe.cli import main

sys.exit(main())
