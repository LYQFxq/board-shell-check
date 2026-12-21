"""Keep Tk callbacks alive only as long as the controls that own them."""
from __future__ import annotations


def watch(owner, variable, callback):
    """Remove this trace even when its Python callback holds the page alive."""
    if not hasattr(owner, "_write_traces"):
        owner._write_traces = []

        def detach(event):
            if event.widget is owner:
                for var, token in owner._write_traces:
                    var.trace_remove("write", token)
                owner._write_traces.clear()

        owner.bind("<Destroy>", detach, add="+")
    owner._write_traces.append((variable, variable.trace_add("write", callback)))


def bind_marker(canvas, tag, select):
    """Tk keeps tag bindings when items are deleted. Register each slot once.

    Redraws and replacement parts can give this slot a new target. Only the
    current selector is retained, never a callback per rendered frame.
    """
    if not hasattr(canvas, "_marker_actions"):
        canvas._marker_actions = {}
    actions = canvas._marker_actions
    if tag not in actions:
        canvas.tag_bind(tag, "<Button-1>", lambda _: actions[tag]())
        canvas.tag_bind(tag, "<Enter>", lambda _: canvas.configure(cursor="hand2"))
        canvas.tag_bind(tag, "<Leave>", lambda _: canvas.configure(cursor=""))
    actions[tag] = select
