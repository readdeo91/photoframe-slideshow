"""Opens the slideshow: on the graphics chip if transitions need it, else with GTK.

Exit codes: 10 closed by hand, 11 planned restart, 12 no photo to show, 13 the graphics
chip did not work.
"""
import os
import sys

import gi

gi.require_version("Gdk", "3.0")
from gi.repository import Gdk

from . import gltransitions
from .config import settings, tell


def main():
    Gdk.init([])
    display, wanted, effects = Gdk.Display.get_default(), settings["transitions"]["effects"], []
    if not display:
        sys.exit("photoframe: there is no desktop to show the slideshow on")
    if wanted != "none":
        from .chip import ChipShow, missing
        problem = "it failed before" if "PHOTOFRAME_NO_CHIP" in os.environ else missing(display)
        if not problem:
            here = gltransitions.available()
            effects = sorted(here.intersection(gltransitions.table(wanted == "twelve")))
            if not effects:
                tell("no transitions found, using a crossfade. Get them with ./get-effects.sh")
            return ChipShow(display, effects or ["crossfade"])
        tell(f"not using the graphics chip: {problem}. Only simple transitions are possible")
    from .processor import EFFECTS, ProcessorShow
    return ProcessorShow(display, EFFECTS if wanted != "none" else [])


if __name__ == "__main__":
    show = main()
    code = show.run()
    sys.stdout.flush()
    os._exit(code)      # without waiting for a photo that is still loading
