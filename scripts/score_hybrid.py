"""Backward-compatible entry point. The implementation lives in scoring/."""
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scoring.score_hybrid import (
    LENGTH, RATE, SPAN, WEIGHTS, aligned, envelope, errors, features, main, performance, samples, similarity,
)


if __name__ == "__main__":
    main()
