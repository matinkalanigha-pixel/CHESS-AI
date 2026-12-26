import chess
from .piece_classifier import PieceClassifier


class PositionReader:
    def __init__(self, template_dir="data/vision/templates"):
        self.classifier = PieceClassifier(template_dir)

    @staticmethod
    def create_fen(piece_grid, turn="w", castling="-",
                   en_passant="-", halfmove=0, fullmove=1):
        if len(piece_grid) != 8 or any(len(row) != 8 for row in piece_grid):
            raise ValueError("piece_grid must contain exactly 8 rows of 8 squares")
        allowed = set("PNBRQKpnbrqk.")
        if any(piece not in allowed for row in piece_grid for piece in row):
            raise ValueError("piece_grid contains an unknown piece label")
        if turn not in ("w", "b"):
            raise ValueError("turn must be 'w' or 'b'")
        if halfmove < 0 or fullmove < 1:
            raise ValueError("halfmove must be >= 0 and fullmove must be >= 1")

        rows = []

        for row in range(8):
            fen_row = ""
            empty_count = 0

            for col in range(8):
                piece = piece_grid[row][col]

                if piece == ".":
                    empty_count += 1
                else:
                    if empty_count:
                        fen_row += str(empty_count)
                        empty_count = 0

                    fen_row += piece

            if empty_count:
                fen_row += str(empty_count)

            rows.append(fen_row)

        placement = "/".join(rows)

        return (
            f"{placement} {turn} {castling} "
            f"{en_passant} {halfmove} {fullmove}"
        )

    def read_position(self, squares, threshold=0.28):
        grid = []
        unknown = []
        scores = []

        for index, square in enumerate(squares):
            label, score = self.classifier.classify(
                square, max_distance=threshold
            )

            row = index // 8
            col = index % 8
            square_name = f"{chr(97 + col)}{8 - row}"

            if label == "?":
                unknown.append(square_name)

            scores.append(score)

            if row >= len(grid):
                grid.append([])

            grid[row].append(label)

        return grid, unknown, scores

    @staticmethod
    def validate_fen(fen):
        try:
            board = chess.Board(fen)
            return board.status() == chess.STATUS_VALID, board.status()
        except ValueError:
            return False, None

    @staticmethod
    def print_grid(grid):
        print("\nRecognized board:")
        print("  a b c d e f g h")

        for index, row in enumerate(grid):
            print(f"{8 - index} " + " ".join(row))

        print()
