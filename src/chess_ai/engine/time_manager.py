"""Clock-aware time allocation for one move.

Lichess sends the remaining clock and increment in milliseconds. A fixed
per-move budget either wastes time in fast games or flags in long ones, so
the budget is derived from the remaining clock instead.
"""

from __future__ import annotations

MIN_MOVE_TIME = 0.05
MAX_MOVE_TIME = 60.0
# Fraction of the remaining clock we are willing to spend on a single move.
MAX_CLOCK_FRACTION = 0.25
# Keep this much clock in reserve for network latency and GC pauses.
RESERVE_SECONDS = 0.3


def allocate_time(
    remaining: float,
    increment: float = 0.0,
    *,
    moves_to_go: int = 30,
    max_time: float = MAX_MOVE_TIME,
) -> float:
    """Return seconds to spend on the next move.

    ``remaining`` and ``increment`` are in seconds. The base budget is an even
    share of the clock over ``moves_to_go`` moves plus most of the increment.
    The result is capped so one move never takes more than a quarter of the
    remaining clock, and never overruns the clock minus a safety reserve.
    """
    if remaining <= 0:
        return MIN_MOVE_TIME
    if moves_to_go < 1:
        raise ValueError("moves_to_go must be at least 1")

    budget = remaining / moves_to_go + 0.8 * max(0.0, increment)
    budget = min(budget, MAX_CLOCK_FRACTION * remaining)
    budget = min(budget, max(0.0, remaining - RESERVE_SECONDS))
    budget = min(budget, max_time)
    return max(MIN_MOVE_TIME, budget)


def clock_seconds(state: dict, bot_color_is_white: bool) -> tuple[float, float] | None:
    """Extract (remaining, increment) in seconds from a Lichess gameState.

    Returns None when the clock fields are missing (e.g. correspondence games),
    so the caller can fall back to its fixed time limit.
    """
    key_time = "wtime" if bot_color_is_white else "btime"
    key_inc = "winc" if bot_color_is_white else "binc"
    raw_time = state.get(key_time)
    if isinstance(raw_time, dict):
        raw_time = raw_time.get("millis")
    raw_inc = state.get(key_inc, 0)
    if isinstance(raw_inc, dict):
        raw_inc = raw_inc.get("millis", 0)
    if raw_time is None:
        return None
    try:
        return float(raw_time) / 1000.0, float(raw_inc or 0) / 1000.0
    except (TypeError, ValueError):
        return None
