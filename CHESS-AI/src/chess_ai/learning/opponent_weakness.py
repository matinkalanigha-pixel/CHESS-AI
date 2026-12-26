"""In-game tracking of the opponent's mistakes.

After each opponent move, the position before and after the move are scored
with a shallow search. The drop in the opponent's evaluation is their loss.
Checks on the clock keep this cheap: analysis is skipped when the bot is short
on time, so it never costs the bot its game.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import chess

from ..engine.search import SearchEngine

MATE_CLAMP = 1500
# Shallow evals are noisy, so thresholds are set high enough to ignore small
# positional swings and flag only clear material or tactical losses.
BLUNDER_CP = 300
MISTAKE_CP = 150


def game_phase(board: chess.Board) -> str:
    pieces = len(board.piece_map())
    if pieces <= 12:
        return "endgame"
    if board.fullmove_number <= 12:
        return "opening"
    return "middlegame"


def _clamp(score: int) -> int:
    return max(-MATE_CLAMP, min(MATE_CLAMP, score))


@dataclass
class MoveVerdict:
    move: chess.Move
    phase: str
    loss: int
    category: str  # "blunder", "mistake" or "ok"


@dataclass
class OpponentWeaknessTracker:
    """Collects one opponent's errors across a single game."""

    depth: int = 3
    time_per_search: float = 0.05
    min_clock_seconds: float = 20.0
    verdicts: list[MoveVerdict] = field(default_factory=list)

    def __post_init__(self) -> None:
        self._engine = SearchEngine(time_limit=self.time_per_search)

    def clock_allows(self, bot_remaining_seconds: float | None) -> bool:
        return bot_remaining_seconds is None or bot_remaining_seconds >= self.min_clock_seconds

    def analyse(self, before: chess.Board, move: chess.Move) -> MoveVerdict | None:
        """Score the opponent's ``move`` played from position ``before``."""
        if move not in before.legal_moves:
            return None
        phase = game_phase(before)

        self._engine.time_limit = self.time_per_search
        best = _clamp(self._engine.search(before, max_depth=self.depth).score)

        after = before.copy(stack=False)
        after.push(move)
        # The score after the move is from the bot's perspective (side to move),
        # so the opponent's score is its negation.
        bot_view = _clamp(self._engine.search(after, max_depth=self.depth).score)
        loss = max(0, best + bot_view)

        if loss >= BLUNDER_CP:
            category = "blunder"
        elif loss >= MISTAKE_CP:
            category = "mistake"
        else:
            category = "ok"
        verdict = MoveVerdict(move=move, phase=phase, loss=loss, category=category)
        self.verdicts.append(verdict)
        return verdict

    def summary(self) -> dict[str, dict[str, int]]:
        table: dict[str, dict[str, int]] = {}
        for verdict in self.verdicts:
            row = table.setdefault(verdict.phase, {"blunder": 0, "mistake": 0, "ok": 0})
            row[verdict.category] += 1
        return table

    def weakest_phase(self) -> str | None:
        """Phase where the opponent made the most blunders or mistakes."""
        table = self.summary()
        scored = {p: r["blunder"] * 2 + r["mistake"] for p, r in table.items()}
        if not scored or max(scored.values()) == 0:
            return None
        return max(scored, key=scored.get)
