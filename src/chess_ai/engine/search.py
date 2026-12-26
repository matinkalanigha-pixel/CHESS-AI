"""CHESS-AI search engine: iterative deepening, PVS, alpha-beta and TT."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Optional

import chess
import chess.polyglot

from .evaluation import MATE_SCORE, evaluate
from .see import PIECE_VALUES as SEE_PIECE_VALUES, static_exchange_evaluation
from ..prediction import OpponentPredictor

INFINITY = MATE_SCORE + 1
EXACT = 0
LOWER_BOUND = 1
UPPER_BOUND = 2

MAX_QUIESCENCE_DEPTH = 12
MAX_CHECK_EXTENSION = 8
MAX_TT_SIZE = 100_000
MATE_THRESHOLD = MATE_SCORE - 1_000


@dataclass
class SearchResult:
    move: Optional[chess.Move]
    score: int
    depth: int
    nodes: int
    elapsed: float
    timed_out: bool
    tt_hits: int = 0
    cutoffs: int = 0
    lmr_reductions: int = 0
    null_move_prunes: int = 0
    aspiration_researches: int = 0


@dataclass
class TTEntry:
    depth: int
    score: int
    flag: int
    best_move: Optional[chess.Move]
    generation: int = 0


class SearchTimeout(Exception):
    """Raised internally when the current search reaches its deadline."""


class SearchEngine:
    """Reusable engine instance.

    Reuse one instance between moves to retain its bounded transposition table
    and history heuristic. The table is keyed by position plus the 50-move
    counter; repetition-sensitive nodes are not stored or probed.
    """

    def __init__(
        self,
        time_limit: float | None = 1.0,
        opponent_id: str | None = None,
        game_id: str | None = None,
        *,
        use_null_move: bool = True,
        use_lmr: bool = True,
        use_aspiration: bool = True,
    ) -> None:
        self.time_limit = time_limit
        self.opponent_id = opponent_id
        self.game_id = game_id
        self.use_null_move = use_null_move
        self.use_lmr = use_lmr
        self.use_aspiration = use_aspiration

        self.start_time = 0.0
        self.deadline: float | None = None
        self.nodes = 0
        self.tt_hits = 0
        self.cutoffs = 0
        self.lmr_reductions = 0
        self.null_move_prunes = 0
        self.aspiration_researches = 0
        self.generation = 0

        self.transposition_table: dict[tuple[int, int], TTEntry] = {}
        self.killer_moves: dict[int, list[chess.Move]] = {}
        self.history_table: dict[tuple[chess.Color, int, int], int] = {}
        self.predictor = OpponentPredictor()
        self.prediction_order_cache: dict[tuple[int, int], dict[chess.Move, int]] = {}
        self.see_cache: dict[tuple[int, int, str], int] = {}

    # ------------------------------------------------------------------
    # Time and utility helpers
    # ------------------------------------------------------------------

    def check_time(self) -> None:
        if self.deadline is not None and time.monotonic() >= self.deadline:
            raise SearchTimeout

    @staticmethod
    def position_key(board: chess.Board) -> tuple[int, int]:
        return (
            chess.polyglot.zobrist_hash(board),
            min(board.halfmove_clock, 100),
        )

    @staticmethod
    def score_to_tt(score: int, ply: int) -> int:
        if score > MATE_THRESHOLD:
            return score + ply
        if score < -MATE_THRESHOLD:
            return score - ply
        return score

    @staticmethod
    def score_from_tt(score: int, ply: int) -> int:
        if score > MATE_THRESHOLD:
            return score - ply
        if score < -MATE_THRESHOLD:
            return score + ply
        return score

    @staticmethod
    def _has_sufficient_null_material(board: chess.Board, color: chess.Color) -> bool:
        """Avoid null pruning in sparse minor-piece/zugzwang endings."""
        queens = len(board.pieces(chess.QUEEN, color))
        rooks = len(board.pieces(chess.ROOK, color))
        minors = (
            len(board.pieces(chess.KNIGHT, color))
            + len(board.pieces(chess.BISHOP, color))
        )
        total_non_pawn_phase = (
            4 * (len(board.pieces(chess.QUEEN, chess.WHITE)) + len(board.pieces(chess.QUEEN, chess.BLACK)))
            + 2 * (len(board.pieces(chess.ROOK, chess.WHITE)) + len(board.pieces(chess.ROOK, chess.BLACK)))
            + len(board.pieces(chess.KNIGHT, chess.WHITE))
            + len(board.pieces(chess.KNIGHT, chess.BLACK))
            + len(board.pieces(chess.BISHOP, chess.WHITE))
            + len(board.pieces(chess.BISHOP, chess.BLACK))
        )
        own_has_major_or_two_minors = bool(queens or rooks or minors >= 2)
        return own_has_major_or_two_minors and total_non_pawn_phase >= 4

    @staticmethod
    def _is_quiet(board: chess.Board, move: chess.Move) -> bool:
        return not board.is_capture(move) and move.promotion is None

    def _see(self, board: chess.Board, move: chess.Move) -> int:
        key = (*self.position_key(board), move.uci())
        cached = self.see_cache.get(key)
        if cached is not None:
            return cached
        score = static_exchange_evaluation(board, move)
        if len(self.see_cache) >= 20_000:
            self.see_cache.clear()
        self.see_cache[key] = score
        return score

    # ------------------------------------------------------------------
    # Tactical fallback
    # ------------------------------------------------------------------

    def _allows_opponent_mate_in_one(self, board: chess.Board, move: chess.Move) -> bool:
        board.push(move)
        try:
            if board.is_checkmate():
                return False
            for reply in list(board.legal_moves):
                board.push(reply)
                try:
                    if board.is_checkmate():
                        return True
                finally:
                    board.pop()
            return False
        finally:
            board.pop()

    def _safe_fallback_move(self, board: chess.Board) -> tuple[Optional[chess.Move], int]:
        best_move = None
        best_score = -INFINITY
        for move in self.move_ordering(board, ply=0):
            if self._allows_opponent_mate_in_one(board, move):
                continue
            board.push(move)
            try:
                score = -evaluate(board)
            finally:
                board.pop()
            if score > best_score:
                best_score, best_move = score, move
        return best_move, best_score

    # ------------------------------------------------------------------
    # Transposition table
    # ------------------------------------------------------------------

    def store_tt(
        self,
        key: tuple[int, int],
        depth: int,
        score: int,
        flag: int,
        best_move: Optional[chess.Move],
        ply: int,
    ) -> None:
        old = self.transposition_table.get(key)
        if old is not None and old.depth > depth and flag != EXACT:
            return

        self.transposition_table[key] = TTEntry(
            depth=depth,
            score=self.score_to_tt(score, ply),
            flag=flag,
            best_move=best_move,
            generation=self.generation,
        )

        if len(self.transposition_table) > MAX_TT_SIZE:
            # Prefer evicting old, shallow entries. Sorting happens only when
            # the table crosses its hard memory bound.
            remove_count = max(1, MAX_TT_SIZE // 10)
            victims = sorted(
                self.transposition_table.items(),
                key=lambda item: (item[1].generation, item[1].depth),
            )[:remove_count]
            for old_key, _entry in victims:
                self.transposition_table.pop(old_key, None)

    # ------------------------------------------------------------------
    # Move ordering
    # ------------------------------------------------------------------

    def move_ordering(
        self,
        board: chess.Board,
        tt_move: chess.Move | None = None,
        ply: int = 0,
        prediction_scores: dict[chess.Move, int] | None = None,
    ) -> list[chess.Move]:
        moves = list(board.legal_moves)
        killers = self.killer_moves.get(ply, ())

        def priority(move: chess.Move) -> int:
            if move == tt_move:
                return 1_000_000

            score = 0
            if move.promotion:
                score += 120_000 + SEE_PIECE_VALUES.get(move.promotion, 0)

            if board.is_capture(move):
                see_score = self._see(board, move)
                victim = board.piece_at(move.to_square)
                victim_value = (
                    SEE_PIECE_VALUES[victim.piece_type]
                    if victim is not None
                    else SEE_PIECE_VALUES[chess.PAWN]  # en-passant
                )
                if see_score >= 0:
                    score += 35_000 + see_score * 4 + victim_value // 5
                else:
                    # Losing captures remain searchable but follow quiet
                    # killers and promising captures.
                    score += 1_000 + see_score * 2 + victim_value // 20

            if move in killers:
                score += 8_000

            history_key = (board.turn, move.from_square, move.to_square)
            score += min(5_000, self.history_table.get(history_key, 0))

            if prediction_scores:
                score += prediction_scores.get(move, 0)
            return score

        moves.sort(key=priority, reverse=True)
        return moves

    def opponent_prediction_scores(
        self,
        board: chess.Board,
        ply: int,
    ) -> dict[chess.Move, int] | None:
        """Use opponent behaviour only at root opponent replies.

        Local games have no opponent profile and skip prediction entirely.
        The predictor may reorder legal replies, but never filters them.
        """
        if ply != 1 or not self.opponent_id:
            return None

        key = self.position_key(board)
        cached = self.prediction_order_cache.get(key)
        if cached is not None:
            return cached

        self.check_time()
        legal_moves = list(board.legal_moves)
        if not legal_moves:
            return {}

        prediction = self.predictor.predict(
            board,
            top_n=len(legal_moves),
            opponent_id=self.opponent_id,
            exclude_game_id=self.game_id,
        )
        if not prediction.candidates:
            return {}

        rank_values = [item.rank_score for item in prediction.candidates]
        minimum = min(rank_values)
        maximum = max(rank_values)
        spread = maximum - minimum
        scores: dict[chess.Move, int] = {}

        for item in prediction.candidates:
            normalized = (
                (item.rank_score - minimum) / spread if spread > 0 else 0.0
            )
            behavioral_priority = int(normalized * 2_500)
            probability_priority = int(item.probability * 1_000)
            tactical_priority = min(500, max(0, item.score // 20))
            scores[item.move] = (
                behavioral_priority + probability_priority + tactical_priority
            )

        if len(self.prediction_order_cache) >= 512:
            self.prediction_order_cache.clear()
        self.prediction_order_cache[key] = scores
        self.check_time()
        return scores

    # ------------------------------------------------------------------
    # Quiescence search
    # ------------------------------------------------------------------

    def quiescence(
        self,
        board: chess.Board,
        alpha: int,
        beta: int,
        ply: int = 0,
        qdepth: int = 0,
        check_extensions: int = 0,
    ) -> int:
        self.nodes += 1
        self.check_time()

        if board.is_checkmate():
            return -MATE_SCORE + ply
        if board.is_game_over(claim_draw=True):
            return 0

        in_check = board.is_check()
        if not in_check:
            stand_pat = evaluate(board)
            if stand_pat >= beta:
                return stand_pat
            if stand_pat > alpha:
                alpha = stand_pat
            if qdepth >= MAX_QUIESCENCE_DEPTH:
                return alpha
            moves = [
                move for move in board.legal_moves
                if board.is_capture(move) or move.promotion
            ]
        else:
            # A checked side may not stand pat. All legal evasions are searched,
            # even after the ordinary tactical depth has been reached.
            moves = list(board.legal_moves)
            if not moves:
                return -MATE_SCORE + ply

        moves = self.move_ordering(board, ply=ply)
        if not in_check:
            moves = [
                move for move in moves
                if board.is_capture(move) or move.promotion
            ]

        for move in moves:
            self.check_time()
            gives_check = board.gives_check(move)
            see_score = self._see(board, move) if board.is_capture(move) else 0
            # Conservative delta pruning: never prune promotions/checks or
            # evasions, and only prune clearly losing captures well below alpha.
            if (
                not in_check
                and qdepth >= 2
                and board.is_capture(move)
                and not move.promotion
                and not gives_check
                and see_score < -150
            ):
                victim = board.piece_at(move.to_square)
                victim_value = (
                    SEE_PIECE_VALUES[victim.piece_type]
                    if victim is not None else SEE_PIECE_VALUES[chess.PAWN]
                )
                if stand_pat + victim_value + see_score + 80 < alpha:
                    continue

            board.push(move)
            try:
                if (
                    in_check
                    and qdepth >= MAX_QUIESCENCE_DEPTH
                    and gives_check
                    and check_extensions >= MAX_CHECK_EXTENSION
                ):
                    # Bounded emergency leaf after an unusually long chain of
                    # consecutive checks. Every legal evasion was still made.
                    if board.is_checkmate():
                        score = MATE_SCORE - (ply + 1)
                    elif board.is_game_over(claim_draw=True):
                        score = 0
                    else:
                        score = -evaluate(board)
                else:
                    score = -self.quiescence(
                        board,
                        -beta,
                        -alpha,
                        ply + 1,
                        qdepth + 1,
                        check_extensions + 1 if in_check and gives_check else 0,
                    )
            finally:
                board.pop()

            if score >= beta:
                return score
            if score > alpha:
                alpha = score

        return alpha

    # ------------------------------------------------------------------
    # Negamax + PVS + LMR + Null Move Pruning
    # ------------------------------------------------------------------

    def negamax(
        self,
        board: chess.Board,
        depth: int,
        alpha: int,
        beta: int,
        ply: int = 0,
        allow_null: bool = True,
    ) -> tuple[int, Optional[chess.Move]]:
        self.nodes += 1
        self.check_time()

        if board.is_checkmate():
            return -MATE_SCORE + ply, None
        if board.is_game_over(claim_draw=True):
            return 0, None

        if depth <= 0:
            return self.quiescence(board, alpha, beta, ply), None

        in_check = board.is_check()

        repetition_sensitive = (
            board.is_repetition(2) or board.can_claim_threefold_repetition()
        )
        alpha_original = alpha
        beta_original = beta
        key = self.position_key(board)

        tt_entry = None if repetition_sensitive else self.transposition_table.get(key)
        tt_move = None
        if tt_entry is not None:
            self.tt_hits += 1
            tt_move = tt_entry.best_move
            tt_score = self.score_from_tt(tt_entry.score, ply)
            if tt_entry.depth >= depth:
                if tt_entry.flag == EXACT:
                    return tt_score, tt_move
                if tt_entry.flag == LOWER_BOUND:
                    alpha = max(alpha, tt_score)
                elif tt_entry.flag == UPPER_BOUND:
                    beta = min(beta, tt_score)
                if alpha >= beta:
                    return tt_score, tt_move

        # Null move is disabled in check, at the root, in repetition-sensitive
        # positions, and in pawn-only/king-and-pawn endings (zugzwang risk).
        if (
            self.use_null_move
            and allow_null
            and ply > 0
            and depth >= 3
            and not in_check
            and not repetition_sensitive
            and abs(beta) < MATE_THRESHOLD
            and self._has_sufficient_null_material(board, board.turn)
        ):
            reduction = 2 + (1 if depth >= 7 else 0)
            board.push(chess.Move.null())
            try:
                null_score, _ = self.negamax(
                    board,
                    depth - 1 - reduction,
                    -beta,
                    -beta + 1,
                    ply + 1,
                    allow_null=False,
                )
                null_score = -null_score
            finally:
                board.pop()
            if null_score >= beta:
                # Deep fail-highs receive a verification search without another
                # null move. This reduces zugzwang-related false cutoffs.
                verified = True
                if depth >= 7:
                    verify_score, _ = self.negamax(
                        board,
                        depth - 1 - reduction,
                        beta - 1,
                        beta,
                        ply,
                        allow_null=False,
                    )
                    verified = verify_score >= beta
                if verified:
                    self.null_move_prunes += 1
                    self.store_tt(key, depth, null_score, LOWER_BOUND, tt_move, ply)
                    return null_score, tt_move

        prediction_scores = self.opponent_prediction_scores(board, ply)
        moves = self.move_ordering(board, tt_move, ply, prediction_scores)
        if not moves:
            return (-MATE_SCORE + ply if in_check else 0), None

        best_move: Optional[chess.Move] = None
        best_score = -INFINITY
        killers = self.killer_moves.get(ply, ())

        for move_index, move in enumerate(moves):
            self.check_time()
            quiet = self._is_quiet(board, move)
            gives_check = board.gives_check(move)
            is_killer = move in killers

            board.push(move)
            try:
                reducible = (
                    self.use_lmr
                    and move_index >= 3
                    and depth >= 3
                    and ply > 0
                    and not in_check
                    and quiet
                    and not gives_check
                    and not is_killer
                    and move != tt_move
                )

                reduction = 0
                if reducible:
                    reduction = 1
                    if depth >= 5 and move_index >= 8:
                        reduction = 2
                    if depth >= 8 and move_index >= 12:
                        reduction = 3
                    reduction = min(reduction, depth - 2)
                    self.lmr_reductions += 1

                if move_index == 0:
                    child_score, _ = self.negamax(
                        board, depth - 1, -beta, -alpha, ply + 1
                    )
                    score = -child_score
                else:
                    search_depth = depth - 1 - reduction
                    child_score, _ = self.negamax(
                        board,
                        search_depth,
                        -alpha - 1,
                        -alpha,
                        ply + 1,
                    )
                    score = -child_score

                    # If a reduced search improves alpha, verify at full depth.
                    if reduction and score > alpha:
                        child_score, _ = self.negamax(
                            board,
                            depth - 1,
                            -alpha - 1,
                            -alpha,
                            ply + 1,
                        )
                        score = -child_score

                    # PVS full-window re-search for a possible new PV move.
                    if alpha < score < beta:
                        child_score, _ = self.negamax(
                            board,
                            depth - 1,
                            -beta,
                            -alpha,
                            ply + 1,
                        )
                        score = -child_score
            finally:
                board.pop()

            if score > best_score:
                best_score = score
                best_move = move
            if score > alpha:
                alpha = score

            if alpha >= beta:
                self.cutoffs += 1
                if quiet:
                    killers_list = self.killer_moves.setdefault(ply, [])
                    if move not in killers_list:
                        killers_list.insert(0, move)
                        del killers_list[2:]
                    history_key = (board.turn, move.from_square, move.to_square)
                    bonus = depth * depth
                    self.history_table[history_key] = min(
                        50_000,
                        self.history_table.get(history_key, 0) + bonus,
                    )
                break

        if best_score <= alpha_original:
            flag = UPPER_BOUND
        elif best_score >= beta_original:
            flag = LOWER_BOUND
        else:
            flag = EXACT

        if not repetition_sensitive:
            self.store_tt(key, depth, best_score, flag, best_move, ply)
        return best_score, best_move

    # ------------------------------------------------------------------
    # Iterative deepening and aspiration windows
    # ------------------------------------------------------------------

    def _root_iteration(
        self,
        board: chess.Board,
        depth: int,
        previous_score: int | None,
    ) -> tuple[int, Optional[chess.Move]]:
        if (
            not self.use_aspiration
            or previous_score is None
            or depth < 4
            or abs(previous_score) >= MATE_THRESHOLD
        ):
            return self.negamax(board, depth, -INFINITY, INFINITY)

        delta = 35
        alpha = max(-INFINITY, previous_score - delta)
        beta = min(INFINITY, previous_score + delta)

        while True:
            self.check_time()
            score, move = self.negamax(board, depth, alpha, beta)
            if score <= alpha:
                self.aspiration_researches += 1
                delta *= 2
                alpha = max(-INFINITY, score - delta)
                beta = min(INFINITY, (alpha + beta) // 2)
            elif score >= beta:
                self.aspiration_researches += 1
                delta *= 2
                alpha = max(-INFINITY, (alpha + beta) // 2)
                beta = min(INFINITY, score + delta)
            else:
                return score, move
            if alpha <= -INFINITY and beta >= INFINITY:
                return self.negamax(board, depth, -INFINITY, INFINITY)

    def search(self, board: chess.Board, max_depth: int = 8) -> SearchResult:
        if not isinstance(board, chess.Board):
            raise TypeError("board must be a chess.Board instance")
        if max_depth < 1:
            raise ValueError("max_depth must be at least 1")
        if self.time_limit is not None and self.time_limit <= 0:
            raise ValueError("time_limit must be positive")

        self.start_time = time.monotonic()
        self.deadline = (
            self.start_time + self.time_limit
            if self.time_limit is not None else None
        )
        self.generation += 1
        self.nodes = self.tt_hits = self.cutoffs = 0
        self.lmr_reductions = self.null_move_prunes = self.aspiration_researches = 0
        self.killer_moves.clear()
        self.prediction_order_cache.clear()
        self.see_cache.clear()

        # Keep history across moves, but decay it to avoid stale saturation.
        self.history_table = {
            key: value // 2
            for key, value in self.history_table.items()
            if value // 2 > 0
        }

        legal_moves = list(board.legal_moves)
        if not legal_moves:
            score = -MATE_SCORE if board.is_checkmate() else 0
            return SearchResult(None, score, 0, 0, 0.0, False)

        # Refresh the model on each search. If opponent_id is None this also
        # clears any previous profile, preventing a stale opponent from leaking.
        self.predictor.prepare(self.opponent_id, self.game_id)

        best_move = legal_moves[0]
        best_score = evaluate(board)
        completed_depth = 0
        timed_out = False
        previous_score: int | None = None

        for depth in range(1, max_depth + 1):
            try:
                self.check_time()
                score, move = self._root_iteration(board, depth, previous_score)
                if move is not None:
                    best_move, best_score = move, score
                completed_depth = depth
                previous_score = score
            except SearchTimeout:
                timed_out = True
                break

        if completed_depth < 2:
            safe_move, safe_score = self._safe_fallback_move(board)
            if safe_move is not None:
                best_move, best_score = safe_move, safe_score

        elapsed = time.monotonic() - self.start_time
        return SearchResult(
            move=best_move,
            score=best_score,
            depth=completed_depth,
            nodes=self.nodes,
            elapsed=elapsed,
            timed_out=timed_out,
            tt_hits=self.tt_hits,
            cutoffs=self.cutoffs,
            lmr_reductions=self.lmr_reductions,
            null_move_prunes=self.null_move_prunes,
            aspiration_researches=self.aspiration_researches,
        )


def search_best_move(
    board: chess.Board,
    max_depth: int = 8,
    time_limit: float | None = 1.0,
    opponent_id: str | None = None,
    game_id: str | None = None,
    *,
    engine: SearchEngine | None = None,
) -> SearchResult:
    """Search for a move. Pass ``engine`` to retain TT/history across moves."""
    if engine is None:
        engine = SearchEngine(
            time_limit=time_limit,
            opponent_id=opponent_id,
            game_id=game_id,
        )
    else:
        engine.time_limit = time_limit
        engine.opponent_id = opponent_id
        engine.game_id = game_id
    return engine.search(board, max_depth=max_depth)


def find_best_move(
    board: chess.Board,
    depth: int = 6,
    time_limit: float = 1.0,
) -> tuple[Optional[chess.Move], int]:
    """Backward-compatible API returning ``(best_move, evaluation_score)``."""
    result = search_best_move(board, max_depth=depth, time_limit=time_limit)
    return result.move, result.score
