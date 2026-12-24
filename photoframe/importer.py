"""Prepares the photos in the input folder for the slideshow.

Started every time the slideshow opens, so also at its planned restart. Compares the
input folder with "converted" in the photo folder and writes only what is missing there:
- larger than max_size on either side: scaled down to fit, saved as JPG
- not larger: used as it is, without a second copy on the storage. PNG becomes JPG if
  that is smaller, and formats the slideshow cannot read always become JPG
- no longer in the input folder: removed from "converted"
The input folder itself is never changed.
"""
import errno
import fcntl
import io
import os
import resource
import shutil
import subprocess
import sys
import tempfile
import time

from PIL import Image, ImageCms, ImageOps

from . import places
from .config import settings

INPUT = os.path.expanduser(settings["photos"]["input_folder"])
OUTPUT = os.path.join(os.path.expanduser(settings["photos"]["folder"]), "converted")
MAX_SIZE, QUALITY = settings["photos"]["max_size"], settings["photos"]["quality"]
SHOWN = (".jpg", ".jpeg", ".png", ".webp")          # the slideshow reads these itself
PHONE = (".heic", ".heif", ".avif")                 # read with heif-dec (libheif-tools)
KINDS = SHOWN + PHONE + (".tif", ".tiff", ".bmp")
STILL_COPYING = 10      # a file changed this many seconds ago may not be complete


def say(*words):
    print("photoframe: import:", *words, file=sys.stderr, flush=True)


def files_in(folder):
    """All files, as paths relative to the folder. Fails if any part cannot be read."""
    def stop(problem):
        raise problem
    return {os.path.relpath(os.path.join(place, name), folder)
            for place, _, names in os.walk(folder, onerror=stop) for name in names}


def results(photo):
    """The names a photo can have in the output folder: as it is, or converted."""
    return [photo, photo + ".jpg"] if photo.lower().endswith(SHOWN) else [photo + ".jpg"]


def remove_old(photos, made):
    wanted = {name for photo in photos for name in results(photo)}
    old = made - wanted
    for name in old:
        os.remove(os.path.join(OUTPUT, name))
    if old:
        for place, _, _ in os.walk(OUTPUT, topdown=False):
            if place != OUTPUT and not os.listdir(place):
                os.rmdir(place)
    return len([name for name in old if not os.path.basename(name).startswith(".")])


def to_srgb(image, profile):
    if profile:
        try:
            return ImageCms.profileToProfile(image, ImageCms.ImageCmsProfile(io.BytesIO(profile)),
                                             ImageCms.createProfile("sRGB"), outputMode="RGB")
        except (ImageCms.PyCMSError, OSError, ValueError):
            pass
    return image.convert("RGB")


def as_jpg(source):
    """The converted photo as JPG data, or None if it can be used as it is."""
    with Image.open(source) as image:
        exif, profile = image.getexif(), image.info.get("icc_profile")
        scale = min(1, MAX_SIZE / image.width, MAX_SIZE / image.height)
        size = [max(1, round(side * scale)) for side in image.size]
        small = scale == 1 and source.lower().endswith(SHOWN)
        if small and image.format != "PNG":
            image.load()        # fails here if the file is damaged or incomplete
            return None
        image.draft("RGB", size)
        if image.has_transparency_data:
            image = image.convert("RGBA")
            image = Image.alpha_composite(Image.new("RGBA", image.size, "black"), image)
        elif image.mode not in ("RGB", "L", "CMYK"):
            image = image.convert("RGB")
        if image.size != tuple(size):
            image = image.resize(size, Image.Resampling.LANCZOS, reducing_gap=3)
        image = to_srgb(image, profile)
        image.getexif()[0x0112] = exif.get(0x0112, 1)
        image = ImageOps.exif_transpose(image)
    data = io.BytesIO()
    image.save(data, "JPEG", quality=QUALITY, optimize=True, exif=to_keep(exif))
    if small and data.tell() >= os.path.getsize(source):
        return None
    return data.getbuffer()


def to_keep(exif):
    """Of a photo's details only what the slideshow shows: the date, and the town but not the position."""
    kept, details = Image.Exif(), exif.get_ifd(0x8769)
    for tag in (0x9003, 0x9004):
        if details.get(tag):
            kept.get_ifd(0x8769)[tag] = details[tag]
    where = places.position(exif) if places.ON else None
    town = where and places.locate(*where)
    if town:
        places.write(kept, town)
    return kept


def with_details(data, exif):
    """The same JPG with other details. The picture itself is not compressed again."""
    out, at = [data[:2]], 2
    new = exif.tobytes()
    new = b"\xff\xe1" + (len(new) + 2).to_bytes(2) + new
    while data[at] == 0xFF and 0xE0 <= data[at + 1] <= 0xEF:       # the blocks before the picture
        end = at + 2 + int.from_bytes(data[at + 2:at + 4])
        if data[at + 1] != 0xE0 and new:        # after the first block, if that is JFIF's
            out.append(new)
            new = b""
        if not (data[at + 1] == 0xE1 and data[at + 4:at + 10] == b"Exif\0\0"):
            out.append(data[at:end])
        at = end
    return b"".join([*out, new, data[at:]])


