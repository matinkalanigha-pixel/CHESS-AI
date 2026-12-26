import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import cv2
import numpy as np

from chess_ai.vision.piece_classifier import PieceClassifier
from chess_ai.vision.position_reader import PositionReader


class TestPieceClassifier(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / "P").mkdir()
        image = np.zeros((64, 64, 3), dtype=np.uint8)
        image[12:52, 24:40] = 255
        cv2.imwrite(str(self.root / "P" / "sample_0001.png"), image)

    def tearDown(self):
        self.temp.cleanup()

    def test_templates_are_cached_between_classifications(self):
        classifier = PieceClassifier(self.root)
        fake_features = {"hog": np.ones(576), "brightness": 1.0, "occupancy": 0.2}
        with patch.object(classifier, "extract_features", return_value=fake_features) as extract:
            first = classifier.load_templates()
            second = classifier.load_templates()
        self.assertEqual(len(first), 1)
        self.assertEqual(len(second), 1)
        extract.assert_called_once()

    def test_refresh_templates_forces_reload(self):
        classifier = PieceClassifier(self.root)
        fake_features = {"hog": np.ones(576), "brightness": 1.0, "occupancy": 0.2}
        with patch.object(classifier, "extract_features", return_value=fake_features) as extract:
            classifier.load_templates()
            classifier.refresh_templates()
        self.assertEqual(extract.call_count, 2)

    def test_threshold_compatibility_argument(self):
        classifier = PieceClassifier(self.root)
        features = {"hog": np.ones(576), "brightness": 0.5, "occupancy": 0.2}
        with patch.object(classifier, "extract_features", return_value=features), patch.object(
            classifier, "load_templates", return_value=[{"label": "P", "features": features}]
        ):
            label, score = classifier.classify(
                np.zeros((64, 64, 3), dtype=np.uint8), threshold=0.28
            )
        self.assertEqual(label, "P")
        self.assertEqual(score, 0.0)


class TestPositionReader(unittest.TestCase):
    def test_create_fen_from_valid_grid(self):
        grid = [
            list("rnbqkbnr"),
            list("pppppppp"),
            list("........"),
            list("........"),
            list("........"),
            list("........"),
            list("PPPPPPPP"),
            list("RNBQKBNR"),
        ]
        fen = PositionReader.create_fen(grid)
        self.assertEqual(
            fen,
            "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w - - 0 1",
        )

    def test_create_fen_rejects_bad_grid_dimensions(self):
        with self.assertRaises(ValueError):
            PositionReader.create_fen([["."]])

    def test_create_fen_rejects_unknown_piece(self):
        grid = [["."] * 8 for _ in range(8)]
        grid[0][0] = "?"
        with self.assertRaises(ValueError):
            PositionReader.create_fen(grid)

    def test_read_position_uses_distance_scale(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            reader = PositionReader(temp_dir)
        reader.classifier = Mock()
        reader.classifier.classify.return_value = (".", 1.0)
        reader.read_position([np.zeros((64, 64, 3), dtype=np.uint8) for _ in range(64)])
        self.assertEqual(reader.classifier.classify.call_count, 64)
        self.assertEqual(reader.classifier.classify.call_args.kwargs["max_distance"], 0.28)


if __name__ == "__main__":
    unittest.main()
