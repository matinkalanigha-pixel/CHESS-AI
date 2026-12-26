import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import chess

from chess_ai.learning.self_analysis import SelfGameAnalyzer


class TestSelfGameAnalyzer(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.analyzer = SelfGameAnalyzer(
            Path(self.temp.name) / "self-analysis.sqlite3",
            max_depth=3,
            time_limit=0.5,
            min_completed_depth=2,
        )

    def tearDown(self):
        self.temp.cleanup()

    def fake_search(self, move, score, depth=2, timed_out=False):
        return SimpleNamespace(
            move=chess.Move.from_uci(move),
            score=score,
            depth=depth,
            timed_out=timed_out,
        )

    def test_analyzes_only_bot_moves(self):
        result = self.analyzer.analyze_game(
            game_id="self-game-1",
            initial_fen="startpos",
            moves_uci=["e2e4", "e7e5", "g1f3"],
            bot_color=chess.WHITE,
        )

        self.assertEqual(result["analyzed_moves"], 2)
        self.assertEqual(
            len(self.analyzer.get_game_report("self-game-1")),
            2,
        )

    def test_duplicate_game_is_not_analyzed_twice(self):
        kwargs = dict(
            game_id="self-game-2",
            initial_fen="startpos",
            moves_uci=["e2e4", "e7e5"],
            bot_color=chess.WHITE,
        )

        self.analyzer.analyze_game(**kwargs)
        second = self.analyzer.analyze_game(**kwargs)

        self.assertTrue(second["already_analyzed"])
        self.assertEqual(
            len(self.analyzer.get_game_report("self-game-2")),
            1,
        )

    def test_rejects_illegal_moves(self):
        with self.assertRaises(ValueError):
            self.analyzer.analyze_game(
                game_id="bad-game",
                initial_fen="startpos",
                moves_uci=["e2e5"],
                bot_color=chess.WHITE,
            )

    def test_category_thresholds(self):
        self.assertEqual(self.analyzer._category(20), "acceptable")
        self.assertEqual(self.analyzer._category(75), "inaccuracy")
        self.assertEqual(self.analyzer._category(150), "mistake")
        self.assertEqual(self.analyzer._category(300), "blunder")

    @patch("chess_ai.learning.self_analysis.search_best_move")
    def test_completed_depth_is_accepted_even_if_deeper_search_timed_out(
        self, mock_search
    ):
        mock_search.side_effect = [
            self.fake_search("e2e4", 100, depth=2, timed_out=True),
            self.fake_search("e7e5", -50, depth=1, timed_out=True),
        ]

        result = self.analyzer.analyze_game(
            game_id="timeout-depth-2",
            initial_fen="startpos",
            moves_uci=["e2e4"],
            bot_color=chess.WHITE,
        )

        row = self.analyzer.get_game_report("timeout-depth-2")[0]

        self.assertEqual(result["valid_moves"], 1)
        self.assertEqual(row["category"], "acceptable")
        self.assertEqual(row["reference_depth"], 2)
        self.assertEqual(row["played_search_depth"], 1)
        self.assertEqual(row["timed_out"], 1)

    @patch("chess_ai.learning.self_analysis.search_best_move")
    def test_depth_zero_is_inconclusive(self, mock_search):
        mock_search.side_effect = [
            self.fake_search("e2e4", 100, depth=0, timed_out=True),
            self.fake_search("e7e5", -100000, depth=1, timed_out=True),
        ]

        result = self.analyzer.analyze_game(
            game_id="depth-zero",
            initial_fen="startpos",
            moves_uci=["e2e4"],
            bot_color=chess.WHITE,
        )

        row = self.analyzer.get_game_report("depth-zero")[0]

        self.assertEqual(result["valid_moves"], 0)
        self.assertEqual(result["inconclusive_moves"], 1)
        self.assertEqual(row["category"], "inconclusive")
        self.assertEqual(row["evaluation_loss"], 0)

    @patch("chess_ai.learning.self_analysis.search_best_move")
    def test_different_depths_are_inconclusive(self, mock_search):
        mock_search.side_effect = [
            self.fake_search("e2e4", 500, depth=3),
            self.fake_search("e7e5", -100000, depth=1),
        ]

        result = self.analyzer.analyze_game(
            game_id="different-depths",
            initial_fen="startpos",
            moves_uci=["e2e4"],
            bot_color=chess.WHITE,
        )

        row = self.analyzer.get_game_report("different-depths")[0]

        self.assertEqual(result["valid_moves"], 0)
        self.assertEqual(result["inconclusive_moves"], 1)
        self.assertEqual(row["category"], "inconclusive")

    @patch("chess_ai.learning.self_analysis.search_best_move")
    def test_same_completed_depth_is_comparable(self, mock_search):
        mock_search.side_effect = [
            self.fake_search("e2e4", 400, depth=2),
            self.fake_search("e7e5", -50, depth=1),
        ]

        result = self.analyzer.analyze_game(
            game_id="same-depth",
            initial_fen="startpos",
            moves_uci=["e2e4"],
            bot_color=chess.WHITE,
        )

        row = self.analyzer.get_game_report("same-depth")[0]

        self.assertEqual(result["valid_moves"], 1)
        self.assertEqual(row["evaluation_loss"], 350)
        self.assertEqual(row["category"], "blunder")


if __name__ == "__main__":
    unittest.main()
