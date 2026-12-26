from __future__ import annotations

import chess

from .opponent_model import OpponentModelStore
from chess_ai.prediction.opponent_predictor import OpponentPredictor


class OpponentGameRecorder:
    """Records opponent moves and evaluates predictions without self-game leakage."""

    def __init__(self, store=None):
        self.store = store or OpponentModelStore()
        self.predictor = OpponentPredictor(self.store)

    def record_opponent_moves(
        self,
        game_id: str,
        opponent_id: str,
        initial_fen: str,
        moves_uci: list[str],
        opponent_color: chess.Color,
    ) -> int:

        if not game_id or not opponent_id:
            raise ValueError("game_id and opponent_id are required.")

        if initial_fen == "startpos":
            board = chess.Board()
        else:
            board = chess.Board(initial_fen)

        if board.status() != chess.STATUS_VALID:
            raise ValueError("Invalid initial chess position.")

        already_recorded = self.store.recorded_plies(game_id)
        recorded_count = 0

        for ply, uci in enumerate(moves_uci):
            try:
                move = chess.Move.from_uci(uci)
            except ValueError as exc:
                raise ValueError(f"Invalid UCI move at ply {ply}: {uci}") from exc

            if move not in board.legal_moves:
                raise ValueError(f"Illegal move at ply {ply}: {uci}")

            if board.turn == opponent_color and ply not in already_recorded:
                prediction = self.predictor.predict(
                    board,
                    top_n=min(5, board.legal_moves.count()),
                    opponent_id=opponent_id,
                    exclude_game_id=game_id,
                )

                candidates = [
                    item.move.uci()
                    for item in prediction.candidates
                ]

                inserted = self.store.record_game_event(
                    game_id=game_id,
                    ply=ply,
                    opponent_id=opponent_id,
                    board=board,
                    actual_move=move,
                    predicted_moves=candidates,
                )

                if inserted:
                    recorded_count += 1

            board.push(move)

        return recorded_count
