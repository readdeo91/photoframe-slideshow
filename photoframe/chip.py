"""Draws the slideshow with the graphics chip (OpenGL ES 2, Wayland).

Pictures are turned for the panel when loaded, so the desktop can pass them on
without turning them again.
"""
import ctypes as C
import os
import subprocess
import time

from gi.repository import Gdk, GLib
from PIL import Image

from . import gltransitions
from .common import NO_CHIP, STATS, TRANSITION, Show
from .config import tell


def screen_turn():
    """How far the desktop turns the screen, in quarters."""
    try:
        out = subprocess.run(["wlr-randr"], capture_output=True, text=True, timeout=5).stdout
        return {"90": 1, "180": 2, "270": 3}.get(out.split("Transform:")[1].split()[0], 0)
    except (OSError, IndexError, subprocess.SubprocessError):
        return 0


TURN = screen_turn()


class Picture:
    """Pixels already turned for the panel; size is as seen by the viewer."""

    def __init__(self, image):
        self.size, self.texture = image.size, None
        if TURN:
            image = image.transpose((Image.Transpose.ROTATE_90, Image.Transpose.ROTATE_180,
                                     Image.Transpose.ROTATE_270)[TURN - 1])
        self.stored, self.pixels = image.size, image.tobytes()


def empty(stored):
    """A picture for the chip to draw into."""
    picture = Picture.__new__(Picture)
    picture.size = picture.stored = stored
    picture.texture = picture.pixels = None
    return picture


def turn(x, y, width, height, full_width, full_height):
    """The same rectangle, on the turned panel."""
    if TURN == 1:
        return y, full_width - x - width, height, width
    if TURN == 2:
        return full_width - x - width, full_height - y - height, width, height
    if TURN == 3:
        return full_height - y - height, x, height, width
    return x, y, width, height


P, I, U, F = C.c_void_p, C.c_int, C.c_uint, C.c_float
FRAME_DONE = C.CFUNCTYPE(None, P, P, C.c_uint32)
VERTEX = b"""attribute vec2 p; uniform vec4 place, from_a, from_b; varying vec2 a, b;
void main() { a = from_a.xy + p * from_a.zw; b = from_b.xy + p * from_b.zw;
  vec2 at = place.xy + p * place.zw; gl_Position = vec4(at.x * 2.0 - 1.0, 1.0 - at.y * 2.0, 0.0, 1.0); }"""
ONE = b"""precision highp float; varying vec2 a; uniform sampler2D first; uniform float light;
void main() { gl_FragColor = texture2D(first, a) * light; }"""
BOTH = b"""precision highp float; varying vec2 a, b; uniform sampler2D first, second; uniform float light;
void main() { gl_FragColor = mix(texture2D(first, a), texture2D(second, b), light); }"""
# Reduces a picture by reading every pixel of it, without needing more of the chip's memory
REDUCE = """precision highp float; varying vec2 a; uniform sampler2D first; const int n = %d;
void main() { vec4 sum = vec4(0.0);
  for (int i = 0; i < n; i++) for (int j = 0; j < n; j++)
    sum += texture2D(first, a + ((vec2(float(i), float(j)) + 0.5) / float(n) - 0.5) / vec2(%d.0, %d.0));
  gl_FragColor = sum / float(n * n); }"""


def pointer(thing):
    get = C.pythonapi.PyCapsule_GetPointer
    get.restype, get.argtypes = P, [C.py_object, C.c_char_p]
    return get(thing.__gpointer__, None)


