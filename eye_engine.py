#!/usr/bin/env python3
"""Ray-cast ASCII eyes, with GTK, pygame, and offline rendering entry points."""

import argparse
from dataclasses import dataclass, field
import fcntl
import json
import math
import os
from pathlib import Path
import selectors
import shutil
import signal
import socket
import stat
import subprocess
import time

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy.ndimage import gaussian_filter

from dojutsu import EYES, PACKS, pattern, stroke


SATURATION = 1.38
BRIGHTNESS = 1.35
WINDOW_NAME = "DojutsuLiveWallpaper"
RAMPS = (" .:`-~=+*x#%"," .,:-+coOQ%#@", " .:;!|/t+%@",
         " .':-=+ivxX*O#%@", " .'`-/|X#@")
SHOWCASE = ("tomoe3", "ms_itachi", "rinnegan", "tenseigan", "jogan", "kokugan")
SHOT_SECONDS = 4.0
RUNTIME = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
SOCKET = RUNTIME / "dojutsu_wallpaper.sock"


def load_font(size):
    path = Path(__file__).with_name("fonts") / "DejaVuSansMono-Bold.ttf"
    if not path.is_file():
        path = "DejaVuSansMono-Bold.ttf"
    try:
        return ImageFont.truetype(str(path), size)
    except OSError as exc:
        raise RuntimeError("Install fonts-dejavu-core or place DejaVuSansMono-Bold.ttf in fonts/.") from exc


def glyph_atlas(width, height):
    font = load_font(max(1, min(height * 3, round(width * 3 / .602))))
    atlas = np.zeros((len(RAMPS), 256, height, width), dtype=np.uint16)
    for material, ramp in enumerate(RAMPS):
        masks = []
        for char in ramp:
            image = Image.new("L", (width * 3, height * 3))
            ImageDraw.Draw(image).text((width * 1.5, height * 1.52), char, font=font,
                                       fill=255, anchor="mm")
            masks.append(np.asarray(image.resize((width, height), Image.Resampling.LANCZOS)))
        levels = np.arange(256) * (len(masks) - 1) // 255
        atlas[material] = np.asarray(masks)[levels]
    return atlas


def vein_texture():
    """Draw tapering, branching vessel paths on the front of the eyeball."""
    size = 512
    image = Image.new("L", (size, size))
    pen = ImageDraw.Draw(image)
    rng = np.random.default_rng(74013)

    def vessel(angle, radius, length, width, tangent, depth):
        turns = 13
        phase = rng.uniform(0, 2 * np.pi)
        vertices = []
        for u in np.linspace(0, 1, turns):
            r = radius - length * u
            a = angle + tangent * u + .065 * math.sin(11 * u + phase) * u
            vertices.append(((.5 + .465 * r * math.cos(a)) * size,
                             (.5 + .465 * r * math.sin(a)) * size, a, r))
        for i, (first, second) in enumerate(zip(vertices, vertices[1:])):
            taper = 1 - i / turns
            pen.line([first[:2], second[:2]], fill=int(85 + 170 * taper), width=max(1, round(width * taper)))
        if depth:
            for index, side in ((4, -1), (7, 1)):
                _, _, a, r = vertices[index]
                vessel(a, r, length * .53, width * .59, side * rng.uniform(.14, .35), depth - 1)

    for angle in np.linspace(0, 2 * np.pi, 23, endpoint=False):
        vessel(angle + rng.uniform(-.07, .07), rng.uniform(.94, 1.09),
               rng.uniform(.28, .56), rng.uniform(3, 5.3), rng.uniform(-.13, .13), 2)
    return gaussian_filter(np.asarray(image, dtype=np.float32) / 255, .85)


