"""Small functional positions used by the CHESS-AI benchmark.

These positions check basic search behavior (legal move generation, mate-in-one,
check evasion, and a simple endgame). They are not an Elo test suite.
"""

POSITIONS = [
    {
        "name": "Starting Position",
        "category": "opening",
        "test": "legal",
        "fen": "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
    },
    {
        "name": "Mate In One A",
        "category": "tactical",
        "test": "mate_in_one",
        "fen": "7k/4Q3/6K1/8/8/8/8/8 w - - 0 1",
    },
    {
        "name": "Mate In One B",
        "category": "tactical",
        "test": "mate_in_one",
        "fen": "8/8/8/8/8/2K5/3Q4/k7 w - - 0 1",
    },
    {
        "name": "King In Check",
        "category": "defense",
        "test": "check_evasion",
        "fen": "K3R3/8/8/8/8/8/8/4k3 b - - 0 1",
    },
    {
        "name": "King And Pawn Endgame",
        "category": "endgame",
        "test": "legal",
        "fen": "8/8/3k4/8/4K3/4P3/8/8 w - - 0 1",
    },
]
