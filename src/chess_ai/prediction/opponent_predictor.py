from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Tuple

import chess

from chess_ai.learning.opponent_model import (
    OpponentModelStore,
    OpponentProfile,
)


PIECE_VALUES = {
    chess.PAWN: 100,
    chess.KNIGHT: 320,
    chess.BISHOP: 335,
    chess.ROOK: 500,
    chess.QUEEN: 900,
    chess.KING: 20000,
}


@dataclass(frozen=True)
class MovePrediction:
    move: chess.Move
    san: str
    score: int
    reasons: Tuple[str, ...]
    model_score: float = 0.0
    probability: float = 0.0
    rank_score: float = 0.0


@dataclass(frozen=True)
class PredictionResult:
    side: chess.Color
    total_legal_moves: int
    candidates: Tuple[MovePrediction, ...]
    observations: int = 0
    model_used: bool = False


class OpponentPredictor:
    """
    Combines tactical move analysis with a persistent opponent model.

    The model ranks legal moves but never removes legal moves.
    Probabilities are relative model estimates, not calibrated odds.
    """

    def __init__(
        self,
        store: OpponentModelStore | None = None,
    ):
        self.store = store or OpponentModelStore()
        self.nodes = 0

        self._profile: OpponentProfile | None = None
        self._profile_key: tuple[str, str | None] | None = None

    def prepare(
        self,
        opponent_id: str | None,
        exclude_game_id: str | None = None,
    ) -> None:
        if not opponent_id:
            self._profile = None
            self._profile_key = None
            return

        key = (opponent_id.strip().lower(), exclude_game_id)

        if key != self._profile_key:
            self._profile = self.store.load_profile(
                opponent_id,
                exclude_game_id=exclude_game_id,
            )
            self._profile_key = key

    @staticmethod
    def _victim_value(board: chess.Board, move: chess.Move) -> int:
        if board.is_en_passant(move):
            return PIECE_VALUES[chess.PAWN]

        victim = board.piece_at(move.to_square)

        return (
            PIECE_VALUES[victim.piece_type]
            if victim is not None
            else 0
        )

    @staticmethod
    def _attacker_value(board: chess.Board, move: chess.Move) -> int:
        attacker = board.piece_at(move.from_square)

        return (
            PIECE_VALUES[attacker.piece_type]
            if attacker is not None
            else 0
        )

    def _tactical_score(
        self,
        board: chess.Board,
        move: chess.Move,
    ) -> tuple[int, Tuple[str, ...]]:

        score = 0
        reasons = []

        if board.is_capture(move):
            victim = self._victim_value(board, move)
            attacker = self._attacker_value(board, move)

            score += 1200 + victim * 2 - attacker // 2
            reasons.append("capture")

        if move.promotion:
            score += 3000 + PIECE_VALUES[move.promotion]
            reasons.append("promotion")

        if board.is_castling(move):
            score += 80
            reasons.append("castling")

        if board.gives_check(move):
            score += 5000
            reasons.append("check")

        board.push(move)

        try:
            self.nodes += 1

            if board.is_checkmate():
                score += 1_000_000
                reasons.append("checkmate")
                return score, tuple(reasons)

            attacked_color = board.turn

            for square, piece in board.piece_map().items():
                if piece.color != attacked_color:
                    continue

                if piece.piece_type in (chess.PAWN, chess.KING):
                    continue

                if not board.is_attacked_by(not attacked_color, square):
                    continue

                value = PIECE_VALUES[piece.piece_type]
                defended = board.is_attacked_by(attacked_color, square)

                if defended:
                    score += value // 5
                else:
                    score += value * 2

                reasons.append(
                    "attacks " + chess.piece_name(piece.piece_type)
                )

        finally:
            board.pop()

        return score, tuple(reasons)

    @staticmethod
    def _log_probability(
        count: int,
        total: int,
        categories: int,
    ) -> float:
        alpha = 0.5
        return math.log(
            (count + alpha) / (total + alpha * categories)
        )

    def _behavior_score(
        self,
        board: chess.Board,
        move: chess.Move,
        profile: OpponentProfile | None,
    ) -> float:

        if profile is None or profile.observations == 0:
            return 0.0

        phase = self.store.phase(board)
        total = profile.phase_totals.get(phase, 0)

        if total == 0:
            return 0.0

        piece = board.piece_at(move.from_square)
        if piece is None:
            return 0.0

        capture = int(board.is_capture(move))
        gives_check = int(board.gives_check(move))
        castling = int(board.is_castling(move))
        promotion = int(move.promotion or 0)

        score = 0.0

        score += 0.45 * self._log_probability(
            profile.piece_counts.get((phase, piece.piece_type), 0),
            total,
            6,
        )

        score += 0.65 * self._log_probability(
            profile.from_counts.get(
                (phase, move.from_square), 0
            ),
            total,
            64,
        )

        score += 0.65 * self._log_probability(
            profile.to_counts.get(
                (phase, move.to_square), 0
            ),
            total,
            64,
        )

        score += 0.20 * self._log_probability(
            profile.capture_counts.get((phase, capture), 0),
            total,
            2,
        )

        score += 0.20 * self._log_probability(
            profile.check_counts.get((phase, gives_check), 0),
            total,
            2,
        )

        score += 0.10 * self._log_probability(
            profile.castle_counts.get((phase, castling), 0),
            total,
            2,
        )

        score += 0.10 * self._log_probability(
            profile.promotion_counts.get((phase, promotion), 0),
            total,
            5,
        )

        position_key = self.store.position_key(board)
        exact_count = profile.exact_counts.get(
            (position_key, move.uci()),
            0,
        )

        score += 1.5 * math.log1p(exact_count)

        return score

    def predict(
        self,
        board: chess.Board,
        top_n: int = 5,
        opponent_id: str | None = None,
        exclude_game_id: str | None = None,
    ) -> PredictionResult:

        if not isinstance(board, chess.Board):
            raise TypeError("board must be a chess.Board instance")

        if top_n < 1:
            raise ValueError("top_n must be at least 1")

        # Always refresh the profile. Passing None must clear any
        # previously loaded opponent instead of reusing stale data.
        self.prepare(opponent_id, exclude_game_id)

        profile = self._profile

        legal_moves = list(board.legal_moves)
        self.nodes = 0

        if not legal_moves:
            return PredictionResult(
                side=board.turn,
                total_legal_moves=0,
                candidates=(),
                observations=profile.observations if profile else 0,
                model_used=bool(profile and profile.observations),
            )

        raw = []

        for move in legal_moves:
            tactical_score, reasons = self._tactical_score(
                board,
                move,
            )

            behavior_score = self._behavior_score(
                board,
                move,
                profile,
            )

            # Behavioral data guides ranking, while tactical
            # features remain important as a separate signal.
            rank_score = (
                behavior_score * 100.0
                + min(tactical_score, 1_000_000) * 0.02
            )

            raw.append(
                MovePrediction(
                    move=move,
                    san=board.san(move),
                    score=tactical_score,
                    reasons=reasons,
                    model_score=behavior_score,
                    rank_score=rank_score,
                )
            )

        # Relative softmax probabilities from the behavioral model.
        max_score = max(item.model_score for item in raw)

        exponentials = [
            math.exp(max(-40.0, (item.model_score - max_score) / 0.65))
            for item in raw
        ]

        denominator = sum(exponentials)

        predictions = [
            MovePrediction(
                move=item.move,
                san=item.san,
                score=item.score,
                reasons=item.reasons,
                model_score=item.model_score,
                probability=probability / denominator,
                rank_score=item.rank_score,
            )
            for item, probability in zip(raw, exponentials)
        ]

        predictions.sort(
            key=lambda item: (
                -item.rank_score,
                item.move.uci(),
            )
        )

        return PredictionResult(
            side=board.turn,
            total_legal_moves=len(legal_moves),
            candidates=tuple(predictions[:top_n]),
            observations=profile.observations if profile else 0,
            model_used=bool(profile and profile.observations),
        )
