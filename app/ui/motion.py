# ui/motion.py
"""Small motion cues. Pulse: a brief colored outline that confirms something just changed."""
PULSE_MS = 700


def pulse(widget, color, ms: int = PULSE_MS) -> None:
    """Outline `widget` (a CTkFrame) in `color` for `ms`, then settle. A newer pulse wins."""
    token = object()
    try:
        widget.configure(border_width=2, border_color=color)
        widget._pulse_token = token
        widget.after(ms, lambda: _settle(widget, token))
    except Exception:
        pass  # window closing; a missing cue is harmless


def _settle(widget, token) -> None:
    if getattr(widget, "_pulse_token", None) is token:
        try:
            widget.configure(border_width=0)
        except Exception:
            pass
