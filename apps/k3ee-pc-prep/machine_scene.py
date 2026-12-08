from __future__ import annotations

import math
import time
import tkinter as tk
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageTk

ART = Path(__file__).with_name("assets")
ANGLES = {"plaza": -145, "badge-arcade": -35, "system": 35, "projects": 145}
TICKS = 24
CUTOUT = "#ff00ff"


def cutout(image: Image.Image) -> Image.Image:
    # A Windows color-keyed window can't blend with the desktop along its outline.
    image.putalpha(image.getchannel("A").point(lambda alpha: 255 if alpha >= 128 else 0))
    return image


def asset(name: str) -> Image.Image:
    with Image.open(ART / f"{name}.webp") as image:
        return image.copy()


@lru_cache(maxsize=15)
def dot_font(size: int):
    try:
        return ImageFont.truetype("malgunbd.ttf", size)
    except OSError:
        return ImageFont.truetype("C:/Windows/Fonts/malgun.ttf", size)


def lcd_image(text: str, color: str, size: tuple[int, int]) -> Image.Image:
    """Rasterize Hangul into a railway-style matrix with an unlit pixel grid."""
    width, height = size
    result = Image.new("RGB", size, "#111310")
    draw = ImageDraw.Draw(result)
    columns, rows = (width - 26) // 2, (height - 13) // 2
    mask = Image.new("L", (columns, rows))
    text_draw = ImageDraw.Draw(mask)
    font = dot_font(17)
    while text_draw.textlength(text, font=font) > columns - 2 and len(text) > 2:
        text = text.rstrip("…")[:-1].rstrip() + "…"
    _, top, _, bottom = text_draw.textbbox((0, 0), text, font=font)
    text_draw.text((0, (rows - (bottom - top)) // 2 - top), text, font=font, fill=255)
    offset = (width - columns * 2) // 2
    y0 = (height - rows * 2) // 2
    for y in range(rows):
        for x in range(columns):
            lit = mask.getpixel((x, y)) > 96
            draw.point((offset + 2 * x, y0 + 2 * y), fill=color if lit else "#292923")
            if lit:
                draw.point((offset + 2 * x + 1, y0 + 2 * y), fill="#514034" if color == "#ffc474" else "#515838")
    draw.line((0, 0, width, 0), fill="#080a09")
    draw.line((0, height - 1, width, height - 1), fill="#52554e")
    return result


class Chamber(tk.Canvas):
    def __init__(self, parent, labels: dict, on_select):
        windows = parent.tk.call("tk", "windowingsystem") == "win32"
        super().__init__(parent, bg=CUTOUT if windows else "#212524", highlightthickness=0, takefocus=True)
        self.on_select = on_select
        self.labels = labels
        self.state = "idle"
        self.visual_state = "idle"
        self.selected = "plaza"
        self.units = 60.0
        self.middle = (0.0, 0.0)
        self.viewport = None
        self.phases = {name: 0.0 for name in ANGLES}
        self.targets = self.phases.copy()
        self.sealed = set()
        self.caption = {name: "" for name in ANGLES}
        self.pellets = {name: [] for name in ANGLES}
        self.core_phase = 0.0
        self.bench = asset("bench").convert("RGBA")
        self.wing = asset("wing").convert("RGBA")
        sheet = asset("core").convert("RGBA")
        fw, fh = sheet.width // 6, sheet.height // 4
        self.frames = [sheet.crop((i % 6 * fw, i // 6 * fh, (i % 6 + 1) * fw, (i // 6 + 1) * fh))
                       for i in range(TICKS)]
        self.wings = {}
        self.timer = None
        self.dirty = True
        self.last = time.monotonic()
        self.bind("<Configure>", self.rescale)
        self.bind("<Left>", lambda _: self.navigate(-1))
        self.bind("<Right>", lambda _: self.navigate(1))
        self.bind("<Up>", lambda _: self.navigate(-1))
        self.bind("<Down>", lambda _: self.navigate(1))
        for name in ANGLES:
            self.tag_bind(name, "<Button-1>", lambda _, n=name: self.pick(n))
            self.tag_bind(name, "<Enter>", lambda _: self.configure(cursor="hand2"))
            self.tag_bind(name, "<Leave>", lambda _: self.configure(cursor=""))
        self.bind("<Destroy>", self.stop)

    def navigate(self, step: int) -> str:
        options = list(ANGLES)
        self.pick(options[(options.index(self.selected) + step) % len(options)])
        return "break"

    def pick(self, name: str):
        self.focus_set()
        self.on_select(name)

    def stop(self, _):
        if self.timer is not None:
            self.after_cancel(self.timer)
            self.timer = None

    def set_state(self, *, state: str, sealed: set[str], selected: str, captions: dict[str, str]):
        self.state, self.sealed, self.selected = state, sealed, selected
        self.caption.update(captions)
        self.targets = {name: float(state == "working" or name in sealed) for name in ANGLES}
        self.dirty = True

    def insert(self, name: str, count: int = 1):
        now = time.monotonic()
        scheduled = self.pellets[name]
        start = max(now, scheduled[-1] + .13 if scheduled else now)
        scheduled.extend(start + i * .13 for i in range(count))
        self.dirty = True

    def rescale(self, event):
        width, height = event.width, event.height
        if self.viewport == (width, height):
            return
        self.viewport = width, height
        self.units = min(width / 8.26, height / 6.05)
        self.middle = (width / 2, height / 2 - self.units * .12)
        bw = max(2, round(10.25 * self.units))
        bh = max(2, round(bw * self.bench.height / self.bench.width))
        self.bench_photo = ImageTk.PhotoImage(cutout(self.bench.resize((bw, bh), Image.Resampling.LANCZOS)))
        size = max(2, round(self.units * 2.75))
        self.core_photos = [ImageTk.PhotoImage(frame.resize((size, size), Image.Resampling.LANCZOS))
                            for frame in self.frames]
        self.glows = {color: self.make_glow(size, rgb, power) for color, rgb, power in
                      (("ready", (82, 184, 196), 1.0), ("working", (118, 208, 221), 1.65),
                       ("done", (138, 183, 105), .79))}
        self.wings.clear()
        self.plates = {}
        self.dirty = True
        if self.timer is None:
            self.animate()

    def make_glow(self, size: int, rgb, power: float):
        glows = []
        for i in range(4):
            layer = Image.new("RGBA", (size, size))
            draw = ImageDraw.Draw(layer)
            r = size * (.14 + .012 * i + power * .014)
            cx = size / 2
            draw.ellipse((cx - r, cx - r, cx + r, cx + r), fill=(*rgb, round((78 + 18 * i) * power)))
            draw.arc((.155 * size, .155 * size, .845 * size, .845 * size), 18, 342,
                     fill=(*rgb, round((87 + 14 * i) * power)), width=max(1, size // 50))
            glows.append(layer.filter(ImageFilter.GaussianBlur(size / 23)))
        return [ImageTk.PhotoImage(glow) for glow in glows]

    def animated_wing(self, name: str, phase: float):
        frame = min(20, round(phase * 20))
        key = (name, frame)
        if key not in self.wings:
            s = max(2, round(self.units * 3.08))
            stretch = 1 - .77 * (frame / 20) ** 2
            sprite = self.wing.resize((max(2, round(s * stretch)), s), Image.Resampling.LANCZOS)
            sprite = sprite.rotate(-ANGLES[name], resample=Image.Resampling.BICUBIC, expand=True)
            self.wings[key] = ImageTk.PhotoImage(cutout(sprite))
        return self.wings[key]

    def plate(self, angle: float, selected: bool):
        key = angle, selected
        if key not in self.plates:
            width, height = round(self.units * 1.54), round(self.units * .52)
            art = Image.new("RGBA", (max(3, width), max(3, height)))
            draw = ImageDraw.Draw(art)
            draw.rounded_rectangle((0, 0, art.width - 1, art.height - 1), radius=max(1, art.height // 7),
                                   fill="#262925", outline="#cfad78" if selected else "#8d9086", width=2)
            draw.line((art.height // 4, 4, art.width - art.height // 4, 4), fill="#66675d")
            self.plates[key] = ImageTk.PhotoImage(cutout(art.rotate(-angle, resample=Image.Resampling.BICUBIC, expand=True)))
        return self.plates[key]

    def point(self, name: str, distance: float, side: float = 0):
        r = math.radians(ANGLES[name])
        x, y = self.middle
        return x + self.units * (math.cos(r) * distance - math.sin(r) * side), y + self.units * (math.sin(r) * distance + math.cos(r) * side)

    def capsule(self, name: str, progress: float):
        pos = self.point(name, 4.65 - 1.32 * progress)
        x, y = pos
        t = self.units / 65
        self.create_rectangle(x - 18*t, y - 11*t, x + 18*t, y + 11*t, fill="#202523", outline="#d0b589")
        self.create_line(x - 13*t, y - 7*t, x + 13*t, y - 7*t, fill="#b3ad99")
        self.create_text(x, y + t, text="CIA", font=("Segoe UI", max(7, int(8*t)), "bold"), fill="#f2d8a5")

    def animate(self):
        now = time.monotonic()
        dt = min(.10, now - self.last)
        self.last = now
        self.visual_state = self.state
        if self.state == "ready" and any(self.phases[name] < .98 for name in self.sealed):
            self.visual_state = "idle"
        speed = {"ready": 11.6, "working": 36.0}.get(self.visual_state, 0)
        self.core_phase = (self.core_phase + speed * dt) % TICKS
        moving = speed > 0
        for name in ANGLES:
            live = [start for start in self.pellets[name] if now - start < .68]
            self.pellets[name] = live
            goal = self.targets[name] if not live or self.state == "working" else self.phases[name]
            delta = goal - self.phases[name]
            if live or abs(delta) > .002:
                moving = True
            self.phases[name] += math.copysign(min(abs(delta), dt * (1.7 if goal else 2.15)), delta)
        if moving or self.dirty:
            self.draw(now)
            self.dirty = False
        self.timer = self.after(30 if moving else 105, self.animate)

    def draw(self, now: float):
        self.delete("all")
        self.create_image(self.winfo_width() / 2, self.winfo_height() / 2, image=self.bench_photo)
        for name in ANGLES:
            phase = self.phases[name]
            eased = phase ** 2 * (3 - 2 * phase)
            self.create_image(*self.point(name, 3.09 - 1.75 * eased), image=self.animated_wing(name, eased), tags=(name,))
        core_x, core_y = self.middle
        core_y += self.units * .18
        self.create_image(core_x, core_y, image=self.core_photos[int(self.core_phase)])
        if self.visual_state in self.glows:
            i = int((math.sin(now * (11 if self.visual_state == "working" else 4)) + 1) * 1.99)
            self.create_image(core_x, core_y, image=self.glows[self.visual_state][i])
        for name, scheduled in self.pellets.items():
            for start in scheduled:
                elapsed = now - start
                if 0 <= elapsed < .58:
                    self.capsule(name, min(1, elapsed / .58))
        for name, direction in ANGLES.items():
            x, y = self.point(name, 3.68)
            scale = max(.40, self.units / 90)
            tilt = direction if abs(direction) < 90 else direction - math.copysign(180, direction)
            angle = math.radians(tilt)
            x_offset, y_offset = -math.sin(angle), math.cos(angle)
            selected = self.selected == name
            self.create_image(x, y, image=self.plate(tilt, selected), tags=(name,))
            packed = name in self.sealed
            lamp = "#c6d58d" if packed else "#d49b57" if selected else "#929b87"
            self.create_text(x - 8 * scale * x_offset, y - 8 * scale * y_offset, text=self.labels[name], angle=-tilt,
                             font=("맑은 고딕", max(6, int(10 * scale)), "bold"), fill="#f5f0e4", tags=(name,))
            self.create_text(x + 9 * scale * x_offset, y + 9 * scale * y_offset, text=self.caption[name], angle=-tilt,
                             font=("맑은 고딕", max(5, int(8 * scale))), fill=lamp, tags=(name,))
