"""
Does one model take the whole request? Pure arithmetic shared by the prompt check, the planner preview and
the backend start path, so the screen and the engine never disagree.

The request is the rendered prompt plus the room kept for the answer. The answer's room is `max_tokens` if the
run sets it, else the model's own maximum output, else a default; a reasoning model's thinking is paid out of that
same room. A model whose window is unknown is neither fitting nor failing (`fits` is None). Anything above the
abuse ceiling fails whatever the window says.
"""

from app.modules.registry.schemas import ModelProfileOut


def reserved_output(profile: ModelProfileOut, max_tokens: int | None, default: int) -> int:
    return max_tokens or profile.max_output_tokens or default


def fits_window(needed: int, window: int | None, ceiling: int) -> bool | None:
    if needed > ceiling:
        return False
    return None if window is None else needed <= window


def over_by(needed: int, window: int | None, ceiling: int) -> int | None:
    over = needed - min(limit for limit in (window, ceiling) if limit is not None)
    return over if over > 0 else None
