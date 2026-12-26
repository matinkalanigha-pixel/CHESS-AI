import os
import shutil
import unittest
from unittest.mock import patch

import chess

from chess_ai.engine.external import ExternalEngine, choose_move, find_uci_binary
from chess_ai.engine.search import SearchEngine
from chess_ai.engine.time_manager import allocate_time, clock_seconds


class TestTimeManager(unittest.TestCase):
    def test_budget_scales_with_clock(self):
        self.assertLess(allocate_time(10), allocate_time(100))

    def test_never_exceeds_quarter_of_clock(self):
        for remaining in (0.5, 2, 10, 60, 300, 3600):
            self.assertLessEqual(allocate_time(remaining, increment=30), 0.25 * remaining + 1e-9)

    def test_never_exceeds_clock_minus_reserve(self):
        self.assertLessEqual(allocate_time(0.4, increment=5), max(0.05, 0.4 - 0.3) + 1e-9)

    def test_minimum_when_clock_empty(self):
        self.assertEqual(allocate_time(0), 0.05)
        self.assertEqual(allocate_time(-3), 0.05)

    def test_increment_adds_time(self):
        self.assertGreater(allocate_time(60, increment=3), allocate_time(60, increment=0))

    def test_invalid_moves_to_go_rejected(self):
        with self.assertRaises(ValueError):
            allocate_time(60, moves_to_go=0)

    def test_clock_seconds_from_lichess_state(self):
        state = {"wtime": 300000, "btime": 120000, "winc": 3000, "binc": 2000}
        self.assertEqual(clock_seconds(state, True), (300.0, 3.0))
        self.assertEqual(clock_seconds(state, False), (120.0, 2.0))

    def test_clock_seconds_missing_returns_none(self):
        self.assertIsNone(clock_seconds({}, True))

    def test_clock_seconds_accepts_millis_dict(self):
        state = {"wtime": {"millis": 60000}, "winc": {"millis": 1000}}
        self.assertEqual(clock_seconds(state, True), (60.0, 1.0))


class TestExternalFallback(unittest.TestCase):
    def test_find_uci_binary_ignores_missing_path(self):
        with patch.dict(os.environ, {"STOCKFISH_PATH": "/nonexistent/sf"}), \
             patch("shutil.which", return_value=None):
            self.assertIsNone(find_uci_binary())

    def test_choose_move_falls_back_to_internal_without_external(self):
        board = chess.Board()
        move = choose_move(board, 0.2, external=None, max_depth=2)
        self.assertIsNotNone(move)
        self.assertIn(move, board.legal_moves)

    def test_choose_move_uses_internal_when_external_returns_illegal(self):
        class BadExternal:
            def best_move(self, board, time_limit):
                return chess.Move.from_uci("a1a8")  # illegal from start position

        board = chess.Board()
        move = choose_move(board, 0.2, external=BadExternal(), max_depth=2)
        self.assertIn(move, board.legal_moves)

    def test_invalid_skill_level_rejected_before_launch(self):
        stockfish = find_uci_binary()
        if stockfish is None:
            self.skipTest("no UCI engine installed")
        with self.assertRaises(ValueError):
            ExternalEngine(stockfish, skill_level=99)


@unittest.skipUnless(find_uci_binary() is not None, "Stockfish not installed")
class TestRealStockfish(unittest.TestCase):
    def test_returns_legal_move(self):
        with ExternalEngine(find_uci_binary(), hash_mb=16) as engine:
            board = chess.Board()
            move = engine.best_move(board, 0.2)
            self.assertIn(move, board.legal_moves)

    def test_finds_mate_in_one(self):
        board = chess.Board("6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1")
        with ExternalEngine(find_uci_binary(), hash_mb=16) as engine:
            self.assertEqual(engine.best_move(board, 0.5).uci(), "a1a8")


if __name__ == "__main__":
    unittest.main()
