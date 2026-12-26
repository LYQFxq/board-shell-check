"""Responsive display of a trial mesh. No pixels are used for verification."""
from __future__ import annotations

from math import ceil, sqrt
import tkinter as tk

from .trial_render import raster
from .motion_mesh import MotionMesh
from .ui_async_preview import LatestPreviewRenderer
from .ui_theme import RED, FACE


def _render(payload, cancelled):
    triangles, view, step = payload
    width, height, padding, yaw, pitch, zoom, dx, dy = view
    offset = (dx/step, dy/step)
    w, h = ceil(width / step), ceil(height / step)
    rgb = None
    if isinstance(triangles, MotionMesh):
        if step > 1:
            rgb = triangles.fast(w, h, padding/step, yaw, pitch, zoom, cancelled, offset)
        if rgb is None:
            triangles = triangles.full()
    if rgb is None:
        rgb = raster(triangles, w, h, yaw, pitch, padding=padding / step,
                     orbit_zoom=zoom, cancelled=cancelled, offset=offset)
    return f"P6\n{w} {h}\n255\n".encode() + rgb


class TrialPreview:
    """Allow one moving frame to finish and keep one unsent camera position.

    Never transfer an image between parts or sizes. Quick frames use all
    triangles at reduced pixel density. A settled view always uses the
    original display resolution, with Tk image creation on the owner thread.
    """
    def __init__(self, canvas):
        self.canvas = canvas
        self.worker = None
        self.triangles = self.source = self.view = self.photo = None
        self.poll_id = self.settle_id = self.running = self.pending = None
        canvas.bind("<Destroy>", self.close, add="+")

    def clear(self):
        cv = self.canvas
        for timer in (self.poll_id, self.settle_id):
            if timer is not None:
                cv.after_cancel(timer)
        if self.worker is not None:
            self.worker.invalidate()
        self.poll_id = self.settle_id = self.running = self.pending = None
        self.triangles = self.source = self.view = self.photo = None
        cv.delete("trial-frame")

    def close(self, event):
        if self.worker is not None:
            self.worker.close()
        for timer in (self.poll_id, self.settle_id):
            if timer is not None:
                self.canvas.after_cancel(timer)
        self.worker = self.photo = self.triangles = self.source = None

    def show(self, triangles, size, center, padding, yaw, pitch, zoom, offset=(0.,0.)):
        view = (*size, padding, yaw, pitch, zoom, *offset)
        if self.triangles is not triangles or (self.view and self.view[:3] != view[:3]):
            self.clear()
        self.center = center
        if self.view == view:
            if self.photo:
                self.canvas.coords("trial-frame", *center)
            return
        if self.triangles is not triangles:
            self.source = MotionMesh(triangles) if isinstance(triangles,bytes) else triangles
        self.triangles, self.view = triangles, view
        if self.settle_id is not None:
            self.canvas.after_cancel(self.settle_id)
            self.settle_id = None
        # Coalesce motion without continually cancelling unfinished quick
        # frames. Detailed work may be preempted as soon as input resumes.
        step = max(1, ceil(sqrt(size[0] * size[1] / 110_000)))
        if self.running and self.running[1] == 1 and step > 1:
            self.worker.invalidate()
            self.running = None
        self.pending = (view, step)
        self.dispatch()
        if step > 1:
            self.settle_id = self.canvas.after(140, self.settle)

    def settle(self):
        self.settle_id = None
        self.pending = (self.view, 1)
        self.dispatch()

    def dispatch(self):
        if self.running or not self.pending:
            return
        if self.worker is None:
            self.worker = LatestPreviewRenderer(_render)
        self.running, self.pending = self.pending, None
        self.worker.submit(self.running, (self.source, *self.running))
        if self.poll_id is None:
            self.poll_id = self.canvas.after(6, self.poll)

    def poll(self):
        self.poll_id = None
        cv = self.canvas
        result = self.worker.poll()
        if result is None:
            self.poll_id = cv.after(6, self.poll)
            return
        view, step = result.key
        self.running = None
        self.dispatch()
        if view != self.view and ((step > 1 and self.settle_id is None) or result.error):
            return
        try:
            if result.error:
                raise result.error
            photo = tk.PhotoImage(master=cv, data=result.value, format="PPM")
            if step > 1:
                photo = photo.zoom(step)
        except Exception as exc:
            cv.delete("trial-frame")
            self.photo = None
            if not self.settle_id and not self.running:
                self.view = None
            cv.create_text(*self.center, text=f"试件预览未完成。{exc}", width=max(80,view[0]-20),
                           fill=RED, font=(FACE, 10), tags="trial-frame")
            return
        cv.delete("trial-frame")
        self.photo = photo
        item = cv.create_image(*self.center, image=photo, tags="trial-frame")
        cv.tag_lower(item)
