"""Compatibility entry point for ConvertRVC.bat."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from model_converter.cli import convert, main


if __name__ == "__main__":
    main()
