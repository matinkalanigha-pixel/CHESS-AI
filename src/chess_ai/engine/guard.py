"""Material guard: avoid moves that hang material to a free capture.

The search normally sees these, but a shallow or time-capped search can miss
a hanging queen. This guard is a cheap one-ply check that runs before a move
is sent. It only overrides the chosen move when the chosen move loses material
and a safe alternative exists.
"""

from __future__ import annotations

import chess

from .evaluation import evaluate
from .see import static_exchange_evaluation
from .search import INFINITY, SearchEngine

HANG_THRESHOLD = 150  # centipawns the opponent may gain by a free capture


def worst_opponent_gain(board: chess.Board, move: chess.Move) -> int:
    """Best SEE gain the opponent gets from a capture after ``move``."""
    board.push(move)
    try:
        worst = 0
        for reply in board.legal_moves:
            if board.is_capture(reply):
                worst = max(worst, static_exchange_evaluation(board, reply))
        return worst
    finally:
        board.pop()


_GUARD_VALUES = {
    chess.PAWN: 100,
    chess.KNIGHT: 320,
    chess.BISHOP: 335,
    chess.ROOK: 500,
    chess.QUEEN: 900,
}


def worst_fork_loss(board: chess.Board, move: chess.Move) -> int:
    """Material we would lose to a quiet fork after ``move``.

    A fork is a quiet opponent move that attacks two of our undefended pieces
    (the king is excluded). We can save only one, so the loss is the value of
    the less valuable target.
    """
    board.push(move)
    try:
        opponent = board.turn
        us = not opponent
        our_pieces = chess.SquareSet(board.occupied_co[us])
        worst = 0
        for reply in list(board.legal_moves):
            if board.is_capture(reply):
                continue  # plain captures are covered by worst_opponent_gain
            board.push(reply)
            try:
                values = []
                for square in board.attacks(reply.to_square) & our_pieces:
                    piece = board.piece_at(square)
                    if piece is None or piece.piece_type not in _GUARD_VALUES:
                        continue
                    if board.attackers(us, square):
                        continue  # defended: the fork does not win it
                    values.append(_GUARD_VALUES[piece.piece_type])
            finally:
                board.pop()
            if len(values) >= 2:
                worst = max(worst, sorted(values)[-2])
        return worst
    finally:
        board.pop()


def worst_loss(board: chess.Board, move: chess.Move) -> int:
    """Largest of the free-capture and fork losses after ``move``."""
    return max(worst_opponent_gain(board, move), worst_fork_loss(board, move))


def pick_safe_move(
    board: chess.Board,
    preferred: chess.Move,
    threshold: int = HANG_THRESHOLD,
    engine: SearchEngine | None = None,
) -> chess.Move:
    """Return ``preferred`` unless it hangs material and a safer move exists.

    Among safe alternatives, the choice uses a quiescence search (tactical
    captures resolved), not a static evaluation, so the replacement is not a
    random tactical blunder.
    """
    if worst_loss(board, preferred) <= threshold:
        return preferred

    searcher = engine or SearchEngine(time_limit=None)
    best_safe = None
    best_score = None
    for move in board.legal_moves:
        if move == preferred or worst_loss(board, move) > threshold:
            continue
        board.push(move)
        try:
            score = -searcher.quiescence(board, -INFINITY, INFINITY)
        finally:
            board.pop()
        if best_score is None or score > best_score:
            best_safe, best_score = move, score

    return best_safe if best_safe is not None else preferred
