"""Full-screen photo slideshow with transitions, a clock and the date taken.

Everything is drawn by the processor, so pictures are scaled once when loaded and
then only copied or blended. Exit codes: 10 closed by hand, 11 planned restart,
12 no photo to show.
"""
import os
import random
import sys
import threading
import time

import cairo
import gi
from PIL import Image, ImageOps

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Gdk, GLib, Gtk, Pango, PangoCairo

from . import clock
from .config import effects, settings
from .departures import Departures
from .weather import Weather

KINDS = (".jpg", ".jpeg", ".png", ".webp")
REVEALS = ("wipe", "blinds", "tiles")       # these repaint only what changes
KNOWN = ("fade", "crossfade", "slide", "zoom") + REVEALS
RESCAN = 30     # seconds between looks for new and deleted photos
ZOOM = 1.12     # how far the slow zoom goes
MARGIN = 28     # distance of the texts from the screen edge


WIDGETS = settings["widgets"]
PHOTO_DIR = os.path.expanduser(settings["photos"]["folder"])
INTERVAL = settings["photos"]["minutes"] * 60
TRANSITION = min(settings["transitions"]["seconds"], INTERVAL / 2)
REOPEN = settings["slideshow"]["reopen_hours"] * 3600
EFFECTS = effects()
STATS = "PHOTO_STATS" in os.environ     # print how smooth each effect was


class Deck:
    """All photos in random order, kept in step with the folder."""

    def __init__(self):
        self.known, self.queue, self.last, self.scanned = set(), [], None, None

    def rescan(self):
        if self.scanned and time.monotonic() - self.scanned < RESCAN:
            return
        self.scanned = time.monotonic()
        found = {os.path.join(folder, name) for folder, _, names in os.walk(PHOTO_DIR)
                 for name in names if name.lower().endswith(KINDS) and name[0] != "."}
        self.queue = [p for p in self.queue if p in found]
        if self.known:
            for path in found - self.known:
                self.queue.insert(random.randint(0, len(self.queue)), path)
        self.known = found

    def next(self):
        self.rescan()
        if not self.queue:
            self.queue = random.sample(sorted(self.known), len(self.known))
            if len(self.queue) > 1 and self.queue[0] == self.last:
                self.queue.append(self.queue.pop(0))
        self.last = self.queue.pop(0) if self.queue else None
        return self.last


