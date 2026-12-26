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


def defer_exit(app):
    """Hold a title-bar close for the owner of the current operation."""
    for name in ("shell_page", "print_page", "service_page", "layout_page",
                 "curve_page", "joint_window"):
        page = getattr(app, name, None)
        if page is not None and page.busy:
            page._exit_after_job = True
            text = "正在收尾，完成后关闭。若处理失败，窗口将保留。"
            if name == "shell_page":
                page.message(text)
            else:
                page.status.set(text)
            return True
    if app.busy:
        app._exit_after_job = True
        app.status_var.set("正在等待读取会话结束，完成后关闭。")
        return True
    return False


def finish_exit(owner, success):
    """Consume the request once. Never let a failed task close the next one."""
    if not getattr(owner, "_exit_after_job", False):
        return False
    owner._exit_after_job = False
    if not success:
        return False
    # Normal close still checks the underlying pages for unsaved edits.
    getattr(owner, "app", owner).close()
    return True
