# CHESS-AI

**A local-first Python chess engine and Lichess BOT project.**

CHESS-AI combines a built-in chess search engine with position evaluation, opponent-behavior tracking, game analysis, optional UCI-engine support, a desktop interface, and an integration with the official Lichess Bot API.

> **Project status:** Experimental. The built-in engine is a research project, not a Stockfish-strength replacement. Strength claims should be based on repeatable match testing, not isolated wins or feature lists.

## Features

- **Built-in engine:** iterative deepening, Negamax, Alpha-Beta, PVS, quiescence search, transposition table, move ordering, killer/history heuristics, LMR, guarded Null Move Pruning, aspiration windows, and Static Exchange Evaluation (SEE).
- **Hand-written evaluation:** material, piece-square terms, mobility, bishop pair, pawn structure, passed pawns, rook-file activity, king safety, and endgame king activity.
- **Opponent model:** records opponent moves and uses available history to influence move ordering.
- **Game analysis:** records games and performs post-game self-analysis.
- **Optional external UCI engine:** can launch a separately installed engine such as Stockfish. When selected, the external engine supplies the move; otherwise the built-in CHESS-AI search is used. Stockfish is **not bundled** with this repository.
- **Lichess BOT integration:** accepts permitted challenges and can challenge online BOT accounts through the Lichess BOT API.
- **Desktop GUI:** local chessboard, engine play, and Lichess BOT connection.
- **Vision utilities:** template-based piece classification and FEN construction from a supplied board grid.
- **PGN dataset export:** exports positions labeled by final game outcome. This is not a ready-made NNUE training dataset.

## Requirements

- Python 3.10 or newer.
- Linux is the primary target for the included `start_bot.sh` launcher.
- Python dependencies from `requirements.txt`.
- Tkinter for the desktop GUI (often provided by a system package such as `python3-tk`).
- Internet access only for Lichess API features.
- Stockfish is optional. Install it separately if you want to use the external UCI engine option.

## Install on Windows

### 1. Requirements

- Windows 10 or newer.
- Python 3.10 or newer.
- Git (optional, for cloning the repository).
- Tkinter (included with the standard Python installer).
- Stockfish (optional).

### 2. Clone the repository

Open PowerShell:

```powershell
git clone https://github.com/matinkalanigha-pixel/CHESS-AI.git
cd CHESS-AI
```

### 3. Create a virtual environment

```powershell
py -3 -m venv .venv
.venv\Scripts\Activate.ps1
```

### 4. Install dependencies

```powershell
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

### 5. Run the desktop GUI

```powershell
$env:PYTHONPATH = "src"
python src/chess_ai/gui/desktop.py
```

If PowerShell blocks virtual environment activation, you can run the environment's Python directly:

```powershell
.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:PYTHONPATH = "src"
.venv\Scripts\python.exe src/chess_ai/gui/desktop.py
```

## Install on macOS

### 1. Requirements

- macOS.
- Python 3.10 or newer.
- Git (optional, for cloning the repository).
- Tkinter.
- Stockfish (optional).

### 2. Clone the repository

Open Terminal:

```bash
git clone https://github.com/matinkalanigha-pixel/CHESS-AI.git
cd CHESS-AI
```

### 3. Create a virtual environment

```bash
python3 -m venv .venv
source .venv/bin/activate
```

### 4. Install dependencies

```bash
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

### 5. Run the desktop GUI

```bash
PYTHONPATH=src python src/chess_ai/gui/desktop.py
```

If Tkinter is unavailable, install a Python distribution that includes Tcl/Tk support and verify it with:

```bash
python3 -m tkinter
```

## Optional Stockfish Installation

Stockfish is not included with CHESS-AI. Install it separately if you want to use the external UCI engine.

- Windows: Download a compatible Stockfish build from the official website.
- macOS: If Homebrew is installed, run:

```bash
brew install stockfish
```

If CHESS-AI cannot automatically find the executable, specify its path.

Windows PowerShell:

```powershell
$env:STOCKFISH_PATH = "C:\path\to\stockfish.exe"
```

