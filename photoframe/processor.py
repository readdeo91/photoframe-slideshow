"""Draws the slideshow with the processor, through GTK. Works on any desktop."""
import random
import time

import cairo
import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gtk

from .common import TRANSITION, Show

EFFECTS = ["wipe", "blinds", "tiles"]       # these repaint only what changes


def rectangles(region):
    return [region.get_rectangle(i) for i in range(region.num_rectangles())]


class Reveal:
    """Uncovers the new photo part by part.

    Small changes reach the screen several times faster than full pictures. Keep the
    parts few and large: with more than about 20 separate changes at once the desktop
    repaints everything between them too. No step opens more than STEP of the photo:
    otherwise one late picture makes the next change larger and so even later. On a slow
    moment the effect takes a little longer instead. Strips move up or down only: on the
    tablet's turned screen that is faster than sideways.
    """
    STEP = 1 / 12

    def __init__(self, effect, width, height):
        self.open = cairo.Region()      # where the new photo is visible
        self.done = 0
        if effect == "tiles":
            columns, rows = max(1, round(width / 128)), max(1, round(height / 128))
            xs = [round(width * i / columns) for i in range(columns + 1)]
            ys = [round(height * i / rows) for i in range(rows + 1)]
            self.tiles = [cairo.RectangleInt(x, y, x2 - x, y2 - y)
                          for x, x2 in zip(xs, xs[1:]) for y, y2 in zip(ys, ys[1:])]
            random.shuffle(self.tiles)
        else:
            self.tiles = None
            self.width, self.upwards = width, random.random() < 0.5
            count = 1 if effect == "wipe" else max(2, round(height / 100))
            self.edges = [round(height * i / count) for i in range(count + 1)]

    def advance(self, done):
        """Opens the photo towards this point and returns the part that changed."""
        done = self.done = min(1, done, self.done + self.STEP)
        if self.tiles:
            parts = self.tiles[:round(len(self.tiles) * done)]
        else:
            parts = []
            for top, bottom in zip(self.edges, self.edges[1:]):
                high = round((bottom - top) * done)
                parts.append(cairo.RectangleInt(0, bottom - high if self.upwards else top,
                                                self.width, high))
        now_open = cairo.Region(parts)
        changed = now_open.copy()
        changed.subtract(self.open)
        self.open = now_open
        return rectangles(changed)


class ProcessorShow(Show):
    def __init__(self, display, effects):
        self.window = self.reveal = None
        super().__init__(display, effects)

    def from_image(self, image):
        return cairo.ImageSurface.create_for_data(bytearray(image.tobytes("raw", "BGRA")), cairo.FORMAT_ARGB32,
                                                  *image.size)

    def from_surface(self, surface):
        return surface

    def measure(self, picture):
        return picture.get_width(), picture.get_height()

    def open(self):
        Gtk.init([])
        self.window = window = Gtk.Window(title="Photo slideshow")
        window.set_app_paintable(True)
        window.set_default_size(*self.size)
        window.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        window.connect("draw", self.on_draw)
        for signal in ("key-press-event", "button-press-event", "delete-event"):
            window.connect(signal, lambda _, event: self.on_event(event))
        window.connect("realize", lambda *_: window.get_window().set_cursor(
            Gdk.Cursor.new_for_display(self.display, Gdk.CursorType.BLANK_CURSOR)))
        window.show_all()
        window.fullscreen()

    def redraw(self):
        if self.window:
            self.window.queue_draw()

    def widget_changed(self, name, before, after):
        if name in ("clock", "forecast"):
            self.redraw()       # others move out of their way
            return
        for picture in (before, after):
            if picture and self.window:     # only this part, a full picture takes much longer
                self.window.queue_draw_area(*self.place(name, picture), *self.measure(picture))

    def begin(self):
        self.reveal = Reveal(self.coming.effect, *self.size)
        self.window.add_tick_callback(self.tick)

    def clean(self, old):
        self.reveal = None

    def tick(self, *_):
        if not self.reveal:
            return False
        if self.reveal.done >= 1:
            self.finish()
            return False
        for part in self.reveal.advance((time.monotonic() - self.started) / TRANSITION):
            self.window.queue_draw_area(part.x, part.y, part.width, part.height)
        return True

    def on_draw(self, _, cr):
        """The old photo with its date, and the new one with its date where it is open."""
        for photo in (self.photo, self.coming) if self.reveal else (self.photo,):
            cr.save()
            if photo is self.coming:
                self.frames.append(time.monotonic())
                for part in rectangles(self.reveal.open):
                    cr.rectangle(part.x, part.y, part.width, part.height)
                cr.clip()
            cr.set_operator(cairo.OPERATOR_SOURCE)
            cr.set_source_surface(photo.picture, 0, 0)
            cr.paint()
            cr.set_operator(cairo.OPERATOR_OVER)
            self.paint(cr, "date", photo.label)
            cr.restore()
        for name, picture in self.widgets.items():
            self.paint(cr, name, picture)
        return True

    def paint(self, cr, name, picture):
        if picture:
            cr.set_source_surface(picture, *self.place(name, picture))
            cr.paint()
