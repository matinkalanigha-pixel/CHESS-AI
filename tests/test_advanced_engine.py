import unittest
from unittest.mock import patch

import chess

from chess_ai.engine.evaluation import evaluate, evaluate_white
from chess_ai.engine.search import SearchEngine, search_best_move
from chess_ai.engine.see import static_exchange_evaluation


class TestAdvancedEvaluation(unittest.TestCase):
    def test_start_position_is_zero_and_mirror_symmetric(self):
        board = chess.Board()
        self.assertEqual(evaluate(board), 0)
        mirrored = board.mirror()
        self.assertEqual(evaluate(board), -evaluate(mirrored))

    def test_bishop_pair_has_positive_bonus(self):
        one_bishop = chess.Board("4k3/8/8/8/8/8/8/2B1K3 w - - 0 1")
        bishop_pair = chess.Board("4k3/8/8/8/8/8/8/2BBK3 w - - 0 1")
        self.assertGreater(evaluate_white(bishop_pair), evaluate_white(one_bishop))

    def test_passed_pawn_is_recognized(self):
        passed = chess.Board("4k3/8/8/8/4P3/8/8/4K3 w - - 0 1")
        blocked = chess.Board("4k3/8/4p3/8/4P3/8/8/4K3 w - - 0 1")
        self.assertGreater(evaluate_white(passed), evaluate_white(blocked))


class TestStaticExchangeEvaluation(unittest.TestCase):
    def test_free_queen_capture(self):
        board = chess.Board("4k3/8/8/4q3/3P4/8/8/4K3 w - - 0 1")
        move = chess.Move.from_uci("d4e5")
        self.assertEqual(static_exchange_evaluation(board, move), 900)

    def test_losing_rook_capture_is_negative(self):
        board = chess.Board("r6k/p7/8/8/8/8/8/R6K w - - 0 1")
        move = chess.Move.from_uci("a1a7")
        self.assertEqual(static_exchange_evaluation(board, move), -400)

    def test_quiet_move_returns_zero(self):
        board = chess.Board()
        self.assertEqual(
            static_exchange_evaluation(board, chess.Move.from_uci("e2e4")),
            0,
        )

    def test_see_does_not_modify_board(self):
        board = chess.Board("4k3/8/8/4q3/3P4/8/8/4K3 w - - 0 1")
        before = (board.fen(), list(board.move_stack))
        static_exchange_evaluation(board, chess.Move.from_uci("d4e5"))
        self.assertEqual((board.fen(), list(board.move_stack)), before)


class TestSearchImprovements(unittest.TestCase):
    def test_transposition_table_is_retained_when_engine_is_reused(self):
        engine = SearchEngine(time_limit=1.5)
        board = chess.Board()
        first = engine.search(board, max_depth=2)
        entry_count = len(engine.transposition_table)
        self.assertGreater(entry_count, 0)

        second = engine.search(board, max_depth=2)
        self.assertEqual(len(engine.transposition_table), entry_count)
        self.assertGreater(second.tt_hits, 0)
        self.assertEqual(first.move, second.move)

    def test_local_search_skips_opponent_predictor(self):
        engine = SearchEngine(time_limit=1.0)
        with patch.object(engine.predictor, "predict") as predict:
            result = engine.search(chess.Board(), max_depth=2)
        self.assertIsNotNone(result.move)
        predict.assert_not_called()
        self.assertEqual(engine.prediction_order_cache, {})

    def test_engine_flags_can_be_disabled(self):
        engine = SearchEngine(
            time_limit=1.0,
            use_null_move=False,
            use_lmr=False,
            use_aspiration=False,
        )
        result = engine.search(chess.Board(), max_depth=2)
        self.assertIsNotNone(result.move)
        self.assertEqual(result.null_move_prunes, 0)
        self.assertEqual(result.lmr_reductions, 0)
        self.assertEqual(result.aspiration_researches, 0)

    def test_public_api_can_reuse_engine(self):
        engine = SearchEngine(time_limit=1.0)
        result = search_best_move(
            chess.Board(), max_depth=2, time_limit=1.0, engine=engine
        )
        self.assertIsNotNone(result.move)
        self.assertGreater(len(engine.transposition_table), 0)


if __name__ == "__main__":
    unittest.main()