class Photo:
    """One photo, already scaled to the screen."""

    def __init__(self, path, effect, width, height):
        self.path, self.effect, self.shown = path, effect, None
        self.zoom = effect == "zoom"
        self.inward = random.random() < 0.5
        self.focus = random.uniform(0.2, 0.8), random.uniform(0.2, 0.8)
        if self.zoom:
            width, height = round(width * ZOOM), round(height * ZOOM)
        with Image.open(path) as image:
            exif = image.getexif()
            self.taken = date_taken(exif)
            box = (height, width) if exif.get(0x0112, 1) >= 5 else (width, height)
            image.draft("RGB", box)     # JPG: decode only as large as needed
            ratio = min(box[0] / image.width, box[1] / image.height)
            size = [max(1, round(side * ratio)) for side in image.size]
            image = image.convert("RGBA" if image.has_transparency_data else "RGB")
            image = image.resize(size, Image.Resampling.BICUBIC, reducing_gap=2)
            image.getexif()[0x0112] = exif.get(0x0112, 1)
            image = ImageOps.exif_transpose(image).convert("RGBA")
        canvas = Image.new("RGBA", (width, height), "black")
        canvas.alpha_composite(image, ((width - image.width) // 2, (height - image.height) // 2))
        self.surface = cairo.ImageSurface.create_for_data(
            bytearray(canvas.tobytes("raw", "BGRA")), cairo.FORMAT_ARGB32, width, height)
        self.label = text([(f"Taken {self.taken}", 20)]) if self.taken else None

    def paint(self, cr, now, alpha=1, x=0):
        cr.save()
        if self.zoom:
            done = min(1, (now - (self.shown or now)) / (INTERVAL + TRANSITION))
            scale = 1 + (ZOOM - 1) * (done if self.inward else 1 - done)
            width, height = (side / ZOOM for side in
                             (self.surface.get_width(), self.surface.get_height()))
            cr.translate(x - width * (scale - 1) * self.focus[0],
                         -height * (scale - 1) * self.focus[1])
            cr.scale(scale / ZOOM, scale / ZOOM)
            cr.set_source_surface(self.surface)
            cr.get_source().set_filter(cairo.FILTER_BILINEAR)
            cr.get_source().set_extend(cairo.EXTEND_PAD)
        else:
            cr.set_source_surface(self.surface, x, 0)
        if alpha >= 1:
            cr.set_operator(cairo.OPERATOR_SOURCE if not x else cairo.OPERATOR_OVER)
            cr.paint()
        else:
            cr.paint_with_alpha(alpha)
        cr.restore()


def date_taken(exif):
    details = exif.get_ifd(0x8769)
    for tag in (0x9003, 0x9004):        # taken, digitised
        try:
            day = time.strptime(str(details.get(tag, ""))[:10], "%Y:%m:%d")
            return f"{day.tm_mday} {time.strftime('%B %Y', day)}"
        except ValueError:
            pass
    return None


def text(lines, right=False):
    """White text with a dark outline, readable on any photo."""
    scratch = cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1))

    def layout_on(cr):
        layout = PangoCairo.create_layout(cr)
        layout.set_markup("\n".join(f'<span font="Sans Bold {size}">{GLib.markup_escape_text(line)}</span>'
                                    for line, size in lines))
        layout.set_alignment(Pango.Alignment.RIGHT if right else Pango.Alignment.LEFT)
        return layout

    width, height = layout_on(scratch).get_pixel_size()
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, width + 8, height + 8)
    cr = cairo.Context(surface)
    cr.move_to(4, 4)
    PangoCairo.layout_path(cr, layout_on(cr))
    cr.set_source_rgba(0, 0, 0, 0.6)
    cr.set_line_width(5)
    cr.set_line_join(cairo.LINE_JOIN_ROUND)
    cr.stroke_preserve()
    cr.set_source_rgb(1, 1, 1)
    cr.fill()
    return surface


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