@dataclass
class Scene:
    pack: tuple[str, ...]
    cursor: tuple[float, float] = (0., 0.)
    gaze: tuple[float, float] = (0., 0.)
    index: int = 0
    switched: float = 0.
    clicked: float = -10.
    impact: tuple[int, int] = (0, 0)
    blink: float = -10.
    tears: bool = False
    quitting: bool = False

    @property
    def key(self):
        return self.pack[self.index]

    def follow(self, dt):
        alpha = -math.expm1(-18 * min(max(dt, 0), .2))
        self.gaze = tuple(a + (b - a) * alpha for a, b in zip(self.gaze, self.cursor))

    def command(self, command, now, position=None):
        if command in {"next", "prev"}:
            self.index = (self.index + (1 if command == "next" else -1)) % len(self.pack)
            self.switched = self.clicked = now
            self.impact = position if position is not None else (0, 0)
        elif command == "blink":
            self.blink = now
        elif command == "toggle_tears":
            self.tears = not self.tears
        elif command == "quit":
            self.quitting = True


class Renderer:
    def __init__(self, width, height, cell, bloom=True):
        self.width, self.height = width, height
        self.cw, self.ch = cell
        self.bloom = bloom
        self.frame = np.zeros((height, width, 3), dtype=np.uint8)
        self.patches = []
        self.active = None
        self.atlas = glyph_atlas(*cell)
        self.hud_font = load_font(max(10, round(height * .020)))
        self.hud = {}
        self.veins = vein_texture()
        self.scale = min(width * .347, height * .64)
        self.cx, self.cy = width * .5, height * .464
        self.c0 = max(0, int((self.cx - 1.09 * self.scale) // self.cw))
        self.c1 = min(width // self.cw, math.ceil((self.cx + 1.09 * self.scale) / self.cw))
        self.r0 = max(0, int((self.cy - .59 * self.scale) // self.ch))
        self.r1 = min(height // self.ch, math.ceil((self.cy + .77 * self.scale) / self.ch))
        xs = ((np.arange(self.c0, self.c1, dtype=np.float32) + .5) * self.cw - self.cx) / self.scale
        ys = ((np.arange(self.r0, self.r1, dtype=np.float32) + .5) * self.ch - self.cy) / self.scale
        self.x, self.y = np.meshgrid(xs, ys)
        self.z = np.sqrt(np.maximum(0, 1 - self.x ** 2 - self.y ** 2))
        self.arch = np.maximum(0, 1 - (abs(xs) / .94) ** 1.8) ** .74
        self.seam = .051 * xs - .033 * np.cos(xs * 3.0)
        self.work = np.empty((self.r1 - self.r0, self.ch, self.c1 - self.c0, self.cw, 3), dtype=np.uint16)
        self.skin_texture = .86 + .09 * np.sin(self.x * 85 + self.y * 41) * np.sin(self.y * 59) + .05 * np.cos(self.x * 152 - self.y * 77)

    def pointer(self, x, y):
        return float(np.clip((x - self.cx) / (self.width * .5), -1, 1)), float(np.clip((y - self.cy) / (self.height * .5), -1, 1))

    def eyelid(self, now, blink, pitch):
        beat = (now + 1.0) % 6.7
        age = min(now - blink, beat)
        close = max(0., math.sin(math.pi * age / .27)) ** 1.35 if 0 <= age <= .27 else 0.
        opening = 1 - .97 * close
        seam = self.seam + .095 * pitch
        upper = seam - self.arch * (.317 * opening - .036 * close)
        lower = seam + self.arch * (.224 * opening + .036 * close)
        return upper, lower

    def lashes(self, upper, lower):
        rows, cols = self.x.shape
        mask = Image.new("L", (cols * 3, rows * 3))
        draw = ImageDraw.Draw(mask)
        step_y = self.scale / self.ch
        y0 = self.y[0, 0]
        for edge, count, direction in ((upper, 34, -1), (lower, 23, 1)):
            roots = np.linspace(cols * .09, cols * .91, count)
            for i, root in enumerate(roots):
                x = float(np.interp(root, np.arange(cols), self.x[0]))
                y = (np.interp(root, np.arange(cols), edge) - y0) * step_y
                flick = math.sin(i * 2.399) * .12 + x
                length = (.044 + .058 * (1 - abs(x - .26))) * step_y
                if direction == 1:
                    length *= .58
                spread = 2.6 if direction == -1 else 1.25
                anchor = (root * 3, y * 3)
                mid = ((root + spread * flick) * 3, (y + direction * length * .48) * 3)
                end = ((root + 3.2 * spread * flick) * 3, (y + direction * length) * 3)
                draw.line((anchor, mid, end), fill=224, width=2 if direction == -1 else 1)
        return np.asarray(mask.resize((cols, rows), Image.Resampling.LANCZOS), dtype=np.float32) / 255

    def lighting(self, scene, now):
        eye = EYES[scene.key]
        x, y, z = self.x, self.y, self.z
        gx, gy = scene.gaze
        yaw = gx * .48 + .009 * math.sin(now * 6.8) + .004 * math.sin(now * 19.2)
        pitch = gy * .27 + .006 * math.sin(now * 8.6)
        cy, sy = math.cos(yaw), math.sin(yaw)
        cp, sp = math.cos(pitch), math.sin(pitch)
        # Orthographic rays hit the front hemisphere. Rotate the intersection
        # into eye space, then bend the iris sampling coordinates at the cornea.
        local_x = cy * x - sy * z
        forward = sy * x + cy * z
        local_y = cp * y - sp * forward
        local_z = sp * y + cp * forward
        cornea = 1 + .115 * np.maximum(local_z, 0) ** 5
        ix, iy = local_x * cornea, local_y * cornea
        iris_radius = np.hypot(ix, iy) / .465
        theta = np.arctan2(iy, ix)
        upper, lower = self.eyelid(now, scene.blink, pitch)
        aperture = (y >= upper) & (y <= lower) & (self.arch > 0)
        lid_gap = np.minimum(y - upper, lower - y)
        sclera_shade = np.clip((.15 + .82 * z) * (.46 + 3.25 * np.maximum(lid_gap, 0)), .05, 1)
        shell = (.13, .20, .31) if scene.key == "jogan" else (.88, .79, .74)
        rgb = sclera_shade[..., None] * np.asarray(shell, dtype=np.float32)

        ty = np.clip(((.5 + .465 * local_y) * 511).astype(np.intp), 0, 511)
        tx = np.clip(((.5 + .465 * local_x) * 511).astype(np.intp), 0, 511)
        vein_strength = {"base": .95, "sharingan": .95, "mangekyo": .95,
                         "rinnegan": .25, "otsutsuki": 0., "kekkei": .60}[eye.family]
        veins = self.veins[ty, tx] * vein_strength
        rgb = rgb * (1 - veins[..., None] * .76) + veins[..., None] * np.array([.44, .012, .033], dtype=np.float32)
        material = np.where(veins > .19, 2, 1).astype(np.uint8)

        iris = iris_radius < 1.0
        base_color = np.asarray(eye.color, dtype=np.float32)
        angular_fiber = np.sin(theta * 47 + 4 * iris_radius + 2 * np.sin(theta * 13))
        fine_fiber = np.cos(theta * 109 - 11 * iris_radius)
        collarette = stroke(iris_radius - .40 - .038 * np.cos(theta * 19), .022, .065)
        radial = .53 + .15 * angular_fiber + .10 * fine_fiber + .29 * collarette
        radial += .17 * np.clip(.5 + 2 * iy, 0, 1)
        ink, accent = pattern(eye, iris_radius, theta - .12 * math.sin(now * .92))
        limbus = 1 - .83 * np.clip((iris_radius - .87) / .13, 0, 1)
        energy = (radial * (1 - .96 * ink) + accent * .43) * limbus
        rgb[iris] = (energy[..., None] * base_color)[iris]
        material[iris] = 3
        pulse = .022 * math.cos(now * 3.2) - .04 * (1 - min(1., math.hypot(gx, gy)))
        pupil = iris_radius < max(0., eye.pupil + pulse + .03 * math.exp(-max(0., now - scene.clicked) * 4))
        rgb[pupil] *= .04

        softbox = np.exp(-(((x + .19 + .12 * gx) / .074) ** 2 + ((y + .15) / .045) ** 2))
        glint = np.exp(-(((x - .16) / .038) ** 2 + ((y - .108) / .023) ** 2))
        sheen = (.82 * softbox + .40 * glint) * (.55 + .45 * (1 - ink * iris))
        rgb += sheen[..., None] * np.array([1., .88, .79], dtype=np.float32)

        fold = stroke(y - upper + .088 * self.arch, .018, .056)
        bag = stroke(y - lower - .081 * self.arch, .021, .054)
        socket = np.maximum(0, 1 - (x / 1.05) ** 2 - ((y + .009) / .51) ** 2) ** 1.75
        skin = (.12 * socket + .24 * fold * self.arch + .102 * bag * self.arch) * self.skin_texture
        skin_rgb = skin[..., None] * np.array([.91, .33, .31], dtype=np.float32)
        rgb[~aperture] = skin_rgb[~aperture]
        material[~aperture] = 0
        edge = stroke(y - upper, .009, .025) * self.arch
        wet = stroke(y - lower, .010, .019) * self.arch
        rgb *= 1 - (edge * .88)[..., None]
        rgb += wet[..., None] * np.array([.49, .17, .16], dtype=np.float32)
        lashes = self.lashes(upper, lower)
        mask = (lashes > .08) | (edge > .25)
        rgb[mask] = rgb[mask] * (1 - lashes[mask, None] * .54) + lashes[mask, None] * np.array([.29, .075, .085], dtype=np.float32)
        material[mask] = 4

        if scene.tears:
            for start, speed in ((-.56, .55), (-.38, .43), (.63, .48)):
                distance = y - float(np.interp(start, self.x[0], lower))
                head = ((now * speed - start) % .64) + .12
                path = start + .035 * np.sin(distance * 9 + start)
                width = .016 + .011 * np.exp(-((distance - head) / .052) ** 2)
                stream = stroke(x - path, width, .012) * (distance > 0) * (distance < head)
                rgb = rgb * (1 - stream[..., None] * .73) + stream[..., None] * np.array([.68, .013, .043], dtype=np.float32)
                material[stream > .24] = 2

        return rgb, material

    def render(self, scene, now):
        for x0, y0, x1, y1 in self.patches:
            self.frame[y0:y1, x0:x1] = 0
        self.patches.clear()
        rgb, material = self.lighting(scene, now)
        gray = rgb @ np.array([.25, .60, .15], dtype=np.float32)
        color = np.clip((gray[..., None] + SATURATION * (rgb - gray[..., None])) * BRIGHTNESS, 0, 1)
        color = color * color * (3 - 2 * color)
        intensity = np.clip((color.max(axis=-1) - .012) * 1.014, 0, 1)
        # Clip the expensive pixel work to lit rows, with a margin for bloom.
        lit_rows = np.flatnonzero(np.any(intensity > .012, axis=1))
        first, last = (max(0, lit_rows[0] - 7), min(len(color), lit_rows[-1] + 8)) if lit_rows.size else (0, 0)
        if self.active is not None and self.active != (first, last):
            old_first, old_last = self.active
            self.frame[(self.r0 + old_first) * self.ch:(self.r0 + old_last) * self.ch,
                       self.c0 * self.cw:self.c1 * self.cw] = 0
        self.active = (first, last)
        if first < last:
            self.raster(color[first:last], intensity[first:last], material[first:last], first)
        self.overlays(scene, now)
        return self.frame

    def raster(self, color, intensity, material, first):
        rows, cols = material.shape
        glyphs = self.atlas[material, (np.sqrt(intensity) * 255).astype(np.uint8)]
        rgb8 = (color * 255).astype(np.uint16)
        x0, x1 = self.c0 * self.cw, self.c1 * self.cw
        y0 = (self.r0 + first) * self.ch
        patch = self.frame[y0:y0 + rows * self.ch, x0:x1]
        product = self.work[:rows]
        np.multiply(glyphs.transpose(0, 2, 1, 3)[..., None], rgb8[:, None, :, None, :], out=product)
        pixels = product.reshape(patch.shape)
        np.right_shift(pixels, 8, out=patch, casting="unsafe")
        if self.bloom:
            grid = (color * (intensity ** 2)[..., None] * 77).astype(np.uint8)
            reduced = Image.fromarray(grid).resize((max(1, cols // 2), max(1, rows // 2)), Image.Resampling.BILINEAR)
            blurred = gaussian_filter(np.asarray(reduced), (1.1, 1.1, 0))
            half = Image.fromarray(blurred).resize((patch.shape[1] // 2, patch.shape[0] // 2), Image.Resampling.BILINEAR)
            halo = np.asarray(half.resize((patch.shape[1], patch.shape[0]), Image.Resampling.NEAREST))
            np.add(patch, halo, out=pixels, dtype=np.uint16)
            np.minimum(pixels, 255, out=pixels)
            patch[:] = pixels

    def blend(self, image, left, top):
        x0, y0 = max(0, left), max(0, top)
        x1, y1 = min(self.width, left + image.width), min(self.height, top + image.height)
        if x1 <= x0 or y1 <= y0:
            return
        source = np.asarray(image, dtype=np.uint16)[y0 - top:y1 - top, x0 - left:x1 - left]
        alpha = source[..., 3:]
        target = self.frame[y0:y1, x0:x1]
        target[:] = (target * (255 - alpha) + source[..., :3] * alpha + 127) // 255
        self.patches.append((x0, y0, x1, y1))

    def overlays(self, scene, now):
        since_click = now - scene.clicked
        if 0 <= since_click < .64 and scene.impact != (0, 0):
            progress = since_click / .64
            radius = max(3, round(self.scale * (.035 + .24 * progress)))
            image = Image.new("RGBA", (2 * radius + 7, 2 * radius + 7))
            pen = ImageDraw.Draw(image)
            tint = tuple(round(90 + channel * 165) for channel in EYES[scene.key].color)
            for inset in (2, max(4, radius // 6)):
                side = image.width - 1 - inset
                if side > inset:
                    pen.ellipse((inset, inset, side, side), outline=(*tint, int(149 * (1 - progress))), width=2)
            self.blend(image, scene.impact[0] - image.width // 2, scene.impact[1] - image.height // 2)
        age = now - scene.switched
        if age < 2.4:
            if scene.key not in self.hud:
                title = f"[ {EYES[scene.key].name.upper()} ]"
                _, y0, width, y1 = self.hud_font.getbbox(title)
                label = Image.new("L", (width + 4, y1 - y0 + 4))
                ImageDraw.Draw(label).text((2, 2 - y0), title, font=self.hud_font, fill=255)
                self.hud[scene.key] = label
            mask = self.hud[scene.key]
            fade = min(1., (2.4 - age) / .82)
            accent = tuple(round(104 + channel * 151) for channel in EYES[scene.key].color)
            label = Image.new("RGBA", mask.size, accent)
            label.putalpha(mask.point(lambda alpha: int(alpha * fade)))
            self.blend(label, max(12, round(self.width * .030)), self.height - label.height - round(self.height * .054))


class InputBridge:
    """Poll bounded, newline-delimited JSON streams in the GTK main loop."""

    def __init__(self, path):
        self.path = path
        self.lock = path.with_suffix(".lock").open("a")
        self.selector = selectors.DefaultSelector()
        self.owner = False
        try:
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            self.selector.close()
            self.lock.close()
            raise RuntimeError("A Dojutsu wallpaper is already running.") from exc

        try:
            if path.exists():
                if not stat.S_ISSOCK(path.lstat().st_mode):
                    raise RuntimeError(f"Refusing to replace a non-socket file: {path}")
                path.unlink()
            self.server = socket.socket(socket.AF_UNIX)
            self.server.bind(str(path))
            self.owner = True
            path.chmod(0o600)
            self.server.listen(8)
            self.server.setblocking(False)
            self.selector.register(self.server, selectors.EVENT_READ)
        except BaseException:
            self.close()
            raise

    def disconnect(self, peer):
        self.selector.unregister(peer)
        peer.close()

    def poll(self):
        for key, _ in self.selector.select(timeout=0):
            peer = key.fileobj
            if peer is self.server:
                conn, _ = self.server.accept()
                if len(self.selector.get_map()) >= 9:
                    conn.close()
                else:
                    conn.setblocking(False)
                    self.selector.register(conn, selectors.EVENT_READ, bytearray())
                continue
            try:
                chunk = peer.recv(4096)
            except BlockingIOError:
                continue
            except ConnectionError:
                chunk = b""
            if not chunk:
                self.disconnect(peer)
                continue
            pending = key.data
            pending.extend(chunk)
            while (end := pending.find(b"\n")) >= 0:
                line = bytes(pending[:end])
                del pending[:end + 1]
                try:
                    message = json.loads(line)
                except (ValueError, RecursionError):
                    continue
                if isinstance(message, dict):
                    yield message
            if len(pending) > 4096:
                self.disconnect(peer)

    def close(self):
        for key in list(self.selector.get_map().values()):
            self.disconnect(key.fileobj)
        if hasattr(self, "server"):
            self.server.close()
        self.selector.close()
        if self.owner:
            self.path.unlink(missing_ok=True)
        self.lock.close()


BUTTONS = {1: "next", 2: "blink", 3: "prev"}


def receive(message, scene, renderer, origin, now):
    kind = message.get("type")
    if kind == "cmd":
        command = message.get("cmd")
        if isinstance(command, str):
            scene.command(command, now)
        return
    if kind not in {"move", "click"}:
        return
    x, y = message.get("x"), message.get("y")
    if type(x) not in (int, float) or type(y) not in (int, float):
        return
    if abs(x) > 1e7 or abs(y) > 1e7 or not math.isfinite(x) or not math.isfinite(y):
        return
    x, y = x - origin[0], y - origin[1]
    scene.cursor = renderer.pointer(x, y)
    button = message.get("button")
    if kind == "click" and type(button) is int:
        scene.command(BUTTONS.get(button), now, (round(x), round(y)))


def stop_wallpaper():
    try:
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(1)
            client.connect(str(SOCKET))
            client.sendall(b'{"type":"cmd","cmd":"quit"}\n')
    except FileNotFoundError:
        return
    except ConnectionRefusedError:
        stale = True
    else:
        stale = False
    deadline = time.monotonic() + 5
    with SOCKET.with_suffix(".lock").open("a") as lock:
        while time.monotonic() < deadline:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                time.sleep(.05)
            else:
                if stale and SOCKET.is_socket():
                    SOCKET.unlink(missing_ok=True)
                return
    raise RuntimeError("The previous wallpaper did not shut down within five seconds.")


def run_wallpaper(args, scene):
    import gi

    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    from gi.repository import Gdk, GdkPixbuf, GLib, Gtk
    try:
        from gi.repository import GLibUnix
    except ImportError:
        add_signal = GLib.unix_signal_add
    else:
        add_signal = GLibUnix.signal_add

    display = Gdk.Display.get_default()
    if display is None:
        raise RuntimeError("Wallpaper mode needs a running graphical session.")
    monitor = display.get_primary_monitor() or display.get_monitor(0)
    rect = monitor.get_geometry()
    renderer = Renderer(rect.width, rect.height, args.cell_size, not args.no_bloom)
    bridge = InputBridge(SOCKET)
    window = Gtk.Window(title=WINDOW_NAME)
    window.set_decorated(False)
    window.set_resizable(False)
    window.set_accept_focus(False)
    window.set_skip_taskbar_hint(True)
    window.set_skip_pager_hint(True)
    window.set_keep_below(True)
    window.stick()
    window.set_type_hint(Gdk.WindowTypeHint.DESKTOP)
    window.set_default_size(rect.width, rect.height)
    window.move(rect.x, rect.y)
    window.connect("delete-event", lambda *_: True)
    image = Gtk.Image()
    window.add(image)
    started = previous = time.monotonic()

    def tick():
        nonlocal previous
        current = time.monotonic()
        now = current - started
        for message in bridge.poll():
            receive(message, scene, renderer, (rect.x, rect.y), now)
        if scene.quitting:
            Gtk.main_quit()
            return GLib.SOURCE_REMOVE
        scene.follow(current - previous)
        previous = current
        frame = renderer.render(scene, now)
        pixels = GLib.Bytes.new(frame.tobytes())
        image.set_from_pixbuf(GdkPixbuf.Pixbuf.new_from_bytes(
            pixels, GdkPixbuf.Colorspace.RGB, False, 8, rect.width, rect.height, rect.width * 3))
        return GLib.SOURCE_CONTINUE

    def request_quit():
        scene.quitting = True
        return GLib.SOURCE_REMOVE

    try:
        for sig in (signal.SIGINT, signal.SIGTERM):
            add_signal(GLib.PRIORITY_DEFAULT, sig, request_quit)
        window.show_all()
        GLib.timeout_add(max(1, round(1000 / args.fps)), tick)
        Gtk.main()
    finally:
        bridge.close()
        window.destroy()


def run_live(args, scene):
    import pygame

    pygame.display.init()
    try:
        width, height = args.size
        desktop_w, desktop_h = pygame.display.get_desktop_sizes()[0]
        scale = min(1.0, desktop_w * .88 / width, desktop_h * .85 / height)
        screen = pygame.display.set_mode((round(width * scale), round(height * scale)), pygame.RESIZABLE)
        pygame.display.set_caption("ASCII Wallpaper — All Dojutsu")
        renderer = Renderer(width, height, args.cell_size, not args.no_bloom)
        clock = pygame.time.Clock()
        keys = {
            pygame.K_SPACE: "next", pygame.K_RIGHT: "next",
            pygame.K_BACKSPACE: "prev", pygame.K_LEFT: "prev",
            pygame.K_b: "blink", pygame.K_t: "toggle_tears",
            pygame.K_ESCAPE: "quit", pygame.K_q: "quit",
        }
        start = time.monotonic()
        while not scene.quitting:
            now = time.monotonic() - start
            view_w, view_h = screen.get_size()

            def position(point):
                return round(point[0] * width / view_w), round(point[1] * height / view_h)

            pointer = position(pygame.mouse.get_pos())
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    scene.command("quit", now)
                elif event.type == pygame.KEYDOWN:
                    scene.command(keys.get(event.key), now, pointer)
                elif event.type == pygame.MOUSEBUTTONDOWN:
                    scene.command(BUTTONS.get(event.button), now, position(event.pos))
            if scene.quitting:
                break
            scene.cursor = renderer.pointer(*pointer)
            scene.follow(clock.get_time() / 1000)
            frame = renderer.render(scene, now)
            surface = pygame.image.frombuffer(frame, (width, height), "RGB")
            if (view_w, view_h) != (width, height):
                surface = pygame.transform.smoothscale(surface, (view_w, view_h))
            screen.blit(surface, (0, 0))
            pygame.display.flip()
            clock.tick(args.fps)
    finally:
        pygame.display.quit()


def showcase_scene(scene, moment):
    shot = int(moment // SHOT_SECONDS) % len(scene.pack)
    if scene.index != shot:
        scene.index = shot
        scene.switched = math.floor(moment / SHOT_SECONDS) * SHOT_SECONDS
    scene.gaze = (.22 * math.sin(.82 * moment + .22), .13 * math.sin(.54 * moment + .60))


def run_offline(args, scene):
    width, height = args.size
    renderer = Renderer(width, height, args.cell_size, not args.no_bloom)
    if args.preview:
        for moment in args.preview:
            showcase_scene(scene, moment)
            scene.switched = math.floor(moment / SHOT_SECONDS) * SHOT_SECONDS
            filename = Path(f"preview_{scene.key}_{moment:g}s.png")
            Image.fromarray(renderer.render(scene, moment)).save(filename, optimize=True)
            print(filename)
        return

    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        raise RuntimeError("Install FFmpeg to export H.264 video.")
    command = [
        ffmpeg, "-hide_banner", "-loglevel", "error", "-f", "rawvideo", "-pixel_format", "rgb24",
        "-video_size", f"{width}x{height}", "-framerate", str(args.fps), "-i", "pipe:0",
        "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2", "-c:v", "libx264", "-preset", "fast",
        "-crf", "18", "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-n", str(args.output),
    ]
    duration = args.duration if args.duration is not None else min(len(scene.pack), 6) * SHOT_SECONDS
    with subprocess.Popen(command, stdin=subprocess.PIPE) as process:
        try:
            for count in range(math.ceil(duration * args.fps)):
                moment = count / args.fps
                showcase_scene(scene, moment)
                process.stdin.write(renderer.render(scene, moment))
        except BrokenPipeError as exc:
            raise RuntimeError("FFmpeg closed the input stream before export finished.") from exc
        finally:
            process.stdin.close()
        if process.wait():
            raise RuntimeError("FFmpeg could not export the video.")
    print(args.output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--wallpaper", action="store_true", help="Start the GTK 3 desktop window")
    modes.add_argument("--live", action="store_true", help="Start an interactive pygame window")
    modes.add_argument("--preview", nargs="+", type=float, metavar="SEC", help="Render one PNG per timestamp")
    modes.add_argument("--video", action="store_true", help="Export a silent H.264 MP4")
    modes.add_argument("--list-eyes", action="store_true", help="List the available patterns")
    modes.add_argument("--stop", action="store_true", help="Ask the wallpaper to shut down")
    parser.add_argument("--pack", choices=PACKS, help="Choose a Dojutsu group")
    parser.add_argument("--start", choices=EYES, metavar="ID", help="Pick the first Dojutsu")
    parser.add_argument("--fps", type=int, default=30, help="Target frame rate")
    parser.add_argument("--size", nargs=2, type=int, default=(1920, 1080), metavar=("W", "H"),
                        help="Canvas dimensions for local window, previews, and video")
    parser.add_argument("--cell-size", nargs=2, type=int, default=(7, 11), metavar=("W", "H"),
                        help="ASCII glyph width and height")
    parser.add_argument("--no-bloom", action="store_true", help="Disable the optical bloom pass")
    parser.add_argument("--duration", type=float, help="Video length in seconds")
    parser.add_argument("--output", type=Path, default=Path("dojutsu_showcase.mp4"), help="Video filename")
    args = parser.parse_args()
    if args.list_eyes:
        for key, eye in EYES.items():
            print(f"{key:17} {eye.name}")
        return
    if args.stop:
        stop_wallpaper()
        return
    if not 1 <= args.fps <= 240:
        parser.error("--fps must be between 1 and 240")
    if any(not 128 <= side <= 8192 for side in args.size):
        parser.error("--size dimensions must be between 128 and 8192 pixels")
    if any(not 2 <= side <= 32 for side in args.cell_size):
        parser.error("--cell-size dimensions must be between 2 and 32 pixels")
    if args.preview and any(not math.isfinite(t) or t < 0 for t in args.preview):
        parser.error("Preview times must be finite and nonnegative")
    if args.duration is not None and (not math.isfinite(args.duration) or args.duration <= 0):
        parser.error("--duration must be finite and positive")
    interactive = args.live or args.wallpaper
    pack = PACKS[args.pack] if args.pack else (PACKS["all"] if interactive else SHOWCASE)
    if args.start:
        if args.start not in pack:
            if args.pack:
                parser.error(f"{args.start} is not in the {args.pack} pack")
            pack = (args.start, *pack)
        offset = pack.index(args.start)
        pack = pack[offset:] + pack[:offset]
    scene = Scene(pack)
    if args.wallpaper:
        run_wallpaper(args, scene)
    elif args.live:
        run_live(args, scene)
    else:
        run_offline(args, scene)


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, ImportError) as error:
        raise SystemExit(str(error)) from error
