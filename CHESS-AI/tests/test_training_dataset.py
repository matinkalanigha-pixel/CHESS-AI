import io
import unittest

from chess_ai.training.pgn_dataset import iter_pgn_positions


class TestOutcomeDatasetExport(unittest.TestCase):
    def test_labels_are_from_side_to_move_perspective(self):
        pgn = io.StringIO(
            '[Event "Sample"]\n[Site "local-test"]\n'
            '[Result "1-0"]\n\n1. e4 e5 2. Nf3 Nc6 1-0\n'
        )
        rows = list(iter_pgn_positions(pgn, source="memory.pgn"))
        self.assertEqual(len(rows), 4)
        self.assertEqual(rows[0]["target_side_to_move"], 1.0)
        self.assertEqual(rows[1]["target_side_to_move"], -1.0)
        self.assertEqual(rows[2]["target_side_to_move"], 1.0)
        self.assertEqual(rows[3]["target_side_to_move"], -1.0)
        self.assertEqual(rows[0]["target_type"], "game_outcome")

    def test_unfinished_games_are_skipped_by_default(self):
        pgn = io.StringIO('[Event "Unfinished"]\n[Result "*"]\n\n1. d4 d5 *\n')
        self.assertEqual(list(iter_pgn_positions(pgn)), [])

    def test_unfinished_games_can_be_exported_without_labels(self):
        pgn = io.StringIO('[Event "Unfinished"]\n[Result "*"]\n\n1. d4 d5 *\n')
        rows = list(iter_pgn_positions(pgn, include_unfinished=True))
        self.assertEqual(len(rows), 2)
        self.assertIsNone(rows[0]["target_side_to_move"])


if __name__ == "__main__":
    unittest.main()
