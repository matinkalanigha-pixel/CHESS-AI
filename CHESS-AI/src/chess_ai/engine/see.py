"""Static Exchange Evaluation (SEE) for capture ordering.

SEE is a fast, intentionally approximate exchange calculator. It ignores
absolute pins and king-safety legality during the exchange sequence, as is
customary for move ordering. It never removes a move from the legal move list.
"""

from __future__ import annotations

import chess

PIECE_VALUES = {
    chess.PAWN: 100,
    chess.KNIGHT: 320,
    chess.BISHOP: 335,
    chess.ROOK: 500,
    chess.QUEEN: 900,
    chess.KING: 20_000,
}


def static_exchange_evaluation(board: chess.Board, move: chess.Move) -> int:
    """Return the approximate material result of a capture, in centipawns.

    Positive values favour the side making ``move``. Quiet moves return 0.
    En-passant and promotions are handled. The input board is never modified.
    """
    # Search passes legal moves here; avoiding a second legal-move generation
    # makes SEE substantially cheaper in move-ordering hot paths.
    if not board.is_capture(move):
        return 0

    moving_piece = board.piece_at(move.from_square)
    if moving_piece is None:
        return 0

    captured_square = move.to_square
    if board.is_en_passant(move):
        captured_square = move.to_square - 8 if board.turn == chess.WHITE else move.to_square + 8
    captured_piece = board.piece_at(captured_square)
    if captured_piece is None:
        return 0

    target = move.to_square
    promotion_gain = 0
    placed_type = moving_piece.piece_type
    if move.promotion:
        placed_type = move.promotion
        promotion_gain = PIECE_VALUES[move.promotion] - PIECE_VALUES[chess.PAWN]

    gains = [PIECE_VALUES[captured_piece.piece_type] + promotion_gain]
    occupancy = board.occupied
    occupancy &= ~chess.BB_SQUARES[move.from_square]
    occupancy &= ~chess.BB_SQUARES[captured_square]
    occupancy |= chess.BB_SQUARES[target]

    side = not board.turn
    occupant_value = PIECE_VALUES[placed_type]
    depth = 0

    while True:
        attackers = board.attackers(side, target, occupied=occupancy) & occupancy
        if not attackers:
            break

        attacker_square = None
        attacker_type = None
        for piece_type in (
            chess.PAWN,
            chess.KNIGHT,
            chess.BISHOP,
            chess.ROOK,
            chess.QUEEN,
            chess.KING,
        ):
            candidates = attackers & board.pieces(piece_type, side)
            if candidates:
                attacker_square = min(candidates)
                attacker_type = piece_type
                break

        if attacker_square is None or attacker_type is None:
            break

        depth += 1
        # A pawn recapturing onto its promotion rank is treated as a queen.
        recapturing_type = attacker_type
        recapture_promotion_gain = 0
        if attacker_type == chess.PAWN:
            target_rank = chess.square_rank(target)
            if (side == chess.WHITE and target_rank == 7) or (
                side == chess.BLACK and target_rank == 0
            ):
                recapturing_type = chess.QUEEN
                recapture_promotion_gain = (
                    PIECE_VALUES[chess.QUEEN] - PIECE_VALUES[chess.PAWN]
                )

        gains.append(occupant_value + recapture_promotion_gain - gains[-1])
        occupant_value = PIECE_VALUES[recapturing_type]

        occupancy &= ~chess.BB_SQUARES[attacker_square]
        side = not side

        # If the side to move would decline the exchange, deeper plies cannot
        # improve the result for the player who initiated it.
        if max(-gains[-2], gains[-1]) < 0:
            break

    while depth > 0:
        gains[depth - 1] = -max(-gains[depth - 1], gains[depth])
        depth -= 1

    return gains[0]


# Short alias for callers and tests.
see = static_exchange_evaluation
