# Third-party notices

CHESS-AI depends on or can optionally communicate with the following third-party projects. Their names and licenses remain with their respective authors.

| Component | Role in CHESS-AI | License / notice |
|---|---|---|
| `chess` / python-chess | Move generation, board rules, PGN, and UCI communication | GPL-3.0-or-later. See the [upstream project](https://github.com/niklasf/python-chess). |
| NumPy | Numeric operations used by vision utilities | BSD-style license. See [NumPy licensing](https://numpy.org/about/). |
| OpenCV | Image processing and template matching | OpenCV 4.5+ is Apache-2.0; the `opencv-python` packaging project and bundled components have additional notices. See [OpenCV licensing](https://opencv.org/license/) and [opencv-python licensing](https://pypi.org/project/opencv-python/). |
| Stockfish (optional, external executable) | Optional UCI chess engine launched as a separate process | GPL-3.0. Stockfish is not included in this repository. See the [official Stockfish repository](https://github.com/official-stockfish/Stockfish) and [developer documentation](https://official-stockfish.github.io/docs/stockfish-wiki/Developers.html). |
| Lichess API | Optional online BOT integration | CHESS-AI calls the public Lichess API; Lichess is not bundled with this project. See the [Lichess API documentation](https://lichess.org/api). |

## Stockfish distribution note

This repository does not contain Stockfish source code, network files, or binaries. CHESS-AI discovers a separately installed UCI executable and starts it as a separate process. If you redistribute Stockfish itself, comply with its GPL-3.0 terms, including the applicable license and corresponding-source requirements.

## Dependency licenses

The project-level license does not replace third-party licenses. If you make a binary distribution or bundle dependencies, review and include the notices required by each dependency and each bundled binary.