def add_town(photo, name):
    """Adds the town to a photo that was prepared without it. Returns whether it did."""
    if not places.ON or photo.lower().endswith(PHONE) or not name.endswith(".jpg"):
        return False
    target = os.path.join(OUTPUT, name)
    with Image.open(target) as image:
        if image.format != "JPEG" or image.getexif().get_ifd(places.GPS):
            return False        # has the town, or is the original, which has its position
    with Image.open(os.path.join(INPUT, photo)) as image:
        exif = image.getexif()
        details = to_keep(exif) if places.position(exif) else None
    if details is None or not details.get_ifd(places.GPS):     # details can look empty
        return False
    with open(target, "rb") as file:
        data = file.read()
    store(target, lambda file: file.write(with_details(data, details)))
    return True


def from_phone(source, folder):
    """Decodes HEIC and similar into memory-backed storage; returns the new file."""
    try:
        done = subprocess.run(["heif-dec", "-q", "100", source, os.path.join(folder, "photo.jpg")],
                              capture_output=True, text=True, timeout=300)
    except FileNotFoundError:
        raise ValueError("this format needs the package libheif-tools") from None
    found = sorted(os.listdir(folder))
    if done.returncode or not found:
        raise ValueError((done.stderr or done.stdout).strip()[:200] or "could not be read")
    return os.path.join(folder, found[0])


def prepare(photo):
    source = os.path.join(INPUT, photo)
    if photo.lower().endswith(PHONE):
        with tempfile.TemporaryDirectory(dir=os.environ.get("XDG_RUNTIME_DIR")) as folder:
            decoded = from_phone(source, folder)
            data = as_jpg(decoded)
            if data is None:
                with open(decoded, "rb") as file:
                    data = file.read()
    else:
        data = as_jpg(source)
    keep = data is None
    name = photo if keep or photo.endswith(".jpg") else photo + ".jpg"
    target = os.path.join(OUTPUT, name)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    if keep and not os.path.islink(source):
        try:
            os.link(source, target)     # a second name for the same data, nothing is copied
            return
        except OSError as problem:
            if problem.errno not in (errno.EXDEV, errno.EPERM, errno.EMLINK, errno.EOPNOTSUPP):
                raise
    if keep:
        with open(source, "rb") as original:
            store(target, lambda file: shutil.copyfileobj(original, file))
    else:
        store(target, lambda file: file.write(data))


def store(target, fill):
    """Hidden until complete, so neither the slideshow nor a power cut finds half a photo."""
    folder, base = os.path.split(target)
    partly = os.path.join(folder, f".{base}.part")
    try:
        with open(partly, "wb") as file:
            fill(file)
            file.flush()
            os.fsync(file.fileno())
        os.replace(partly, target)
    except BaseException:
        if os.path.exists(partly):
            os.remove(partly)
        raise


def compare(failed):
    """One look at both folders. Returns whether photos were still being copied."""
    # Skips hidden files, and $RECYCLE.BIN that Windows leaves on some drives
    photos = {name for name in files_in(INPUT)
              if name.lower().endswith(KINDS) and not any(part[0] in ".$" for part in name.split(os.sep))}
    if not photos:
        return False    # missing or empty by mistake: keep what is there
    made = files_in(OUTPUT) if os.path.isdir(OUTPUT) else set()
    removed, added, towns, copying = remove_old(photos, made), 0, 0, False
    for photo in sorted(photos - failed):
        try:
            there = made.intersection(results(photo))
            if there:
                towns += add_town(photo, there.pop())
                continue
            if 0 <= time.time() - os.path.getmtime(os.path.join(INPUT, photo)) < STILL_COPYING:
                copying = True
                continue
            prepare(photo)
            added += 1
        except FileNotFoundError:
            continue    # deleted in the meantime
        except Exception as problem:
            failed.add(photo)
            say(f"skipped {photo}: {problem or type(problem).__name__}")
            if getattr(problem, "errno", None) == errno.ENOSPC:
                break
    if added or removed:
        say(f"{added} added, {removed} removed")
    if towns:
        say(f"the town was added to {towns} photos")
    return copying


def main():
    if not INPUT:
        return
    if not os.path.isdir(INPUT):
        say(f"there is no folder {INPUT}")
        return
    lock = os.open(INPUT, os.O_RDONLY)      # only one at a time; writes no lock file
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return
    os.nice(19)         # the slideshow goes first
    resource.setrlimit(resource.RLIMIT_AS, (900 << 20, 900 << 20))
    failed = set()
    while compare(failed):
        time.sleep(STILL_COPYING)


main()