class Slideshow(Gtk.Window):
    def __init__(self):
        super().__init__(title="Photo slideshow")
        display = Gdk.Display.get_default()
        area = (display.get_primary_monitor() or display.get_monitor(0)).get_geometry()
        self.size = area.width, area.height
        self.deck, self.turn, self.code, self.skipped = Deck(), 0, 0, set()
        self.photo = self.coming = self.started = self.name = self.reveal = None
        self.due, self.ticking, self.frames = 0, 0, []
        self.clock, self.large, self.clock_text = None, None, ""
        self.set_app_paintable(True)
        self.set_default_size(*self.size)
        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        self.connect("draw", self.on_draw)
        self.connect("key-press-event", self.on_key)
        self.connect("button-press-event", self.on_button)
        self.connect("delete-event", lambda *_: self.leave(10))
        self.connect("realize", lambda *_: self.get_window().set_cursor(
            Gdk.Cursor.new_for_display(display, Gdk.CursorType.BLANK_CURSOR)))
        GLib.timeout_add_seconds(max(1, round(REOPEN)), self.leave, 11)
        if WIDGETS["clock"] or WIDGETS["weekdays"]:
            self.update_clock()
            GLib.timeout_add_seconds(1, self.update_clock)
        self.weather = Weather(settings["weather"]["place"] if WIDGETS["weather"] else "")
        GLib.timeout_add_seconds(2, self.update_weather)
        self.departures = Departures(WIDGETS["departures"])
        if self.departures.on:
            GLib.timeout_add_seconds(2, self.update_departures)
        self.load()

    def leave(self, code):
        self.code = code
        Gtk.main_quit()
        return True

    def on_key(self, _, event):
        if event.keyval in (Gdk.KEY_Escape, Gdk.KEY_q, Gdk.KEY_Q):
            self.leave(10)

    def on_button(self, _, event):
        if event.type == Gdk.EventType.DOUBLE_BUTTON_PRESS and event.button == 1:
            self.leave(10)

    # Loading, in the background so that nothing on screen waits for it

    def load(self):
        threading.Thread(target=self.load_next, daemon=True).start()
        return False

    def load_next(self):
        effect = EFFECTS[self.turn % len(EFFECTS)] if EFFECTS else None
        photo, begun = None, time.monotonic()
        try:
            self.deck.rescan()
            for _ in range(len(self.deck.known)):
                path = self.deck.next()
                if not path:
                    break
                try:
                    photo = Photo(path, effect, *self.size)
                    break
                except Exception as problem:
                    if path in self.skipped:
                        continue        # mentioned before
                    self.skipped.add(path)
                    print(f"photoframe: skipped {path}: {problem}", file=sys.stderr)
        finally:
            if STATS and photo:
                print(f"load {time.monotonic() - begun:.2f}s {os.path.basename(photo.path)}", flush=True)
            GLib.idle_add(self.loaded, photo)

    def loaded(self, photo):
        if photo and not self.photo:
            self.photo, photo.shown = photo, time.monotonic()
            self.due = photo.shown + INTERVAL
            self.show_all()
            self.fullscreen()
            self.animate()
            self.load()
        elif photo:
            self.coming = photo
            wait = max(0, self.due - time.monotonic())
            GLib.timeout_add(round(wait * 1000), self.switch)
        elif not self.photo:
            self.leave(12)
        else:
            GLib.timeout_add_seconds(5, self.load)
        return False

    # Showing

    def switch(self):
        now = time.monotonic()
        self.due = now + INTERVAL
        if self.coming.path == self.photo.path or not os.path.exists(self.coming.path):
            self.coming = None      # the only photo, or deleted in the meantime
            GLib.timeout_add(1000, self.load)
            return False
        self.turn += 1
        self.coming.shown = now
        if self.coming.effect:
            self.started, self.frames = now, []
            if WIDGETS["effect_name"]:
                self.name = text([(self.coming.effect, 20)])
            if self.coming.effect in REVEALS:
                self.reveal = Reveal(self.coming.effect, *self.size)
                if self.photo.zoom or self.name:
                    self.queue_draw()
            self.animate()
        else:
            self.finish()
        return False

    def finish(self):
        if STATS and len(self.frames) > 1:
            gaps = [b - a for a, b in zip(self.frames, self.frames[1:])]
            print(f"{self.coming.effect}: {len(gaps) / sum(gaps):.1f} pictures/s, "
                  f"longest gap {max(gaps) * 1000:.0f} ms", flush=True)
        if not self.reveal:     # which has already put all of it on the screen
            self.queue_draw()
        self.photo, self.coming, self.started, self.frames = self.coming, None, None, []
        self.reveal = None
        self.load()

    def animate(self):
        if not self.ticking:
            self.ticking = self.add_tick_callback(self.tick)

    def tick(self, *_):
        if self.started and (self.reveal.done >= 1 if self.reveal else
                             time.monotonic() - self.started >= TRANSITION):
            self.finish()
        if not self.started and not self.photo.zoom:
            self.ticking = 0
            return False
        if self.reveal:
            for part in self.reveal.advance((time.monotonic() - self.started) / TRANSITION):
                self.queue_draw_area(part.x, part.y, part.width, part.height)
        else:
            self.queue_draw()
        return True

    def update_clock(self):
        now = time.localtime()
        # Until the computer has fetched the time from the network it is wrong
        shown = time.strftime("%H:%M", now) if now.tm_year >= 2026 else ""
        if shown != self.clock_text:
            self.clock_text = shown
            day = f"{time.strftime('%A', now)} {now.tm_mday} {time.strftime('%B', now)}"
            corner = WIDGETS["clock"] and settings["clock"]["style"] == "corner"
            self.clock = text([(shown, 44), (day, 20)], right=True) if shown and corner else None
            self.large = clock.picture(now, WIDGETS["clock"] and not corner, WIDGETS["weekdays"]) if shown else None
            self.queue_draw()
        return True

    def update_weather(self):
        if self.weather.changed():
            self.queue_draw()
        return bool(self.weather.place)

    def update_departures(self):
        before = self.departures.picture
        if self.departures.changed():
            for picture in (before, self.departures.picture):
                if picture:         # only this corner, a full picture takes much longer
                    self.queue_draw_area(*self.corner(picture), picture.get_width(), picture.get_height())
        return True

    def corner(self, picture):
        """Where the departures go: bottom right, above the clock if that is there too."""
        x, y = (size - MARGIN // 2 - own for size, own in
                zip(self.size, (picture.get_width(), picture.get_height())))
        return x, y - (self.clock.get_height() + MARGIN // 2 if self.clock else 0)

    def on_draw(self, _, cr):
        now = time.monotonic()
        done = 1
        if self.reveal:
            self.frames.append(now)
            self.paint_reveal(cr)
        elif self.started:
            self.frames.append(now)
            done = min(1, (now - self.started) / TRANSITION)
            done = done * done * (3 - 2 * done)     # gentle start and end
            self.paint_effect(cr, now, done)
        else:
            self.photo.paint(cr, now)
        if WIDGETS["photo_date"] and not self.reveal:
            if self.started:
                self.paint_text(cr, self.photo.label, "left", 1 - 2 * done)
                self.paint_text(cr, self.coming.label, "left", 2 * done - 1)
            else:
                self.paint_text(cr, self.photo.label, "left")
        self.paint_text(cr, self.weather.picture, "corner")
        if self.departures.picture:
            cr.set_source_surface(self.departures.picture, *self.corner(self.departures.picture))
            cr.paint()
        self.paint_text(cr, self.clock, "right")
        self.paint_text(cr, self.large, "middle")
        self.paint_text(cr, self.name, "top")
        return True

    def paint_reveal(self, cr):
        """The old photo with its date, and the new one with its date where it is open."""
        for photo in (self.photo, self.coming):
            cr.save()
            if photo is self.coming:
                for part in rectangles(self.reveal.open):
                    cr.rectangle(part.x, part.y, part.width, part.height)
                cr.clip()
            photo.paint(cr, self.started)       # a zooming photo stands still meanwhile
            if WIDGETS["photo_date"]:
                self.paint_text(cr, photo.label, "left")
            cr.restore()

    def paint_effect(self, cr, now, done):
        effect = self.coming.effect
        if effect == "fade":
            (self.photo if done < 0.5 else self.coming).paint(cr, now)
            cr.set_source_rgba(0, 0, 0, 1 - abs(1 - 2 * done))
            cr.paint()
        elif effect == "slide":
            edge = round(self.size[0] * done)
            self.photo.paint(cr, now, x=-edge)
            self.coming.paint(cr, now, x=self.size[0] - edge)
        else:       # crossfade; a zooming photo comes in the same way
            self.photo.paint(cr, now)
            self.coming.paint(cr, now, alpha=done)

    def paint_text(self, cr, surface, place, alpha=1):
        if not surface or alpha <= 0:
            return
        margin = MARGIN // 2 if place == "corner" else MARGIN
        x = self.size[0] - margin - surface.get_width() if place == "right" else margin
        if place == "middle":
            x = (self.size[0] - surface.get_width()) // 2
        y = margin if place in ("top", "middle") else self.size[1] - margin - surface.get_height()
        if place == "left" and self.weather.picture:
            y -= self.weather.picture.get_height()
        cr.set_source_surface(surface, x, y)
        cr.paint_with_alpha(alpha)


show = Slideshow()
Gtk.main()
sys.exit(show.code)
