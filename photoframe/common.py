"""What both ways of drawing share: photos, widgets and the order of things."""
import os
import random
import threading
import time

import cairo
import gi
from PIL import Image, ImageOps

gi.require_version("Gdk", "3.0")
gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Gdk, GLib, Pango, PangoCairo

from . import clock
from .config import settings, tell
from .departures import Departures
from .places import place_taken
from .weather import Weather

CLOSED, PLANNED, NO_PHOTO, NO_CHIP = 10, 11, 12, 13     # exit codes
KINDS = (".jpg", ".jpeg", ".png", ".webp")
RESCAN = 30     # seconds between looks for new and deleted photos
MARGIN = 28     # distance of the texts from the screen edge
WIDGETS = settings["widgets"]
PHOTO_DIR = os.path.expanduser(settings["photos"]["folder"])
INTERVAL = settings["photos"]["minutes"] * 60
TRANSITION = min(settings["transitions"]["seconds"], INTERVAL / 2)
REOPEN = settings["slideshow"]["reopen_hours"] * 3600
STATS = "PHOTOFRAME_STATS" in os.environ        # print how smooth each transition was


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

    def __init__(self, path, effect, show):
        self.path, self.effect = path, effect
        width, height = show.size
        with Image.open(path) as image:
            exif = image.getexif()
            label = label_of(exif)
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
        self.picture = show.from_image(canvas)
        self.label = show.from_surface(text([(label, 20)])) if label else None


def label_of(exif):
    """When and where the photo was taken, as far as it is known and wanted."""
    taken = WIDGETS["photo_date"] and date_taken(exif)
    place = WIDGETS["photo_place"] and place_taken(exif)
    if place and len(place) > 40:
        place = place[:39] + "…"
    return " · ".join(part for part in (taken and f"Taken {taken}", place) if part)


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


def shuffled(effects, last):
    """All effects in random order, taken from the end, not starting with the last one again."""
    order = random.sample(effects, len(effects))
    if len(order) > 1 and order[-1] == last:
        order.insert(random.randrange(len(order) - 1), order.pop())
    return order


