from .opponent_model import (
    OpponentModelStore,
    OpponentProfile,
)

__all__ = [
    "OpponentModelStore",
    "OpponentProfile",
    "OpponentGameRecorder",
]


def __getattr__(name):
    """
    Lazy import prevents circular dependencies between
    the learning recorder and the prediction engine.
    """
    if name == "OpponentGameRecorder":
        from .game_recorder import OpponentGameRecorder
        return OpponentGameRecorder

    raise AttributeError(
        f"module {__name__!r} has no attribute {name!r}"
    )
