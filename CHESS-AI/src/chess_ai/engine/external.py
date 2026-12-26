"""Optional bridge to a UCI engine such as Stockfish.

The built-in Python search is useful for study and for the hand-written
evaluation, but it is far weaker than a strong native engine. When a UCI
binary is available, this module lets the bot play with it instead. If no
binary is found, callers fall back to the built-in engine.

Lookup order for the binary: the ``path`` argument, the ``STOCKFISH_PATH``
environment variable, then ``stockfish`` on ``PATH``.
"""

from __future__ import annotations

import os
import shutil
from typing import Optional

import chess
import chess.engine

from .search import SearchEngine


def find_uci_binary(path: str | None = None) -> Optional[str]:
    candidates = [path, os.environ.get("STOCKFISH_PATH"), shutil.which("stockfish")]
    for candidate in candidates:
        if candidate and os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


class ExternalEngine:
    """Thin wrapper around ``chess.engine.SimpleEngine`` for one game."""

    def __init__(
        self,
        path: str,
        *,
        threads: int | None = None,
        hash_mb: int = 256,
        skill_level: int | None = None,
    ) -> None:
        self._engine = chess.engine.SimpleEngine.popen_uci(path)
        if threads is None:
            # Stockfish gains a lot from extra cores; leave one core for the bot.
            threads = max(1, (os.cpu_count() or 2) - 1)
        options: dict[str, object] = {"Threads": threads, "Hash": hash_mb}
        if skill_level is not None:
            if not 0 <= skill_level <= 20:
                self._engine.quit()
                raise ValueError("skill_level must be between 0 and 20")
            options["Skill Level"] = skill_level
        supported = self._engine.options
        self._engine.configure({k: v for k, v in options.items() if k in supported})

    def best_move(self, board: chess.Board, time_limit: float) -> Optional[chess.Move]:
        if time_limit <= 0:
            raise ValueError("time_limit must be positive")
        result = self._engine.play(board, chess.engine.Limit(time=time_limit))
        return result.move

    def close(self) -> None:
        try:
            self._engine.quit()
        except chess.engine.EngineTerminatedError:
            pass

    def __enter__(self) -> "ExternalEngine":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()


def choose_move(
    board: chess.Board,
    time_limit: float,
    *,
    external: ExternalEngine | None = None,
    internal: SearchEngine | None = None,
    max_depth: int = 30,
) -> Optional[chess.Move]:
    """Pick a move with the external engine if given, else the built-in one.

    If the external engine returns nothing legal, the built-in engine is used
    so the caller always gets a playable move when one exists.
    """
    if external is not None:
        move = external.best_move(board, time_limit)
        if move is not None and move in board.legal_moves:
            return move
    engine = internal or SearchEngine(time_limit=time_limit)
    engine.time_limit = time_limit
    return engine.search(board, max_depth=max_depth).move
