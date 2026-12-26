"""Hand-crafted, phase-aware evaluation for the Python search engine.

Scores are returned from the side-to-move perspective. All feature scores
are first accumulated from White's perspective to keep colour handling
consistent and testable.
"""

from __future__ import annotations

import chess

PIECE_VALUES = {
    chess.PAWN: 100,
    chess.KNIGHT: 320,
    chess.BISHOP: 335,
    chess.ROOK: 500,
    chess.QUEEN: 900,
    chess.KING: 0,
}

MATE_SCORE = 100_000

# Conventional phase weights; the total is capped to the initial phase.
PHASE_WEIGHTS = {
    chess.KNIGHT: 1,
    chess.BISHOP: 1,
    chess.ROOK: 2,
    chess.QUEEN: 4,
}
MAX_PHASE = 24


def _sign(color: chess.Color) -> int:
    return 1 if color == chess.WHITE else -1


def _relative_rank(square: chess.Square, color: chess.Color) -> int:
    rank = chess.square_rank(square)
    return rank if color == chess.WHITE else 7 - rank


def _center_distance(square: chess.Square) -> float:
    file = chess.square_file(square)
    rank = chess.square_rank(square)
    return abs(file - 3.5) + abs(rank - 3.5)


def _game_phase(board: chess.Board) -> int:
    phase = 0
    for piece_type, weight in PHASE_WEIGHTS.items():
        phase += len(board.pieces(piece_type, chess.WHITE)) * weight
        phase += len(board.pieces(piece_type, chess.BLACK)) * weight
    return min(MAX_PHASE, phase)


def center_bonus(square: chess.Square) -> int:
    """Small centralization bonus retained for backwards compatibility."""
    return int(max(0, 14 - _center_distance(square) * 4))


def evaluate_material(board: chess.Board) -> int:
    score = 0
    for piece_type, value in PIECE_VALUES.items():
        score += (
            len(board.pieces(piece_type, chess.WHITE))
            - len(board.pieces(piece_type, chess.BLACK))
        ) * value
    return score


def evaluate_piece_activity(board: chess.Board) -> int:
    """Piece-square, development, and pseudo-legal mobility terms."""
    score = 0
    for square, piece in board.piece_map().items():
        sign = _sign(piece.color)
        rel_rank = _relative_rank(square, piece.color)
        center = _center_distance(square)
        value = 0

        if piece.piece_type == chess.PAWN:
            # Modest advancement and central-pawn bonuses.
            value += rel_rank * 5
            if chess.square_file(square) in (3, 4):
                value += 5
        elif piece.piece_type == chess.KNIGHT:
            value += max(0, int(22 - center * 5))
            if rel_rank in (3, 4):
                value += 4
        elif piece.piece_type == chess.BISHOP:
            value += max(0, int(14 - center * 3))
            # A bishop on a long diagonal often has useful scope.
            if chess.square_file(square) in (2, 5) and rel_rank in (2, 3, 4, 5):
                value += 3
        elif piece.piece_type == chess.ROOK:
            value += max(0, rel_rank - 3) * 3
        elif piece.piece_type == chess.QUEEN:
            value += max(0, int(8 - center * 2))

        if piece.piece_type in (chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN):
            own_occupancy = board.occupied_co[piece.color]
            mobility = len(board.attacks(square) & ~own_occupancy)
            mobility_weight = {
                chess.KNIGHT: 4,
                chess.BISHOP: 3,
                chess.ROOK: 2,
                chess.QUEEN: 1,
            }[piece.piece_type]
            value += min(12, mobility) * mobility_weight // 3

        score += sign * value

    return score


def evaluate_bishop_pair(board: chess.Board) -> int:
    score = 0
    for color in (chess.WHITE, chess.BLACK):
        if len(board.pieces(chess.BISHOP, color)) >= 2:
            score += _sign(color) * 28
    return score


def evaluate_pawn_structure(board: chess.Board) -> int:
    score = 0
    for color in (chess.WHITE, chess.BLACK):
        sign = _sign(color)
        pawns = list(board.pieces(chess.PAWN, color))
        enemy_pawns = list(board.pieces(chess.PAWN, not color))
        files = [chess.square_file(square) for square in pawns]

        for file_index in range(8):
            count = files.count(file_index)
            if count > 1:
                score -= sign * 14 * (count - 1)

        for square in pawns:
            file_index = chess.square_file(square)
            rel_rank = _relative_rank(square, color)
            has_adjacent_file_pawn = any(abs(file_index - f) == 1 for f in files)
            if not has_adjacent_file_pawn:
                score -= sign * 12

            # A passed pawn has no enemy pawn on its file or adjacent files
            # ahead of it. This is intentionally cheap and deterministic.
            passed = True
            own_rank = chess.square_rank(square)
            for enemy_square in enemy_pawns:
                enemy_file = chess.square_file(enemy_square)
                enemy_rank = chess.square_rank(enemy_square)
                ahead = enemy_rank > own_rank if color == chess.WHITE else enemy_rank < own_rank
                if ahead and abs(enemy_file - file_index) <= 1:
                    passed = False
                    break
            if passed:
                bonus_by_rank = (0, 0, 5, 10, 18, 30, 48, 0)
                score += sign * bonus_by_rank[rel_rank]
                # A supported passer is harder to stop.
                supporters = board.attackers(color, square) & board.pieces(chess.PAWN, color)
                if supporters:
                    score += sign * 6

    return score


