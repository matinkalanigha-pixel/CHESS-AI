#!/usr/bin/env python3
"""Export recorded PGN games to a JSONL outcome dataset."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from chess_ai.training.pgn_dataset import export_pgn_files  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "pgn",
        nargs="*",
        help="PGN source files (default: data/games/*.pgn)",
    )
    parser.add_argument(
        "--output",
        default=str(ROOT / "data" / "training" / "outcome_positions.jsonl"),
    )
    parser.add_argument("--include-unfinished", action="store_true")
    parser.add_argument("--max-positions", type=int, default=None)
    args = parser.parse_args()

    if args.max_positions is not None and args.max_positions < 1:
        parser.error("--max-positions must be positive")

    paths = [Path(item) for item in args.pgn] if args.pgn else sorted(
        (ROOT / "data" / "games").glob("*.pgn")
    )
    if not paths:
        parser.error("No PGN files found. Pass one or more PGN paths.")

    missing = [str(path) for path in paths if not path.is_file()]
    if missing:
        parser.error("PGN file(s) not found: " + ", ".join(missing))

    written = export_pgn_files(
        paths,
        args.output,
        include_unfinished=args.include_unfinished,
        max_positions=args.max_positions,
    )
    print(f"Exported {written} positions to {args.output}")
    print("Label type: final game outcome (not centipawn evaluation).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
