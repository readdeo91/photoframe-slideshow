"""Starts the slideshow and opens it again when needed.

The settings are read again each time, so a change counts from the next opening.
"""
import fcntl
import os
import subprocess
import sys
import time

# The viewer's exit codes: closed by hand, planned restart, graphics chip did not work
CLOSED, PLANNED, NO_CHIP = 10, 11, 13


def main():
    lock = open(os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/tmp"), "photoframe-slideshow.lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        sys.exit("photoframe: the slideshow is already running")
    settings = dict(os.environ)
    while True:
        # In the background: the slideshow finds the new photos while it runs
        importer = subprocess.Popen([sys.executable, "-m", "photoframe.importer"],
                                    env={**os.environ, "PHOTOFRAME_QUIET": "1"})
        code = subprocess.call([sys.executable, "-m", "photoframe.viewer"], env=settings)
        if code == CLOSED:
            break
        if code == NO_CHIP or code < 0:         # refused, or stopped by a crash
            settings["PHOTOFRAME_NO_CHIP"] = "1"
        elif code == PLANNED:
            settings.pop("PHOTOFRAME_NO_CHIP", None)    # give it another chance
        if code != PLANNED:
            time.sleep(5)       # no photos yet, or something failed
        importer.wait()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
