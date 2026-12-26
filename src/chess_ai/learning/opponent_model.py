from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from collections import defaultdict

import chess


PIECE_VALUES = {
    chess.PAWN: 100,
    chess.KNIGHT: 320,
    chess.BISHOP: 335,
    chess.ROOK: 500,
    chess.QUEEN: 900,
}


@dataclass
class OpponentProfile:
    opponent_id: str
    observations: int = 0

    phase_totals: dict[str, int] = field(default_factory=dict)
    exact_counts: dict[tuple[str, str], int] = field(default_factory=dict)

    piece_counts: dict[tuple[str, int], int] = field(default_factory=dict)
    from_counts: dict[tuple[str, int], int] = field(default_factory=dict)
    to_counts: dict[tuple[str, int], int] = field(default_factory=dict)

    capture_counts: dict[tuple[str, int], int] = field(default_factory=dict)
    check_counts: dict[tuple[str, int], int] = field(default_factory=dict)
    castle_counts: dict[tuple[str, int], int] = field(default_factory=dict)
    promotion_counts: dict[tuple[str, int], int] = field(default_factory=dict)


class OpponentModelStore:
    """
    Persistent, local SQLite storage for opponent move observations
    and out-of-game prediction accuracy.
    """

    def __init__(self, db_path: str | Path | None = None):
        if db_path is None:
            root = Path(__file__).resolve().parents[3]
            db_path = root / "data" / "learning" / "opponent_model.sqlite3"

        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    @contextmanager
    def _connection(self):
        connection = sqlite3.connect(
            self.db_path,
            timeout=10,
        )
        try:
            connection.execute("PRAGMA busy_timeout=10000")
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    @staticmethod
    def position_key(board: chess.Board) -> str:
        # Piece placement, side to move, castling rights and en-passant.
        return " ".join(board.fen().split()[:4])

    @staticmethod
    def phase(board: chess.Board) -> str:
        material = sum(
            PIECE_VALUES.get(piece.piece_type, 0)
            for piece in board.piece_map().values()
        )

        if board.fullmove_number <= 12 and material > 3000:
            return "opening"

        if material <= 2600:
            return "endgame"

        return "middlegame"

    def _initialize(self):
        with self._connection() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS opponent_moves (
                    game_id TEXT NOT NULL,
                    ply INTEGER NOT NULL,
                    opponent_id TEXT NOT NULL,
                    position_key TEXT NOT NULL,
                    move_uci TEXT NOT NULL,
                    phase TEXT NOT NULL,
                    piece_type INTEGER NOT NULL,
                    from_square INTEGER NOT NULL,
                    to_square INTEGER NOT NULL,
                    is_capture INTEGER NOT NULL,
                    gives_check INTEGER NOT NULL,
                    is_castling INTEGER NOT NULL,
                    promotion INTEGER NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (game_id, ply)
                )
            """)

            db.execute("""
                CREATE INDEX IF NOT EXISTS idx_opponent_moves_player
                ON opponent_moves(opponent_id)
            """)

            db.execute("""
                CREATE INDEX IF NOT EXISTS idx_opponent_moves_position
                ON opponent_moves(opponent_id, position_key)
            """)

            db.execute("""
                CREATE TABLE IF NOT EXISTS prediction_results (
                    game_id TEXT NOT NULL,
                    ply INTEGER NOT NULL,
                    opponent_id TEXT NOT NULL,
                    top_moves TEXT NOT NULL,
                    actual_move TEXT NOT NULL,
                    top1_hit INTEGER NOT NULL,
                    top3_hit INTEGER NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (game_id, ply)
                )
            """)

            db.execute("""
                CREATE INDEX IF NOT EXISTS idx_prediction_player
                ON prediction_results(opponent_id)
            """)

    def recorded_plies(self, game_id: str) -> set[int]:
        with self._connection() as db:
            rows = db.execute(
                "SELECT ply FROM opponent_moves WHERE game_id = ?",
                (game_id,),
            ).fetchall()

        return {int(row[0]) for row in rows}

    def record_game_event(
        self,
        game_id: str,
        ply: int,
        opponent_id: str,
        board: chess.Board,
        actual_move: chess.Move,
        predicted_moves: list[str],
    ) -> bool:
        """
        Atomically stores a prediction result and its actual opponent move.
        Duplicate game/ply events are ignored.
        """
        opponent_id = opponent_id.strip().lower()

        if not game_id or not opponent_id:
            raise ValueError("game_id and opponent_id are required.")

        if actual_move not in board.legal_moves:
            raise ValueError("Cannot record an illegal opponent move.")

        piece = board.piece_at(actual_move.from_square)
        if piece is None:
            raise ValueError("Moving piece could not be found.")

        position_key = self.position_key(board)
        phase = self.phase(board)

        is_capture = int(board.is_capture(actual_move))
        gives_check = int(board.gives_check(actual_move))
        is_castling = int(board.is_castling(actual_move))
        promotion = int(actual_move.promotion or 0)

        candidates = [str(move) for move in predicted_moves[:5]]
        actual_uci = actual_move.uci()

        import json

        with self._connection() as db:
            cursor = db.execute(
                """
                INSERT OR IGNORE INTO opponent_moves (
                    game_id, ply, opponent_id, position_key,
                    move_uci, phase, piece_type, from_square,
                    to_square, is_capture, gives_check,
                    is_castling, promotion
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    game_id,
                    ply,
                    opponent_id,
                    position_key,
                    actual_uci,
                    phase,
                    piece.piece_type,
                    actual_move.from_square,
                    actual_move.to_square,
                    is_capture,
                    gives_check,
                    is_castling,
                    promotion,
                ),
            )

            if cursor.rowcount == 0:
                return False

            db.execute(
                """
                INSERT OR IGNORE INTO prediction_results (
                    game_id, ply, opponent_id, top_moves,
                    actual_move, top1_hit, top3_hit
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    game_id,
                    ply,
                    opponent_id,
                    json.dumps(candidates),
                    actual_uci,
                    int(bool(candidates) and candidates[0] == actual_uci),
                    int(actual_uci in candidates[:3]),
                ),
            )

        return True

    def load_profile(
        self,
        opponent_id: str,
        exclude_game_id: str | None = None,
    ) -> OpponentProfile:
        opponent_id = opponent_id.strip().lower()
        profile = OpponentProfile(opponent_id=opponent_id)

        query = """
            SELECT position_key, phase, piece_type,
                   from_square, to_square, is_capture,
                   gives_check, is_castling, promotion,
                   move_uci
            FROM opponent_moves
            WHERE opponent_id = ?
        """
        params: list[object] = [opponent_id]

        if exclude_game_id is not None:
            query += " AND game_id != ?"
            params.append(exclude_game_id)

        with self._connection() as db:
            rows = db.execute(query, params).fetchall()

        for row in rows:
            (
                position_key,
                phase,
                piece_type,
                from_square,
                to_square,
                is_capture,
                gives_check,
                is_castling,
                promotion,
                move_uci,
            ) = row

            profile.observations += 1

            profile.phase_totals[phase] = (
                profile.phase_totals.get(phase, 0) + 1
            )

            def increment(target, key):
                target[key] = target.get(key, 0) + 1

            increment(
                profile.exact_counts,
                (position_key, move_uci),
            )
            increment(
                profile.piece_counts,
                (phase, piece_type),
            )
            increment(
                profile.from_counts,
                (phase, from_square),
            )
            increment(
                profile.to_counts,
                (phase, to_square),
            )
            increment(
                profile.capture_counts,
                (phase, is_capture),
            )
            increment(
                profile.check_counts,
                (phase, gives_check),
            )
            increment(
                profile.castle_counts,
                (phase, is_castling),
            )
            increment(
                profile.promotion_counts,
                (phase, promotion),
            )

        return profile

    def metrics(self, opponent_id: str | None = None) -> dict:
        query = """
            SELECT COUNT(*),
                   COALESCE(SUM(top1_hit), 0),
                   COALESCE(SUM(top3_hit), 0)
            FROM prediction_results
        """
        params = ()

        if opponent_id is not None:
            query += " WHERE opponent_id = ?"
            params = (opponent_id.strip().lower(),)

        with self._connection() as db:
            total, top1, top3 = db.execute(
                query,
                params,
            ).fetchone()

        total = int(total)
        top1 = int(top1)
        top3 = int(top3)

        return {
            "predictions": total,
            "top1_correct": top1,
            "top3_correct": top3,
            "top1_accuracy": round(100 * top1 / total, 2) if total else 0.0,
            "top3_accuracy": round(100 * top3 / total, 2) if total else 0.0,
        }
