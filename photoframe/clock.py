"""Clock in the style of two KDE Plasma widgets, for the photo slideshow.

Day name, date and time look like "Modern Clock" by Prayag Jain, the row of days like
"Petik" by zayronxio. Only the look is copied, the drawing is done here. The fonts
Anurati, Poppins and Noto Sans go in ~/.local/share/fonts; without them it uses others.
Sizes are the widgets' own pixels, the size in the config makes everything smaller or larger.
"""
import time

import cairo
import gi

gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Pango, PangoCairo
from PIL import Image, ImageFilter

from .config import settings

SCALE = settings["clock"]["size"] / 100
WHITE, BLUE = (1, 1, 1), (4 / 255, 149 / 255, 1)
LINES = 5               # space between day name, date and time
GAP = 21                # space above the row of days
LETTER = 33             # row of days: size of a letter ...
CIRCLE = LETTER * 1.3   # ... and of the circle around today
EDGE = 20               # room for the shadow


def line(cr, words, font, size, spacing=0):
    layout = PangoCairo.create_layout(cr)
    description = Pango.FontDescription(font)
    description.set_absolute_size(size * Pango.SCALE)
    layout.set_font_description(description)
    if spacing:
        attributes = Pango.AttrList()
        attributes.insert(Pango.attr_letter_spacing_new(spacing * Pango.SCALE))
        layout.set_attributes(attributes)
    layout.set_text(words, -1)
    return layout, layout.get_pixel_size()


def shadowed(surface):
    """The picture with a soft shadow, so that it can be read on a light photo."""
    width, height = surface.get_width(), surface.get_height()
    surface.flush()
    alpha = Image.frombuffer("RGBA", (width, height), bytes(surface.get_data()), "raw", "RGBA",
                             surface.get_stride(), 1).getchannel("A")
    size = (max(1, width // 3), max(1, height // 3))      # blurred small, that is much faster
    alpha = alpha.resize(size, Image.BOX).filter(ImageFilter.GaussianBlur(1.6))
    alpha = alpha.point(lambda a: min(200, a * 2))
    none = Image.new("L", size)
    small = bytearray(Image.merge("RGBA", (none, none, none, alpha)).tobytes())
    shadow = cairo.ImageSurface.create_for_data(small, cairo.FORMAT_ARGB32, *size, size[0] * 4)
    result = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
    cr = cairo.Context(result)
    cr.save()
    cr.scale(width / size[0], height / size[1])
    cr.set_source_surface(shadow, 0, 0)
    cr.paint()
    cr.restore()
    cr.set_source_surface(surface, 0, 0)
    cr.paint()
    return result


def picture(now, clock, weekdays):
    """The clock and the row of days for a time.struct_time, as a cairo picture."""
    if not clock and not weekdays:
        return None
    scratch = cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1))
    lines = [(line(scratch, time.strftime("%A", now).upper(), "Anurati", 120, 17), WHITE),
             (line(scratch, time.strftime("%d %b %Y", now).upper(), "Poppins", 30, 3), BLUE),
             (line(scratch, time.strftime("- %H:%M -", now), "Poppins", 25, 3), WHITE)] if clock else []
    days = [line(scratch, letter, "Noto Sans, Sans Bold", LETTER) for letter in "MTWTFSS"] if weekdays else []
    between = days[0][1][1] / 2 if days else 0
    row = 7 * CIRCLE + 6 * between if days else 0
    gap = GAP if lines and days else 0
    width = max([row] + [size[0] for (_, size), _ in lines]) + 2 * EDGE
    height = sum(size[1] + LINES for (_, size), _ in lines) + 2 * EDGE + gap + (CIRCLE if days else 0)

    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, round(width * SCALE), round(height * SCALE))
    cr = cairo.Context(surface)
    cr.scale(SCALE, SCALE)
    y = EDGE
    for (layout, size), colour in lines:
        cr.set_source_rgb(*colour)
        cr.move_to((width - size[0]) / 2, y)
        PangoCairo.show_layout(cr, layout)
        y += size[1] + LINES
    x, y = (width - row) / 2, y + gap
    cr.set_source_rgb(*WHITE)
    for number, (layout, size) in enumerate(days):
        today = number == now.tm_wday
        if today:
            cr.new_path()
            cr.arc(x + CIRCLE / 2, y + CIRCLE / 2, CIRCLE / 2, 0, 7)
            cr.fill()
            cr.set_operator(cairo.OPERATOR_DEST_OUT)     # today's letter is cut out
        cr.move_to(x + (CIRCLE - size[0]) / 2, y + (CIRCLE - size[1]) / 2)
        PangoCairo.show_layout(cr, layout)
        cr.set_operator(cairo.OPERATOR_OVER)
        x += CIRCLE + between
    return shadowed(surface)
