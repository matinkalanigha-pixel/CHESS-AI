import unittest

import chess

from chess_ai.engine.guard import pick_safe_move, worst_fork_loss, worst_opponent_gain
from chess_ai.learning.opponent_weakness import OpponentWeaknessTracker


class TestMaterialGuard(unittest.TestCase):
    def test_hanging_queen_move_is_detected(self):
        # Black pawn on e6 attacks d5: Qd5 hangs the queen.
        board = chess.Board("4k3/8/4p3/8/8/8/8/3QK3 w - - 0 1")
        self.assertGreaterEqual(worst_opponent_gain(board, chess.Move.from_uci("d1d5")), 800)

    def test_guard_replaces_hanging_move(self):
        board = chess.Board("4k3/8/4p3/8/8/8/8/3QK3 w - - 0 1")
        chosen = pick_safe_move(board, chess.Move.from_uci("d1d5"))
        self.assertNotEqual(chosen, chess.Move.from_uci("d1d5"))
        self.assertLessEqual(worst_opponent_gain(board, chosen), 150)

    def test_safe_move_is_kept(self):
        board = chess.Board()
        move = chess.Move.from_uci("e2e4")
        self.assertEqual(pick_safe_move(board, move), move)


class TestForkGuard(unittest.TestCase):
    # Black knight on b4 can jump to c2, attacking undefended Ra1 and Be3.
    FEN = "4k3/8/8/8/1n6/4B3/8/R3K3 w - - 0 1"

    def test_fork_is_detected_after_king_move(self):
        board = chess.Board(self.FEN)
        self.assertGreaterEqual(worst_fork_loss(board, chess.Move.from_uci("e1f1")), 335)

    def test_guard_avoids_fork_move(self):
        board = chess.Board(self.FEN)
        chosen = pick_safe_move(board, chess.Move.from_uci("e1f1"))
        self.assertNotEqual(chosen, chess.Move.from_uci("e1f1"))


class TestOpponentWeakness(unittest.TestCase):
    def test_opponent_hanging_queen_is_a_blunder(self):
        # Black to move; the white rook on d1 attacks the black queen on d5.
        # Black plays a king move and leaves the queen en prise.
        before = chess.Board("4k3/8/8/3q4/8/8/8/3RK3 b - - 0 1")
        tracker = OpponentWeaknessTracker(depth=2)
        verdict = tracker.analyse(before, chess.Move.from_uci("e8f8"))
        self.assertIsNotNone(verdict)
        self.assertEqual(verdict.category, "blunder")

    def test_neutral_move_is_not_flagged(self):
        # Quiet king-and-pawn position: moving the king is not a blunder.
        before = chess.Board("4k3/8/8/8/8/8/8/4K3 b - - 0 1")
        tracker = OpponentWeaknessTracker(depth=2)
        verdict = tracker.analyse(before, chess.Move.from_uci("e8d8"))
        self.assertEqual(verdict.category, "ok")

    def test_clock_filter_skips_analysis(self):
        tracker = OpponentWeaknessTracker(min_clock_seconds=20)
        self.assertFalse(tracker.clock_allows(5))
        self.assertTrue(tracker.clock_allows(120))
        self.assertTrue(tracker.clock_allows(None))

    def test_summary_and_weakest_phase(self):
        tracker = OpponentWeaknessTracker(depth=2)
        before = chess.Board("4k3/8/8/3q4/8/8/8/3RK3 b - - 0 1")
        tracker.analyse(before, chess.Move.from_uci("e8f8"))
        self.assertEqual(tracker.weakest_phase(), "endgame")


if __name__ == "__main__":
    unittest.main()
