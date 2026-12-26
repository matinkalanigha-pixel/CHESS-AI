# CHESS-AI: automatic Lichess board opening

Extract this ZIP into the CHESS-AI project root. The updated challenger opens the pending challenge page after sending it, then opens the live game page after Lichess emits `gameStart`.

Run as usual from the project root:

```bash
source .venv/bin/activate
PYTHONPATH=src python scripts/challenge_online_bot.py
```

The browser will not show a live game until the opponent accepts the challenge and the game starts.