class Chip:
    """Draws on a window with OpenGL ES."""

    def __init__(self, display, window, size, ready):
        self.size, self.ready = size, ready
        gdk, self.way = C.CDLL("libgdk-3.so.0"), C.CDLL("libwayland-client.so.0")
        way_egl, self.egl, self.gl = (C.CDLL(name) for name in
                                      ("libwayland-egl.so.1", "libEGL.so.1", "libGLESv2.so.2"))
        egl, gl, way = self.egl, self.gl, self.way
        for function in (gdk.gdk_wayland_window_get_wl_surface, gdk.gdk_wayland_display_get_wl_display):
            function.restype, function.argtypes = P, [P]
        way.wl_proxy_marshal_constructor.restype = P
        way.wl_proxy_marshal_constructor.argtypes = [P, C.c_uint32, P, P]
        way.wl_proxy_marshal.argtypes = [P, C.c_uint32, I]
        way.wl_proxy_add_listener.argtypes = [P, P, P]
        way.wl_proxy_destroy.argtypes = [P]
        self.callback = C.addressof(C.c_byte.in_dll(way, "wl_callback_interface"))
        way_egl.wl_egl_window_create.restype, way_egl.wl_egl_window_create.argtypes = P, [P, I, I]
        egl.eglGetPlatformDisplay.restype, egl.eglGetPlatformDisplay.argtypes = P, [U, P, P]
        egl.eglInitialize.argtypes = [P, P, P]
        egl.eglChooseConfig.argtypes = [P, P, P, I, P]
        egl.eglGetConfigAttrib.argtypes = [P, P, I, P]
        egl.eglCreateContext.restype, egl.eglCreateContext.argtypes = P, [P, P, P, P]
        egl.eglCreateWindowSurface.restype, egl.eglCreateWindowSurface.argtypes = P, [P, P, P, P]
        egl.eglMakeCurrent.argtypes = [P, P, P, P]
        egl.eglSwapBuffers.argtypes, egl.eglSwapInterval.argtypes = [P, P], [P, I]
        gl.glGetString.restype = C.c_char_p
        gl.glUniform1f.argtypes, gl.glUniform4f.argtypes = [I, F], [I, F, F, F, F]
        gl.glVertexAttribPointer.argtypes = [U, I, U, C.c_ubyte, I, P]
        gl.glTexImage2D.argtypes = [U, I, I, I, I, I, U, U, P]
        gl.glClearColor.argtypes = [F] * 4

        self.surface = gdk.gdk_wayland_window_get_wl_surface(pointer(window))
        self.display = egl.eglGetPlatformDisplay(
            0x31D8, gdk.gdk_wayland_display_get_wl_display(pointer(display)), None)
        self.need(self.display and egl.eglInitialize(self.display, None, None), "EGL")
        egl.eglBindAPI(0x30A0)
        configs, count = (P * 64)(), I()
        # Window, OpenGL ES 2, 8 bits per colour, no transparency
        egl.eglChooseConfig(self.display, (I * 11)(0x3033, 4, 0x3040, 4, 0x3024, 8, 0x3021, 0, 0x3025, 0, 0x3038),
                            configs, 64, C.byref(count))
        plain = [c for c in configs[:count.value] if self.attribute(c, 0x3024) == 8
                 and self.attribute(c, 0x3021) == 0] or configs[:count.value]
        self.need(plain, "screen format")
        context = egl.eglCreateContext(self.display, plain[0], None, (I * 3)(0x3098, 2, 0x3038))
        panel = size if TURN in (0, 2) else size[::-1]
        way.wl_proxy_marshal(self.surface, 7, TURN)     # wl_surface.set_buffer_transform
        self.target = egl.eglCreateWindowSurface(
            self.display, plain[0], way_egl.wl_egl_window_create(self.surface, *panel), None)
        self.need(context and self.target
                  and egl.eglMakeCurrent(self.display, self.target, self.target, context), "drawing")
        egl.eglSwapInterval(self.display, 0)            # paced by the desktop instead, see request
        self.name = gl.glGetString(0x1F01).decode()
        self.panel, self.into = panel, U()
        gl.glGenFramebuffers(1, C.byref(self.into))
        gl.glViewport(0, 0, *panel)
        self.corners = (F * 8)(0, 0, 1, 0, 0, 1, 1, 1)
        gl.glEnableVertexAttribArray(0)
        gl.glVertexAttribPointer(0, 2, 0x1406, 0, 0, self.corners)
        gl.glBlendFunc(1, 0x0303)
        gl.glClearColor(0, 0, 0, 1)
        self.one, self.both, self.reducers = self.program(ONE), self.program(BOTH), {}
        self.thunk = FRAME_DONE(self.frame_done)
        self.listener = (P * 1)(C.cast(self.thunk, P).value)

    @staticmethod
    def need(works, what):
        if not works:
            raise RuntimeError(f"graphics chip: {what} not available")

    def attribute(self, config, which):
        value = I()
        self.egl.eglGetConfigAttrib(self.display, config, which, C.byref(value))
        return value.value

    def program(self, fragment, vertex=VERTEX, first="first", second="second",
                others=("place", "from_a", "from_b", "light")):
        gl, program, good = self.gl, self.gl.glCreateProgram(), I()
        for kind, source in ((0x8B31, vertex), (0x8B30, fragment)):
            shader = gl.glCreateShader(kind)
            gl.glShaderSource(shader, 1, (C.c_char_p * 1)(source), None)
            gl.glCompileShader(shader)
            gl.glAttachShader(program, shader)
            gl.glDeleteShader(shader)       # goes together with the program
        gl.glBindAttribLocation(program, 0, b"p")
        gl.glLinkProgram(program)
        gl.glGetProgramiv(program, 0x8B82, C.byref(good))
        if not good.value:
            gl.glDeleteProgram(program)
            raise RuntimeError("the graphics chip refuses this effect")
        gl.glUseProgram(program)
        where = {name: gl.glGetUniformLocation(program, name.encode())
                 for name in (first, second, *others)}
        gl.glUniform1i(where[first], 0)
        gl.glUniform1i(where[second], 1)
        return program, where

    def prepare(self, name, first, second):
        """Gets a GL Transitions effect ready, so that it can start without a pause."""
        less = gltransitions.table().get(name, 1)
        effect = self.program(gltransitions.source(name, TURN, self.size[0] / self.size[1]),
                              gltransitions.VERTEX % (b"-1.0" if less == 1 else b"1.0"),
                              "my_first", "my_second", ("my_part_a", "my_part_b", "progress"))
        small = []
        if less > 1:
            size = [side // less for side in self.panel]
            small = [self.reduced(first, size, less), self.reduced(second, size, less), empty(size)]
        effect += (small,)
        # The first use completes the preparation; the next picture starts by clearing this
        self.draw_transition(effect, first, second, 0)
        self.gl.glFlush()
        return effect

    def drop(self, effect):
        self.gl.glDeleteProgram(effect[0])
        for picture in effect[2]:
            self.free(picture)

    def draw_into(self, picture):
        """Sends all drawing into a picture, or back to the screen with None."""
        gl = self.gl
        if picture:
            self.bind(0, picture)
            gl.glBindFramebuffer(0x8D40, self.into)
            gl.glFramebufferTexture2D(0x8D40, 0x8CE0, 0x0DE1, picture.texture, 0)
        else:
            gl.glBindFramebuffer(0x8D40, 0)
        gl.glViewport(0, 0, *(picture.stored if picture else self.panel))

    def reduced(self, picture, size, less):
        """A small copy of a picture, without the flicker of skipped pixels."""
        gl, small = self.gl, empty(size)
        if less not in self.reducers:       # each reading already averages 2 x 2 pixels
            self.reducers[less] = self.program((REDUCE % ((less + 1) // 2, *size)).encode())
        self.draw_into(small)
        program, where = self.reducers[less]
        gl.glUseProgram(program)
        self.bind(0, picture)
        gl.glUniform4f(where["place"], 0, 0, 1, 1)
        gl.glUniform4f(where["from_a"], 0, 1, 1, -1)    # pictures are stored from the top
        gl.glDisable(0x0BE2)
        gl.glDrawArrays(5, 0, 4)
        self.draw_into(None)
        return small

    def draw_transition(self, effect, first, second, done):
        gl, (program, where, small) = self.gl, effect
        if small:
            self.draw_into(small[2])
        gl.glUseProgram(program)
        self.bind(0, small[0] if small else first)
        self.bind(1, small[1] if small else second)
        gl.glUniform4f(where["my_part_a"], *turn(0, 0, 1, 1, 1, 1))
        gl.glUniform4f(where["my_part_b"], *turn(0, 0, 1, 1, 1, 1))
        gl.glUniform1f(where["progress"], done)
        gl.glDisable(0x0BE2)
        gl.glDrawArrays(5, 0, 4)
        if small:
            self.draw_into(None)
            self.draw(small[2])
            # The sharp photo gives way at the start and comes back at the end
            if done < 0.1:
                self.draw(first, light=1 - done / 0.1, blend=True, fill=True)
            elif done > 0.85:
                self.draw(second, light=(done - 0.85) / 0.15, blend=True, fill=True)

    def bind(self, unit, picture):
        gl = self.gl
        gl.glActiveTexture(0x84C0 + unit)
        if picture.texture is None:
            picture.texture = U()
            gl.glGenTextures(1, C.byref(picture.texture))
            gl.glBindTexture(0x0DE1, picture.texture)
            for name, value in ((0x2801, 0x2601), (0x2800, 0x2601), (0x2802, 0x812F), (0x2803, 0x812F)):
                gl.glTexParameteri(0x0DE1, name, value)
            gl.glTexImage2D(0x0DE1, 0, 0x1908, *picture.stored, 0, 0x1908, 0x1401, picture.pixels)
            picture.pixels = None
        else:
            gl.glBindTexture(0x0DE1, picture.texture)

    def free(self, picture):
        if picture and picture.texture is not None:
            self.gl.glDeleteTextures(1, C.byref(picture.texture))
            picture.texture = None

    def draw(self, picture, x=0, y=0, light=1, second=None, blend=False, fill=False):
        """Puts a picture on the screen; with a second one, light is the mix of the two."""
        gl = self.gl
        program, where = self.both if second else self.one
        gl.glUseProgram(program)
        self.bind(0, picture)
        if second:
            self.bind(1, second)
            gl.glUniform4f(where["from_b"], *turn(0, 0, 1, 1, 1, 1))
        width, height = self.size if fill or not blend else picture.size
        gl.glUniform4f(where["place"], *turn(x / self.size[0], y / self.size[1],
                                             width / self.size[0], height / self.size[1], 1, 1))
        gl.glUniform4f(where["from_a"], *turn(0, 0, 1, 1, 1, 1))
        gl.glUniform1f(where["light"], light)
        (gl.glEnable if blend else gl.glDisable)(0x0BE2)
        gl.glDrawArrays(5, 0, 4)

    def request(self):
        """Has self.ready called once, when the desktop wants the next picture."""
        callback = self.way.wl_proxy_marshal_constructor(self.surface, 3, self.callback, None)
        self.way.wl_proxy_add_listener(callback, self.listener, None)

    def frame_done(self, _, callback, __):
        self.way.wl_proxy_destroy(callback)
        self.ready()

    def show(self):
        self.egl.eglSwapBuffers(self.display, self.target)
        problem = self.gl.glGetError()
        if problem:
            tell(f"graphics error {problem:#x}")


def missing(display):
    """Why the graphics chip cannot be used, or None if it can."""
    if display.__gtype__.name != "GdkWaylandDisplay":
        return "the desktop does not use Wayland"
    try:
        gdk, egl, gl = (C.CDLL(name) for name in ("libgdk-3.so.0", "libEGL.so.1", "libGLESv2.so.2"))
        C.CDLL("libwayland-egl.so.1")
        gdk.gdk_wayland_display_get_wl_display.restype, gdk.gdk_wayland_display_get_wl_display.argtypes = P, [P]
    except (OSError, AttributeError) as problem:
        return str(problem)
    egl.eglGetPlatformDisplay.restype, egl.eglGetPlatformDisplay.argtypes = P, [U, P, P]
    egl.eglInitialize.argtypes = [P, P, P]
    egl.eglChooseConfig.argtypes = [P, P, P, I, P]
    egl.eglCreateContext.restype, egl.eglCreateContext.argtypes = P, [P, P, P, P]
    egl.eglMakeCurrent.argtypes = [P, P, P, P]
    egl.eglDestroyContext.argtypes = [P, P]
    gl.glGetString.restype = C.c_char_p
    screen = egl.eglGetPlatformDisplay(0x31D8, gdk.gdk_wayland_display_get_wl_display(pointer(display)), None)
    if not (screen and egl.eglInitialize(screen, None, None)):
        return "it does not start"
    egl.eglBindAPI(0x30A0)
    config, count = P(), I()
    egl.eglChooseConfig(screen, (I * 5)(0x3033, 4, 0x3040, 4, 0x3038), C.byref(config), 1, C.byref(count))
    context = count.value and egl.eglCreateContext(screen, config, None, (I * 3)(0x3098, 2, 0x3038))
    if not (context and egl.eglMakeCurrent(screen, None, None, context)):
        return "it does not start"
    name = (gl.glGetString(0x1F01) or b"").decode()
    egl.eglMakeCurrent(screen, None, None, None)
    egl.eglDestroyContext(screen, context)
    if any(word in name.lower() for word in ("llvmpipe", "softpipe", "swrast")) and "PHOTOFRAME_ANY_CHIP" not in os.environ:
        return "there is no driver for it"
    return None


class ChipShow(Show):
    def __init__(self, display, effects):
        self.window = self.chip = self.effect = None
        self.waiting, self.again = 0, False
        super().__init__(display, effects)
        GLib.timeout_add_seconds(1, self.unstick)

    def from_image(self, image):
        return Picture(image)

    def from_surface(self, surface):
        surface.flush()
        return Picture(Image.frombytes("RGBA", (surface.get_width(), surface.get_height()),
                                       bytes(surface.get_data()), "raw", "BGRA", surface.get_stride()))

    def measure(self, picture):
        return picture.size

    def open(self):
        looks = Gdk.WindowAttr()
        looks.window_type, looks.wclass = Gdk.WindowType.TOPLEVEL, 0
        looks.width, looks.height = self.size
        looks.event_mask = (Gdk.EventMask.KEY_PRESS_MASK | Gdk.EventMask.BUTTON_PRESS_MASK
                            | Gdk.EventMask.STRUCTURE_MASK)
        self.window = Gdk.Window.new(None, looks, 0)
        self.window.set_title("Photo slideshow")
        self.window.set_cursor(Gdk.Cursor.new_for_display(self.display, Gdk.CursorType.BLANK_CURSOR))
        Gdk.event_handler_set(self.on_any_event)
        self.window.fullscreen()
        self.window.show()

    def on_any_event(self, event, *_):
        if event.type == Gdk.EventType.CONFIGURE and not self.chip:
            # The desktop has accepted the window, so it may be drawn on from now
            try:
                self.chip = Chip(self.display, self.window, self.size, self.next_frame)
            except (RuntimeError, OSError) as problem:
                tell(problem)
                self.leave(NO_CHIP)
                return
            if STATS:
                print("renderer:", self.chip.name, "turn", TURN, flush=True)
            self.redraw()
        else:
            self.on_event(event)

    def free(self, picture):
        if self.chip:
            self.chip.free(picture)

    def prepare(self, photo):
        if self.chip and photo.effect != "crossfade":
            try:
                self.effect = self.chip.prepare(photo.effect, self.photo.picture, photo.picture)
                return photo.effect
            except (RuntimeError, ValueError, OSError) as problem:
                tell(f"{photo.effect}: {problem}")
        return "crossfade"

    def begin(self):
        # Also ends when the desktop asks for no pictures, as behind another window
        GLib.timeout_add(round(TRANSITION * 1000) + 500, self.overdue, self.coming)
        self.redraw()

    def overdue(self, photo):
        if self.started and self.coming is photo:
            self.finish()
            self.redraw()
        return False

    def clean(self, old):
        if self.effect:
            self.chip.drop(self.effect)
            self.effect = None

    def unstick(self):
        """The desktop's request can get lost, for example while windows change."""
        if self.waiting and (self.again or self.started):
            self.redraw()
        return True

    def next_frame(self):
        self.waiting = 0
        if self.started or self.again:
            self.redraw()

    def redraw(self):
        if not self.chip or time.monotonic() - self.waiting < 1:
            self.again = True       # drawn when the desktop asks for the next picture
            return
        if self.waiting and STATS:
            print("the desktop did not ask for a picture, going on", flush=True)
        self.again = False
        chip, now, done = self.chip, time.monotonic(), 1
        chip.gl.glClear(0x4000)         # nothing of the last picture has to be kept
        if self.started and self.progress(now) >= 1:
            self.finish()
        if self.started:
            self.frames.append(now)
            done = self.progress(now)
            if self.effect:
                chip.draw_transition(self.effect, self.photo.picture, self.coming.picture, done)
            else:
                done = done * done * (3 - 2 * done)     # gentle start and end
                chip.draw(self.photo.picture, light=done, second=self.coming.picture)
        else:
            chip.draw(self.photo.picture)
        for label, visible in self.labels(done):
            self.put("date", label, visible)
        for name, picture in self.widgets.items():
            self.put(name, picture)
        self.waiting = time.monotonic()
        chip.request()
        chip.show()

    def put(self, name, picture, visible=1):
        if picture and visible > 0:
            x, y = self.place(name, picture)
            self.chip.draw(picture, x=x, y=y, light=visible, blend=True)
