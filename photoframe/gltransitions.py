"""Prepares effects from the GL Transitions collection for this project's drawing code.

The effects are separate files, fetched by get-effects.sh. Their rules are at
https://github.com/gl-transitions/gl-transitions#gl-transition-specification-v1
"""
import functools
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
FOLDER = os.path.join(HERE, "..", "effects")
# From a place as the viewer sees it (from the bottom left) to the turned picture.
# Each one is also its own opposite.
TURNED = ("vec2(v.x, 1.0 - v.y)", "vec2(1.0 - v.y, 1.0 - v.x)", "vec2(1.0 - v.x, v.y)", "vec2(v.y, v.x)")
VERTEX = b"""attribute vec2 p; varying vec2 my_place;
void main() { my_place = p; gl_Position = vec4(p.x * 2.0 - 1.0, (p.y * 2.0 - 1.0) * %s, 0.0, 1.0); }"""
FRAME = """precision highp float;
varying vec2 my_place;
uniform sampler2D my_first, my_second;
uniform vec4 my_part_a, my_part_b;
uniform float progress;
const float ratio = %s;
vec2 my_turn(vec2 v) { return %s; }
vec4 getFromColor(vec2 uv) { return texture2D(my_first, my_part_a.xy + my_turn(uv) * my_part_a.zw); }
vec4 getToColor(vec2 uv) { return texture2D(my_second, my_part_b.xy + my_turn(uv) * my_part_b.zw); }
#line 1
%s
void main() { vec4 c = transition(my_turn(my_place)); gl_FragColor = vec4(c.rgb * c.a, 1.0); }
"""
SETTING = re.compile(r"^[ \t]*uniform[ \t]+(\w+)[ \t]+(\w+)([^\n]*)$", re.M)
VALUE = re.compile(r"=[ \t]*(\w+\([^)]*\)|[-+.\w]+)")


def available():
    try:
        return {name[:-5] for name in os.listdir(FOLDER) if name.endswith(".glsl")}
    except OSError:
        return set()


@functools.cache
def table(only_chosen=False):
    """How many times narrower and lower each usable effect is drawn, from effects.tsv."""
    with open(os.path.join(HERE, "effects.tsv"), encoding="utf-8") as file:
        rows = [line.split() for line in file if line.strip() and line[0] != "#"]
    return {row[0]: int(row[1]) for row in rows if not only_chosen or "chosen" in row[2:]}


def with_value(setting):
    """Turns a setting with its standard value in a remark into a constant."""
    kind, name, rest = setting.groups()
    value = VALUE.search(rest)
    return f"const {kind} {name} = {kind}({value.group(1)});" if value else setting.group()


def source(name, turn, ratio):
    """The complete program for one effect, with its standard settings built in."""
    with open(os.path.join(FOLDER, name + ".glsl"), encoding="utf-8") as file:
        code = SETTING.sub(with_value, file.read().replace("\r", ""))
    left = re.search(r"^[ \t]*uniform[^;]*;", code, re.M)
    if left:
        raise ValueError(f"needs a setting without a standard value: {left.group().strip()}")
    # Some drivers refuse anything but plain characters, which only occur in remarks here
    return (FRAME % (repr(float(ratio)), TURNED[turn], code)).encode("ascii", "replace")
