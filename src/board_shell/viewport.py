"""Screen-only millimetre viewport; never modifies assembly coordinates."""
from dataclasses import dataclass
import math


@dataclass
class Viewport:
    center_x: float = 0.0
    center_y: float = 0.0
    scale: float = 1.0
    auto_fit: bool = True

    def fit(self, bounds, width, height, padding=48):
        x0, y0, x1, y1 = bounds
        self.center_x, self.center_y = (x0+x1)/2, (y0+y1)/2
        self.scale = max(.0001, min(max(1, width-2*padding)/max(x1-x0, 1),
                                   max(1, height-2*padding)/max(y1-y0, 1)))

    def screen(self, x, y, width, height):
        return width/2+(x-self.center_x)*self.scale, height/2-(y-self.center_y)*self.scale

    def world(self, x, y, width, height):
        return self.center_x+(x-width/2)/self.scale, self.center_y-(y-height/2)/self.scale

    def zoom_at(self, factor, x, y, width, height):
        if not math.isfinite(factor) or factor <= 0:
            return
        wx, wy = self.world(x, y, width, height)
        self.scale = min(10000, max(.0001, self.scale*factor))
        self.center_x = wx-(x-width/2)/self.scale
        self.center_y = wy+(y-height/2)/self.scale
        self.auto_fit = False

    def pan(self, dx, dy):
        self.center_x -= dx/self.scale
        self.center_y += dy/self.scale
        self.auto_fit = False