class Show:
    """Loads photos, changes them at the right time and keeps the widgets up to date.

    A subclass draws. It turns pictures into its own kind with from_image and
    from_surface, and draws again after redraw and widget_changed.
    """

    def __init__(self, display, effects):
        self.display, self.effects, self.loop = display, effects, GLib.MainLoop()
        area = (display.get_primary_monitor() or display.get_monitor(0)).get_geometry()
        self.size = area.width, area.height
        self.deck, self.code, self.skipped, self.round = Deck(), 0, set(), []
        self.photo = self.coming = self.started = None
        self.due, self.frames, self.widgets, self.minute = 0, [], {}, None
        GLib.timeout_add_seconds(max(1, round(REOPEN)), self.leave, PLANNED)
        if WIDGETS["clock"] or WIDGETS["weekdays"]:
            self.update_clock()
            GLib.timeout_add_seconds(1, self.update_clock)
        self.sources = {"forecast": Weather(settings["weather"]["place"] if WIDGETS["weather"] else ""),
                        "board": Departures(WIDGETS["departures"])}
        GLib.timeout_add_seconds(2, self.update_sources)
        self.load()

    def run(self):
        self.loop.run()
        return self.code

    def leave(self, code):
        self.code = code
        self.loop.quit()
        return True

    # For the subclass

    def from_image(self, image):
        raise NotImplementedError

    def from_surface(self, surface):
        raise NotImplementedError

    def measure(self, picture):
        """Width and height as the viewer sees them."""
        raise NotImplementedError

    def open(self):
        """The first photo is there: show the window."""
        raise NotImplementedError

    def redraw(self):
        raise NotImplementedError

    def prepare(self, photo):
        """Gets a transition ready while the old photo is showing. Returns its name."""
        return photo.effect

    def begin(self):
        """A transition starts."""
        self.redraw()

    def clean(self, old):
        """A transition has ended, or was cancelled if old is None."""

    def free(self, picture):
        """This picture is not needed any more."""

    def widget_changed(self, name, before, after):
        self.redraw()

    # Loading, in the background so that nothing on screen waits for it

    def load(self):
        if self.effects and not self.round:
            self.round = shuffled(self.effects, self.photo.effect if self.photo else None)
        threading.Thread(target=self.load_next, args=(self.round[-1] if self.round else None,), daemon=True).start()
        return False

    def load_next(self, effect):
        photo, begun = None, time.monotonic()
        try:
            self.deck.rescan()
            for _ in range(len(self.deck.known)):
                path = self.deck.next()
                if not path:
                    break
                try:
                    photo = Photo(path, effect, self)
                    break
                except Exception as problem:
                    if path in self.skipped:
                        continue        # mentioned before
                    self.skipped.add(path)
                    tell(f"skipped {path}: {problem}")
        finally:
            if STATS and photo:
                print(f"load {time.monotonic() - begun:.2f}s {os.path.basename(photo.path)}", flush=True)
            GLib.idle_add(self.loaded, photo)

    def loaded(self, photo):
        if photo and not self.photo:
            self.photo, self.due = photo, time.monotonic() + INTERVAL
            self.open()
            self.load()
        elif photo:
            self.coming = photo
            if photo.effect:
                photo.effect = self.prepare(photo)
            GLib.timeout_add(round(max(0, self.due - time.monotonic()) * 1000), self.switch)
        elif not self.photo:
            tell(f"there is no photo in {PHOTO_DIR}")
            self.leave(NO_PHOTO)
        else:
            GLib.timeout_add_seconds(5, self.load)
        return False

    # Showing

    def switch(self):
        now = time.monotonic()
        self.due = now + INTERVAL
        if self.coming.path == self.photo.path or not os.path.exists(self.coming.path):
            unused, self.coming = self.coming, None     # the only photo, or deleted in the meantime
            self.free(unused.picture)
            self.free(unused.label)
            self.clean(None)
            GLib.timeout_add(1000, self.load)
            return False
        if self.round:
            self.round.pop()
        if self.coming.effect:
            self.started, self.frames = now, []
            if WIDGETS["effect_name"]:
                self.widget("name", text([(self.coming.effect, 20)]))
            self.begin()
        else:
            self.finish()
            self.redraw()
        return False

    def finish(self):
        if STATS and len(self.frames) > 1:
            gaps = [b - a for a, b in zip(self.frames, self.frames[1:])]
            print(f"{self.coming.effect}: {len(gaps) / sum(gaps):.1f} pictures/s, "
                  f"longest gap {max(gaps) * 1000:.0f} ms", flush=True)
        old = self.photo
        self.photo, self.coming, self.started, self.frames = self.coming, None, None, []
        self.clean(old)
        self.free(old.picture)
        self.free(old.label)
        self.load()

    def progress(self, now):
        """How far the transition is, from 0 to 1."""
        return min(1, (now - self.started) / TRANSITION)

    def labels(self, done):
        """The dates of the photos and how visible each is."""
        if self.started:
            return (self.photo.label, 1 - 2 * done), (self.coming.label, 2 * done - 1)
        return (self.photo.label, 1),

    # Widgets

    def widget(self, name, surface):
        before, after = self.widgets.get(name), self.from_surface(surface) if surface else None
        self.widgets[name] = after
        self.widget_changed(name, before, after)
        self.free(before)

    def place(self, name, picture):
        """Where a widget goes: the position of its top left corner."""
        (width, height), (w, h), near = self.size, self.measure(picture), MARGIN // 2
        above = lambda other: self.measure(self.widgets[other])[1] if self.widgets.get(other) else 0
        if name == "name":
            return MARGIN, MARGIN
        if name == "large":
            return (width - w) // 2, MARGIN
        if name == "clock":
            return width - MARGIN - w, height - MARGIN - h
        if name == "forecast":
            return near, height - near - h
        if name == "board":
            return width - near - w, height - near - h - (above("clock") + near if above("clock") else 0)
        return MARGIN, height - MARGIN - h - above("forecast")      # the date of a photo

    def update_clock(self):
        now = time.localtime()
        # Until the computer has fetched the time from the network it can be wrong
        minute = now[:5] if now.tm_year >= 2026 else None
        if minute != self.minute:
            self.minute = minute
            corner = WIDGETS["clock"] and settings["clock"]["style"] == "corner"
            day = f"{time.strftime('%A', now)} {now.tm_mday} {time.strftime('%B', now)}"
            if corner:
                self.widget("clock", minute and text([(time.strftime("%H:%M", now), 44), (day, 20)], right=True))
            if WIDGETS["weekdays"] or not corner:
                self.widget("large", minute and clock.picture(now, WIDGETS["clock"] and not corner, WIDGETS["weekdays"]))
        return True

    def update_sources(self):
        for name, source in self.sources.items():
            if source.changed():
                self.widget(name, source.picture)
        return True

    def on_event(self, event):
        """Esc, q, a double click or closing the window ends the slideshow."""
        kind = event.type
        if (kind == Gdk.EventType.DELETE or (kind == Gdk.EventType.DOUBLE_BUTTON_PRESS and event.button == 1)
                or (kind == Gdk.EventType.KEY_PRESS and event.keyval in (Gdk.KEY_Escape, Gdk.KEY_q, Gdk.KEY_Q))):
            self.leave(CLOSED)
