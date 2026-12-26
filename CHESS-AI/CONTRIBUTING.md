# Contributing to CHESS-AI

Thanks for considering a contribution.

## Before opening a pull request

1. Describe the behavior you want to change and the reason for the change.
2. Keep changes focused; avoid unrelated formatting or generated files.
3. Add or update tests for behavior changes.
4. Run the syntax check and full test suite:

   ```bash
   python -m compileall -q src scripts tests
   PYTHONPATH=src python -m unittest discover -s tests -p 'test_*.py' -v
   ```

5. Do not commit `.venv`, API tokens, `.env` files, SQLite databases, PGN game collections, exported datasets, or local benchmark logs.

## Engine changes

For search or evaluation changes, include reproducible positions or tests where possible. Report the Python version, time/depth limit, and benchmark command. Avoid claiming an Elo improvement from a small set of positions; use controlled match testing for playing-strength claims.

## Licensing

By submitting a contribution, you agree that it is distributed under the project's GPL-3.0-or-later license, unless the maintainers agree otherwise in writing.
