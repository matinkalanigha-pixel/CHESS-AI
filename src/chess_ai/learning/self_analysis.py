from __future__ import annotations

import sqlite3
from pathlib import Path
from contextlib import contextmanager

import chess

from chess_ai.engine.search import search_best_move


class SelfGameAnalyzer:
    """
    Post-game analysis using completed, comparable search results.

    Only results with matching completed depths >= min_completed_depth
    are classified. Inconclusive results never count as mistakes.
    """

    def __init__(
        self,
        db_path: str | Path | None = None,
        max_depth: int = 3,
        time_limit: float = 0.5,
        min_completed_depth: int = 2,
    ):
        if max_depth < 1:
            raise ValueError("max_depth must be positive")
        if time_limit <= 0:
            raise ValueError("time_limit must be positive")
        if min_completed_depth < 1:
            raise ValueError("min_completed_depth must be positive")
        if min_completed_depth > max_depth:
            raise ValueError("min_completed_depth cannot exceed max_depth")

        if db_path is None:
            root = Path(__file__).resolve().parents[3]
            db_path = root / "data" / "learning" / "self_analysis_v2.sqlite3"

        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

        self.max_depth = max_depth
        self.time_limit = time_limit
        self.min_completed_depth = min_completed_depth

        self._initialize()

    @contextmanager
    def _connect(self):
        db = sqlite3.connect(self.db_path, timeout=15)
        try:
            db.execute("PRAGMA busy_timeout=15000")
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def _initialize(self):
        with self._connect() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS self_move_analysis (
                    game_id TEXT NOT NULL,
                    ply INTEGER NOT NULL,
                    position_fen TEXT NOT NULL,
                    played_move TEXT NOT NULL,
                    suggested_move TEXT,
                    best_score INTEGER NOT NULL,
                    played_score INTEGER NOT NULL,
                    evaluation_loss INTEGER NOT NULL,
                    category TEXT NOT NULL,
                    search_depth INTEGER NOT NULL,
                    timed_out INTEGER NOT NULL,
                    reference_depth INTEGER NOT NULL DEFAULT 0,
                    played_search_depth INTEGER NOT NULL DEFAULT 0,
                    reference_timed_out INTEGER NOT NULL DEFAULT 0,
                    played_timed_out INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (game_id, ply)
                )
            """)

            db.execute("""
                CREATE TABLE IF NOT EXISTS analyzed_games (
                    game_id TEXT PRIMARY KEY,
                    bot_color INTEGER NOT NULL,
                    analyzed_moves INTEGER NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
            """)

    @staticmethod
    def _initial_board(initial_fen: str) -> chess.Board:
        if not initial_fen or initial_fen == "startpos":
            return chess.Board()
        return chess.Board(initial_fen)

    @staticmethod
    def _category(loss: int) -> str:
        if loss >= 300:
            return "blunder"
        if loss >= 150:
            return "mistake"
        if loss >= 75:
            return "inaccuracy"
        return "acceptable"

    def is_analyzed(self, game_id: str) -> bool:
        with self._connect() as db:
            row = db.execute(
                "SELECT 1 FROM analyzed_games WHERE game_id = ?",
                (game_id,),
            ).fetchone()
        return row is not None

    def _search(self, board: chess.Board, max_depth: int | None = None):
        depth = self.max_depth if max_depth is None else max_depth
        return search_best_move(
            board.copy(stack=True),
            max_depth=depth,
            time_limit=self.time_limit,
        )

    def analyze_game(
        self,
        game_id: str,
        initial_fen: str,
        moves_uci: list[str],
        bot_color: chess.Color,
    ) -> dict:
        if not game_id:
            raise ValueError("game_id is required")

        if self.is_analyzed(game_id):
            return {
                "already_analyzed": True,
                "analyzed_moves": 0,
                "valid_moves": 0,
                "inconclusive_moves": 0,
                "categories": {},
            }

        board = self._initial_board(initial_fen)

        analyzed = 0
        valid = 0
        inconclusive = 0
        categories: dict[str, int] = {}

        for ply, move_uci in enumerate(moves_uci):
            try:
                move = chess.Move.from_uci(move_uci)
            except ValueError as exc:
                raise ValueError(
                    f"Invalid UCI move at ply {ply}: {move_uci}"
                ) from exc

            if move not in board.legal_moves:
                raise ValueError(
                    f"Illegal move at ply {ply}: {move_uci}"
                )

            if board.turn != bot_color:
                board.push(move)
                continue

            position_fen = board.fen()
            reference = self._search(board)

            reference_depth = int(reference.depth)
            reference_timeout = bool(reference.timed_out)

            suggested_move = (
                reference.move.uci()
                if reference.move is not None
                else None
            )

            board.push(move)

            best_score = 0
            played_score = 0
            loss = 0
            played_depth = 0
            played_timeout = False

            # A terminal position has an exact result, so no second
            # engine search is needed.
            terminal = board.is_game_over(claim_draw=True)

            if terminal:
                if board.is_checkmate():
                    played_score = 100000
                else:
                    played_score = 0

                played_depth = reference_depth

                comparable = (
                    reference.move is not None
                    and reference_depth >= self.min_completed_depth
                )

                if comparable:
                    best_score = int(reference.score)
                    loss = max(0, best_score - played_score)
                    category = self._category(loss)
                    valid += 1
                else:
                    category = "inconclusive"
                    inconclusive += 1

            else:
                # Compare equal root horizons. The reference line searches D
                # plies from the original position, so after the played move
                # the reply search must search D-1 plies from the child.
                reply_depth_limit = max(1, reference_depth - 1)
                reply = self._search(board, max_depth=reply_depth_limit)

                played_depth = int(reply.depth)
                played_timeout = bool(reply.timed_out)

                comparable = (
                    reference.move is not None
                    and reply.move is not None
                    and reference_depth >= self.min_completed_depth
                    and played_depth >= max(1, self.min_completed_depth - 1)
                    and reference_depth == played_depth + 1
                )

                if comparable:
                    best_score = int(reference.score)
                    # Child search score is from the opponent's
                    # perspective, so negate it.
                    played_score = -int(reply.score)

                    loss = max(0, best_score - played_score)
                    category = self._category(loss)
                    valid += 1
                else:
                    category = "inconclusive"
                    inconclusive += 1

            # search_depth is the comparable horizon measured from the
            # original position, not the raw child-search depth.
            search_depth = (
                min(reference_depth, played_depth + 1)
                if played_depth
                else reference_depth
            )

            with self._connect() as db:
                db.execute("""
                    INSERT OR IGNORE INTO self_move_analysis (
                        game_id, ply, position_fen,
                        played_move, suggested_move,
                        best_score, played_score,
                        evaluation_loss, category,
                        search_depth, timed_out,
                        reference_depth, played_search_depth,
                        reference_timed_out, played_timed_out
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    game_id,
                    ply,
                    position_fen,
                    move.uci(),
                    suggested_move,
                    best_score,
                    played_score,
                    loss,
                    category,
                    search_depth,
                    int(reference_timeout or played_timeout),
                    reference_depth,
                    played_depth,
                    int(reference_timeout),
                    int(played_timeout),
                ))

            analyzed += 1
            categories[category] = categories.get(category, 0) + 1

        with self._connect() as db:
            db.execute("""
                INSERT OR IGNORE INTO analyzed_games (
                    game_id, bot_color, analyzed_moves
                ) VALUES (?, ?, ?)
            """, (game_id, int(bot_color), analyzed))

        return {
            "already_analyzed": False,
            "analyzed_moves": analyzed,
            "valid_moves": valid,
            "inconclusive_moves": inconclusive,
            "categories": categories,
        }

    def get_game_report(self, game_id: str) -> list[dict]:
        with self._connect() as db:
            db.row_factory = sqlite3.Row
            rows = db.execute("""
                SELECT *
                FROM self_move_analysis
                WHERE game_id = ?
                ORDER BY ply
            """, (game_id,)).fetchall()

        return [dict(row) for row in rows]

    def get_totals(self) -> dict:
        with self._connect() as db:
            rows = db.execute("""
                SELECT category, COUNT(*)
                FROM self_move_analysis
                GROUP BY category
            """).fetchall()

            games = db.execute(
                "SELECT COUNT(*) FROM analyzed_games"
            ).fetchone()[0]

        return {
            "games": games,
            "categories": dict(rows),
        }

    def get_learning_report(self, recent_games: int = 10) -> dict:
        recent_games = max(1, min(int(recent_games), 100))

        with self._connect() as db:
            db.row_factory = sqlite3.Row

            totals = db.execute("""
                SELECT
                    COUNT(*) AS total_moves,
                    SUM(CASE WHEN category != 'inconclusive'
                        THEN 1 ELSE 0 END) AS valid_moves,
                    SUM(CASE WHEN category = 'inconclusive'
                        THEN 1 ELSE 0 END) AS inconclusive_moves,
                    COALESCE(SUM(CASE WHEN category != 'inconclusive'
                        THEN evaluation_loss ELSE 0 END), 0) AS total_loss,
                    COALESCE(AVG(CASE WHEN category != 'inconclusive'
                        THEN evaluation_loss END), 0) AS average_loss,
                    COALESCE(MAX(CASE WHEN category != 'inconclusive'
                        THEN evaluation_loss END), 0) AS maximum_loss
                FROM self_move_analysis
            """).fetchone()

            category_rows = db.execute("""
                SELECT category, COUNT(*) AS amount
                FROM self_move_analysis
                GROUP BY category
            """).fetchall()

            games = db.execute("""
                SELECT
                    g.game_id,
                    g.analyzed_moves,
                    g.created_at,
                    COUNT(a.ply) AS recorded_moves,
                    SUM(CASE WHEN a.category != 'inconclusive'
                        THEN 1 ELSE 0 END) AS valid_moves,
                    SUM(CASE WHEN a.category = 'inconclusive'
                        THEN 1 ELSE 0 END) AS inconclusive_moves,
                    COALESCE(AVG(CASE WHEN a.category != 'inconclusive'
                        THEN a.evaluation_loss END), 0) AS average_loss,
                    COALESCE(MAX(CASE WHEN a.category != 'inconclusive'
                        THEN a.evaluation_loss END), 0) AS maximum_loss
                FROM analyzed_games AS g
                LEFT JOIN self_move_analysis AS a
                    ON a.game_id = g.game_id
                GROUP BY g.game_id
                ORDER BY g.created_at DESC
                LIMIT ?
            """, (recent_games,)).fetchall()

            worst_moves = db.execute("""
                SELECT
                    game_id, ply, played_move, suggested_move,
                    evaluation_loss, category,
                    reference_depth, played_search_depth,
                    reference_timed_out, played_timed_out
                FROM self_move_analysis
                WHERE category != 'inconclusive'
                ORDER BY evaluation_loss DESC
                LIMIT 10
            """).fetchall()

            analyzed_games = db.execute(
                "SELECT COUNT(*) FROM analyzed_games"
            ).fetchone()[0]

        return {
            "games": analyzed_games,
            "total_moves": totals["total_moves"] or 0,
            "valid_moves": totals["valid_moves"] or 0,
            "inconclusive_moves": totals["inconclusive_moves"] or 0,
            "categories": {
                row["category"]: row["amount"]
                for row in category_rows
            },
            "average_loss": round(totals["average_loss"], 2),
            "maximum_loss": totals["maximum_loss"],
            "total_loss": totals["total_loss"],
            "recent_games": [dict(row) for row in games],
            "worst_moves": [dict(row) for row in worst_moves],
        }
