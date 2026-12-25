"""Compatibility entry point for the standalone RVC reference renderer."""
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scoring.voice_reference import main, render


if __name__ == "__main__":
    main()
