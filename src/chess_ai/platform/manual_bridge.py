"""Manual FEN/UCI/SAN bridge for permitted external chess positions.

The bridge deliberately has no browser automation and no website credentials.
It lets a user transfer a position to/from a site manually, then copy a move
back only where external engine assistance is permitted (for example, an
analysis board, puzzle, or an allowed computer game).
"""

from __future__ import annotations

import chess


class PositionBridgeError(ValueError):
    """Raised when an imported position or move is invalid."""


def board_from_fen(fen: str) -> chess.Board:
    """Create a valid board from a FEN string."""
    cleaned = fen.strip()
    if not cleaned:
        raise PositionBridgeError("FEN is empty.")

    try:
        board = chess.Board(cleaned)
    except ValueError as exc:
        raise PositionBridgeError(f"Could not parse FEN: {exc}") from exc

    if board.status() != chess.STATUS_VALID:
        status = board.status()
        raise PositionBridgeError(
            f"FEN describes an invalid chess position (status={status})."
        )
    return board


def parse_move(board: chess.Board, text: str) -> chess.Move:
    """Parse a legal move in UCI (e2e4) or SAN (e4, Nf3) notation."""
    value = text.strip()
    if not value:
        raise PositionBridgeError("Move is empty.")

    try:
        candidate = chess.Move.from_uci(value.lower())
        if candidate in board.legal_moves:
            return candidate
    except ValueError:
        pass

    try:
        return board.parse_san(value)
    except ValueError as exc:
        raise PositionBridgeError(
            f"'{value}' is not a legal SAN or UCI move in this position."
        ) from exc


def move_details(board: chess.Board, move: chess.Move) -> dict[str, str]:
    """Return SAN and UCI strings before the move is pushed."""
    if move not in board.legal_moves:
        raise PositionBridgeError("The requested move is not legal.")
    return {"san": board.san(move), "uci": move.uci()}