def evaluate_rooks(board: chess.Board) -> int:
    score = 0
    for color in (chess.WHITE, chess.BLACK):
        sign = _sign(color)
        own_pawns = board.pieces(chess.PAWN, color)
        enemy_pawns = board.pieces(chess.PAWN, not color)
        for square in board.pieces(chess.ROOK, color):
            file_index = chess.square_file(square)
            friendly_on_file = any(chess.square_file(p) == file_index for p in own_pawns)
            enemy_on_file = any(chess.square_file(p) == file_index for p in enemy_pawns)
            if not friendly_on_file and not enemy_on_file:
                score += sign * 22  # open file
            elif not friendly_on_file:
                score += sign * 12  # semi-open file
            if _relative_rank(square, color) == 6:
                score += sign * 10  # rook on the seventh

    return score


def evaluate_king_safety(board: chess.Board, phase: int | None = None) -> int:
    if phase is None:
        phase = _game_phase(board)
    score = 0
    for color in (chess.WHITE, chess.BLACK):
        king = board.king(color)
        if king is None:
            continue
        sign = _sign(color)
        king_file = chess.square_file(king)
        king_rank = chess.square_rank(king)

        # Pawn shield is useful mostly while heavy pieces remain.
        pawn_step = 1 if color == chess.WHITE else -1
        shield_rank = king_rank + pawn_step
        shield = 0
        if 0 <= shield_rank < 8:
            for file_index in range(max(0, king_file - 1), min(7, king_file + 1) + 1):
                piece = board.piece_at(chess.square(file_index, shield_rank))
                if piece == chess.Piece(chess.PAWN, color):
                    shield += 1
        score += sign * shield * (phase * 10 // MAX_PHASE)

        # Penalize exposed kings in the middlegame; encourage centralization
        # after most major pieces have disappeared.
        center = _center_distance(king)
        middlegame_weight = phase / MAX_PHASE
        endgame_weight = 1.0 - middlegame_weight
        if phase >= 8:
            score -= sign * int(max(0, 12 - center * 3) * middlegame_weight)
        score += sign * int(max(0, 12 - center * 3) * endgame_weight * 2)

        # Nearby enemy attackers are a small danger signal, not a mate detector.
        king_zone = chess.BB_KING_ATTACKS[king] | chess.BB_SQUARES[king]
        enemy_attackers = 0
        for zone_square in chess.scan_forward(king_zone):
            enemy_attackers += len(board.attackers(not color, zone_square))
        if phase >= 8:
            score -= sign * min(24, enemy_attackers * 2) * phase // MAX_PHASE

    return score


def evaluate_hanging_pieces(board: chess.Board) -> int:
    """Small penalty for attacked, undefended non-pawn pieces."""
    score = 0
    for square, piece in board.piece_map().items():
        if piece.piece_type in (chess.PAWN, chess.KING):
            continue
        enemy_attacks = board.is_attacked_by(not piece.color, square)
        friendly_defends = board.is_attacked_by(piece.color, square)
        if enemy_attacks and not friendly_defends:
            penalty = min(35, PIECE_VALUES[piece.piece_type] // 18)
            score -= _sign(piece.color) * penalty
    return score


def evaluate_white(board: chess.Board) -> int:
    """Return a centipawn evaluation from White's perspective."""
    if board.is_checkmate():
        return -MATE_SCORE if board.turn == chess.WHITE else MATE_SCORE
    if board.is_game_over(claim_draw=True):
        return 0

    phase = _game_phase(board)
    return (
        evaluate_material(board)
        + evaluate_piece_activity(board)
        + evaluate_bishop_pair(board)
        + evaluate_pawn_structure(board)
        + evaluate_rooks(board)
        + evaluate_king_safety(board, phase)
        + evaluate_hanging_pieces(board)
    )


def evaluate(board: chess.Board) -> int:
    """Return a centipawn evaluation from the side-to-move perspective."""
    white_score = evaluate_white(board)
    return white_score if board.turn == chess.WHITE else -white_score
