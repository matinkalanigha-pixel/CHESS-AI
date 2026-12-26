"""Export PGN mainlines to a lightweight game-outcome dataset.

The target is the final game result from the side-to-move perspective. It is
not a centipawn label and must not be presented as NNUE training data with
engine-quality evaluations.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Iterable, Iterator, TextIO

import chess
import chess.pgn


def _result_score(result: str) -> float | None:
    return {
        "1-0": 1.0,
        "0-1": -1.0,
        "1/2-1/2": 0.0,
    }.get(result)


def iter_pgn_positions(
    pgn_file: TextIO,
    *,
    source: str = "",
    include_unfinished: bool = False,
) -> Iterator[dict]:
    """Yield one labeled record per position before each mainline move."""
    game_index = 0
    while True:
        game = chess.pgn.read_game(pgn_file)
        if game is None:
            break
        game_index += 1

        white_result = _result_score(game.headers.get("Result", "*"))
        if white_result is None and not include_unfinished:
            continue

        board = game.board()
        for ply, move in enumerate(game.mainline_moves()):
            target = None
            if white_result is not None:
                target = white_result if board.turn == chess.WHITE else -white_result

            yield {
                "source": source,
                "game_index": game_index,
                "game_id": (
                    game.headers.get("GameId", "")
                    or game.headers.get("Site", "")
                    or f"{Path(source).name}:{game_index}"
                ),
                "fen": board.fen(en_passant="fen"),
                "side_to_move": "w" if board.turn == chess.WHITE else "b",
                "ply": ply,
                "move_uci": move.uci(),
                "result_white": white_result,
                "target_side_to_move": target,
                "target_type": "game_outcome",
            }
            board.push(move)


def export_pgn_files(
    pgn_paths: Iterable[str | Path],
    output_path: str | Path,
    *,
    include_unfinished: bool = False,
    max_positions: int | None = None,
) -> int:
    """Export positions to JSONL and return the number of records written."""
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    written = 0

    with output.open("w", encoding="utf-8") as destination:
        for pgn_path in pgn_paths:
            path = Path(pgn_path)
            with path.open("r", encoding="utf-8", errors="replace") as source_file:
                for record in iter_pgn_positions(
                    source_file,
                    source=str(path),
                    include_unfinished=include_unfinished,
                ):
                    destination.write(json.dumps(record, ensure_ascii=False) + "\n")
                    written += 1
                    if max_positions is not None and written >= max_positions:
                        return written
    return written