macOS:

```bash
export STOCKFISH_PATH="/path/to/stockfish"
```

Then start the desktop GUI using the commands above.

## Platform Notes

- The `start_bot.sh` launcher is intended for Linux.
- Windows and macOS users can launch the desktop GUI directly through Python.
- Stockfish is optional; the built-in CHESS-AI engine can run without it.
- Lichess BOT functionality requires an internet connection and a properly configured BOT account.

  
## Install on Ubuntu / Debian

```bash
sudo apt update
sudo apt install -y python3 python3-venv python3-tk git

git clone https://github.com/matinkalanigha-pixel/CHESS-AI.git
cd CHESS-AI

python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

Start the menu:

```bash
./start_bot.sh
```

Menu options:

1. Start the Lichess BOT service.
2. Challenge online BOT accounts selected by Blitz rating.
3. Open the desktop GUI.
4. Run syntax checks and the unit-test suite.
5. Exit.

To open the GUI directly:

```bash
source .venv/bin/activate
PYTHONPATH=src python src/chess_ai/gui/desktop.py
```

## Optional Stockfish setup

CHESS-AI communicates with an external engine through the UCI protocol. On Ubuntu/Debian, Stockfish may be installed separately:

```bash
sudo apt install stockfish
```

If the executable is not on `PATH`, set its path before starting CHESS-AI:

```bash
export STOCKFISH_PATH="/path/to/stockfish"
./start_bot.sh
```

Stockfish is a separate GPL-3.0 program and is not included in this repository. See [Third-party notices](THIRD_PARTY_NOTICES.md).

## Lichess BOT setup

1. Use a dedicated Lichess account that has the **BOT** title. Do not use a normal personal account as an engine-controlled account.
2. Create an API token for that BOT account with the `bot:play` scope.
3. Start CHESS-AI and enter the token only in the hidden local prompt or the masked GUI field.
4. Restrict incoming challenges with the username allowlist when using the BOT service.
5. Use casual Standard games for testing. Do not use engine assistance on a normal personal Lichess account; follow the [Lichess Fair Play rules](https://lichess.org/page/fair-play).

The token is held in memory by the running process and is not intentionally written to the project files. **Never commit API tokens, `.env` files, logs containing credentials, or personal game databases.** If a token is exposed, revoke it in your Lichess account settings.

Official references:

- [Lichess Bot API](https://lichess.org/api#tag/Bot)
- [Lichess API token management](https://lichess.org/account/oauth/token)

## Tests

Run from the repository root with the virtual environment active:

```bash
python -m compileall -q src scripts tests
PYTHONPATH=src python -m unittest discover -s tests -p 'test_*.py' -v
```

A small benchmark runner is also available:

```bash
PYTHONPATH=src python -m tests.benchmark.runner --depth 5 --time 2
```

Benchmark results vary with CPU, Python version, time limit, and engine configuration. Do not interpret a small fixed-position benchmark as an Elo rating.

## Data and privacy

Game records, PGN files, SQLite learning databases, exported JSONL datasets, and benchmark logs are generated locally and are excluded by `.gitignore`. Back them up separately if you need to preserve them. Do not upload personal games or learned opponent profiles without checking their contents first.

## Current limitations

- The built-in engine uses a hand-written evaluation function; it does not include a trained NNUE network.
- The main search engine is Python, not a standalone C++ UCI engine.
- The vision code uses templates and supplied board crops/grids; it is not a general-purpose automatic board detector for arbitrary screenshots.
- The optional Stockfish integration launches a separate UCI process. When Stockfish is selected, it supplies the move rather than being combined with the built-in search in a hybrid evaluation.
- Engine strength has not been established by a statistically meaningful match test or an independently measured Elo rating.

See `docs/ENGINE_UPGRADE.md` for implementation details and known limitations.

## License

CHESS-AI is licensed under **GNU GPL v3.0 or any later version**. Third-party components retain their own licenses; see `THIRD_PARTY_NOTICES.md`.
