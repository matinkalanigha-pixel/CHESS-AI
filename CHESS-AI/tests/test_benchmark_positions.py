import unittest

import chess

from tests.benchmark.positions import POSITIONS


class TestBenchmarkPositions(unittest.TestCase):
    def test_all_positions_are_valid_and_have_legal_moves(self):
        for position in POSITIONS:
            with self.subTest(position=position["name"]):
                board = chess.Board(position["fen"])
                self.assertTrue(board.is_valid())
                self.assertTrue(any(board.legal_moves))

    def test_mate_in_one_positions_really_have_a_mating_move(self):
        for position in POSITIONS:
            if position["test"] != "mate_in_one":
                continue
            with self.subTest(position=position["name"]):
                board = chess.Board(position["fen"])
                has_mate = False
                for move in board.legal_moves:
                    board.push(move)
                    has_mate = board.is_checkmate()
                    board.pop()
                    if has_mate:
                        break
                self.assertTrue(has_mate)

    def test_check_evasion_position_starts_with_side_to_move_in_check(self):
        positions = [p for p in POSITIONS if p["test"] == "check_evasion"]
        self.assertEqual(len(positions), 1)
        board = chess.Board(positions[0]["fen"])
        self.assertTrue(board.is_check())
        self.assertTrue(any(board.legal_moves))


if __name__ == "__main__":
    unittest.main()
