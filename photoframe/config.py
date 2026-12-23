"""The settings: config.toml, and private values from the file .env next to it.

Every setting has a default here, so config.toml only needs the ones to change. A
setting that cannot be used is reported and replaced by its default: a photo frame
should never stay dark because of a typing mistake.
"""
import math
import os
import sys
import tomllib

PATH = os.path.expanduser(os.environ.get("PHOTOFRAME_CONFIG") or "~/.config/photoframe-slideshow/config.toml")
DEFAULTS = {
    "photos": {"folder": "~/Pictures", "minutes": 5.0, "input_folder": "", "max_size": 1920, "quality": 100},
    "transitions": {"effects": "none", "seconds": 2.0},
    "widgets": {"clock": True, "weekdays": True, "photo_date": True, "weather": False, "departures": False,
                "effect_name": False},
    "clock": {"style": "large", "size": 67},
    "weather": {"place": "", "size": 72},
    "departures": {"radius": 300, "size": 100},
    "slideshow": {"reopen_hours": 12.0},
}
CHOICES = {("transitions", "effects"): ("none", "twelve", "all"), ("clock", "style"): ("large", "corner")}
LOWEST = {("photos", "minutes"): 1 / 30, ("photos", "max_size"): 100, ("photos", "quality"): 1,
          ("transitions", "seconds"): 0.1, ("clock", "size"): 20, ("weather", "size"): 40,
          ("departures", "radius"): 1, ("departures", "size"): 40, ("slideshow", "reopen_hours"): 0.001}


def tell(problem):
    if "PHOTOFRAME_QUIET" not in os.environ:      # the importer; the viewer reports the same
        print(f"photoframe: {problem}", file=sys.stderr, flush=True)


def usable(section, name, value):
    """The value in the right form, or an error that says what is wrong with it."""
    default, where = DEFAULTS[section][name], (section, name)
    if isinstance(default, bool) or isinstance(value, bool):
        if type(value) is not type(default):
            raise ValueError("must be true or false" if isinstance(default, bool) else "cannot be true or false")
    elif isinstance(default, str):
        if not isinstance(value, str):
            raise ValueError("must be text in quotes")
    elif not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError("must be a number")
    else:
        value = type(default)(value)
        if not value >= LOWEST[where]:
            raise ValueError(f"must be at least {LOWEST[where]:.3g}")
    if where in CHOICES and value not in CHOICES[where]:
        raise ValueError("must be one of: " + ", ".join(CHOICES[where]))
    return value


def read(path=PATH, tell=tell):
    settings = {section: dict(values) for section, values in DEFAULTS.items()}
    try:
        with open(path, "rb") as file:
            found = tomllib.load(file)
    except FileNotFoundError:
        found = {}
    except (OSError, ValueError) as problem:
        tell(f"{path}: {problem}. All settings have their defaults now.")
        found = {}
    for section, values in found.items():
        if section not in DEFAULTS or not isinstance(values, dict):
            tell(f"config.toml: there is no section [{section}]")
            continue
        for name, value in values.items():
            if name not in DEFAULTS[section]:
                tell(f"config.toml: [{section}] has no setting {name}")
                continue
            try:
                settings[section][name] = usable(section, name, value)
            except ValueError as problem:
                tell(f"config.toml: [{section}] {name} {problem}. Using {DEFAULTS[section][name]!r}.")
    return settings


def private(path=PATH):
    """BKK_KEY and BKK_PLACE from .env, or from the environment if they are set there."""
    values = {}
    try:
        with open(os.path.join(os.path.dirname(path), ".env"), encoding="utf-8") as file:
            for line in file:
                name, equals, value = line.strip().partition("=")
                if equals and not name.startswith("#"):
                    values[name.strip()] = value.strip().strip("\"'")
    except FileNotFoundError:
        pass
    return {name: os.environ.get(name) or values.get(name, "") for name in ("BKK_KEY", "BKK_PLACE")}


settings, secrets = read(), private()


def effects():
    """The transitions to use, in turn."""
    chosen = settings["transitions"]["effects"]
    if chosen != "none":
        # TODO: "twelve" and "all" need the graphics chip version of the viewer, and the
        # benchmark of all GL Transitions to decide how each one is drawn
        tell(f'transitions "{chosen}" are not implemented yet, photos change without one')
    return []
