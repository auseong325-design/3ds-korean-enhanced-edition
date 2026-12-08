"""PC preparation console and its independently movable control unit."""
from __future__ import annotations

import ctypes
import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import tkinter as tk
import webbrowser
from ctypes import wintypes
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageTk

from machine_scene import CUTOUT, Chamber, asset, lcd_image
from worker import BUILD, CDN_OPTIONS, ROOT, cdn_selection, feature, identify, paths, shutter_sources, source_requirements

HERE = Path(__file__).resolve().parent
BG, PANEL, RECESS = "#171b19", "#242a26", "#191e1b"
EDGE, LINE = "#404943", "#748077"
INK, MUTED = "#f3eee2", "#b7c2b6"
AMBER, GREEN = "#ecc088", "#c8d995"
FONT = "맑은 고딕"
LABELS = {"plaza": "엇갈림 Mii 광장", "badge-arcade": "배지 뽑기 센터", "system": "닌텐도 CDN", "projects": "별도 설치 프로젝트"}
LINKS = {
    "Nimbus": "https://pretendo.network/docs/install/3ds",
    "NetPass": "https://netpass.cafe/installation.html",
    "BadgeCade": "https://badgecade.com/guide/",
    "SatellaZone": "https://github.com/Aftendo/SatellaZone",
    "Anemone3DS": "https://github.com/astronautlevel2/Anemone3DS/releases",
}


def label(parent, text: str, *, font: int = 10, color: str = INK, bg: str = PANEL, bold: bool = False, **kwargs):
    return tk.Label(parent, text=text, font=(FONT, font, "bold" if bold else "normal"), fg=color, bg=bg,
                    anchor="w", justify="left", **kwargs)


class DropTarget:
    """The shell's file-drop message works without extra Tcl extensions on Windows."""

    def __init__(self, window: tk.Tk, on_paths):
        self.window, self.on_paths = window, on_paths
        self.hwnd = None
        self.proc = None
        if sys.platform != "win32":
            return
        pointer = ctypes.c_size_t
        procedure = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, pointer,
                                       ctypes.c_ssize_t, pointer, pointer)
        self.shell = ctypes.windll.shell32
        self.common = ctypes.windll.comctl32
        self.common.SetWindowSubclass.argtypes = (wintypes.HWND, procedure, pointer, pointer)
        self.common.RemoveWindowSubclass.argtypes = (wintypes.HWND, procedure, pointer)
        self.common.DefSubclassProc.argtypes = (wintypes.HWND, wintypes.UINT, pointer, ctypes.c_ssize_t)
        self.common.DefSubclassProc.restype = ctypes.c_ssize_t
        self.shell.DragAcceptFiles.argtypes = (wintypes.HWND, wintypes.BOOL)
        self.shell.DragQueryFileW.argtypes = (wintypes.HANDLE, wintypes.UINT, wintypes.LPWSTR, wintypes.UINT)
        self.shell.DragQueryFileW.restype = wintypes.UINT
        self.shell.DragFinish.argtypes = (wintypes.HANDLE,)
        hwnd = wintypes.HWND(window.winfo_id())
        self.proc = procedure(self.call)
        if self.common.SetWindowSubclass(hwnd, self.proc, 1, 0):
            self.hwnd = hwnd
            self.shell.DragAcceptFiles(hwnd, True)

    def call(self, hwnd, message, wparam, lparam, _uid, _ref):
        if message != 0x0233:
            return self.common.DefSubclassProc(hwnd, message, wparam, lparam)
        names = []
        try:
            handle = wintypes.HANDLE(wparam)
            for index in range(self.shell.DragQueryFileW(handle, 0xFFFFFFFF, None, 0)):
                size = self.shell.DragQueryFileW(handle, index, None, 0) + 1
                value = ctypes.create_unicode_buffer(size)
                self.shell.DragQueryFileW(handle, index, value, size)
                names.append(value.value)
        finally:
            self.shell.DragFinish(handle)
        self.window.after_idle(lambda: self.on_paths(names))
        return 0

    def stop(self):
        if self.hwnd:
            self.shell.DragAcceptFiles(self.hwnd, False)
            self.common.RemoveWindowSubclass(self.hwnd, self.proc, 1)
            self.hwnd = None


class Remote(tk.Toplevel):
    WIDTH, HEIGHT, EXPANDED = 416, 158, 245
    FRAME_COUNT = 12
    DISPLAY_BG = "#111310"
    DISPLAY_BOUNDS = (24, 29, 392, 91)

    def __init__(self, app):
        super().__init__(app, bg=BG)
        self.app = app
        self.withdraw()
        self.overrideredirect(True)
        self.transient(app)
        self.protocol("WM_DELETE_WINDOW", self.withdraw)
        self.expanded = False
        self.animating = False
        self.compact_y = 0
        self.positioned = False
        self.drag_offset = (0, 0)
        self.frame = 0
        self.frame_heights = [self.HEIGHT + round(self.EXPANDED * step / self.FRAME_COUNT)
                              for step in range(self.FRAME_COUNT + 1)]
        self.housings = self.load_housings()
        self.lcd_photo = None
        self.last_readout = None
        self.hardware = tk.Canvas(self, width=self.WIDTH, height=self.HEIGHT, bg=BG, highlightthickness=0)
        self.hardware.pack(fill="both", expand=True)
        self.housing = self.hardware.create_image(0, 0, anchor="nw", image=self.housings[0])
        self.bezel = self.hardware.create_rectangle(*self.DISPLAY_BOUNDS, outline="#625e4e", fill="#0d100d", width=2,
                                                    tags=("display",))
        self.screen = self.hardware.create_image(27, 33, anchor="nw", tags=("display",))
        self.hardware.tag_bind("display", "<Button-1>", lambda _: self.toggle())
        self.hardware.tag_bind("display", "<Enter>", lambda _: self.hardware.configure(cursor="hand2"))
        self.hardware.tag_bind("display", "<Leave>", lambda _: self.hardware.configure(cursor=""))
        self.hardware.bind("<ButtonPress-1>", self.drag_start)
        self.hardware.bind("<B1-Motion>", self.drag)
        self.hardware.create_text(24, 16, anchor="w", text="조작 리모컨", fill="#ddd6c5", font=(FONT, 9, "bold"))
        self.chevron = self.hardware.create_text(378, 61, text="⌃", fill=AMBER, font=("Segoe UI", 14, "bold"), tags=("display",))
        self.detail = tk.Frame(self.hardware, bg=self.DISPLAY_BG)
        self.summary = label(self.detail, "", font=9, bg=self.DISPLAY_BG, color=INK, wraplength=333)
        self.summary.pack(fill="x", padx=9, pady=(9, 6))
        footer = tk.Frame(self.detail, bg=self.DISPLAY_BG)
        footer.pack(side="bottom", fill="x", padx=9, pady=(0, 8))
        ttk.Button(footer, text="종료", style="Small.Remote.TButton", command=app.close).pack(side="left")
        ttk.Button(footer, text="저장 폴더 열기", style="Small.Remote.TButton", command=app.open_output).pack(side="right")
        scroll_frame = tk.Frame(self.detail, bg=RECESS)
        scroll_frame.pack(fill="both", expand=True, padx=9, pady=(0, 8))
        self.log = tk.Text(scroll_frame, font=(FONT, 9), wrap="word", bd=0, bg=RECESS, fg=MUTED,
                           height=4, highlightthickness=0, padx=7, pady=4, state="disabled")
        scroll = ttk.Scrollbar(scroll_frame, command=self.log.yview)
        self.log.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.log.pack(side="left", fill="both", expand=True)
        self.hide_button = ttk.Button(self.hardware, text="×", style="Small.Remote.TButton", width=2, command=self.withdraw)
        self.hardware.create_window(391, 15, window=self.hide_button)
        self.add = ttk.Button(self.hardware, text="파일 넣기", style="Remote.TButton", command=app.pick_files)
        self.destination = ttk.Button(self.hardware, text="저장 위치", style="Remote.TButton", command=app.choose_output)
        self.help = ttk.Button(self.hardware, text="도움말", style="Remote.TButton", command=app.help)
        self.trigger = ttk.Button(self.hardware, text="생성", style="Trigger.TButton", command=app.generate)
        self.controls = [(x, self.hardware.create_window(x, 104, anchor="nw", window=button, width=width, height=35))
                         for x, button, width in ((30, self.add, 93), (128, self.destination, 93),
                                                   (226, self.help, 67), (299, self.trigger, 86))]
        self.bind("<Escape>", lambda _: self.withdraw())

    def load_housings(self):
        atlas = asset("remote-expansion")
        sizes = self.frame_heights[1:]
        if atlas.size != (self.WIDTH, sum(sizes)):
            raise ValueError("리모컨 펼침 텍스처의 크기가 프레임 목록과 다릅니다.")
        compact = asset("remote").convert("RGB").resize((self.WIDTH, self.HEIGHT), Image.Resampling.LANCZOS)
        frames = [ImageTk.PhotoImage(compact, master=self)]
        top = 0
        for height in sizes:
            frames.append(ImageTk.PhotoImage(atlas.crop((0, top, self.WIDTH, top + height)), master=self))
            top += height
        return frames

    def draw_housing(self, frame):
        self.frame = frame
        delta = self.frame_heights[frame] - self.HEIGHT
        self.hardware.itemconfigure(self.housing, image=self.housings[frame])
        left, top, right, bottom = self.DISPLAY_BOUNDS
        self.hardware.coords(self.bezel, left, top, right, bottom + delta)
        for x, control in self.controls:
            self.hardware.coords(control, x, 104 + delta)
        if delta:
            self.detail.place(x=27, y=90, width=362, height=delta - 2)
        else:
            self.detail.place_forget()

    def show(self):
        if not self.positioned:
            self.app.update_idletasks()
            x = min(self.app.winfo_rootx() + self.app.winfo_width() + 10, self.winfo_screenwidth() - self.WIDTH - 8)
            y = max(8, min(self.app.winfo_rooty() + self.app.winfo_height() - self.HEIGHT + 12,
                           self.winfo_screenheight() - self.HEIGHT - 55))
            self.geometry(f"{self.WIDTH}x{self.HEIGHT}+{max(0, x)}+{y}")
            self.positioned = True
        self.deiconify()
        self.lift()

    def toggle(self):
        if self.animating:
            return
        x, y = self.winfo_x(), self.winfo_y()
        first = self.frame
        self.expanded = not self.expanded
        if self.expanded:
            self.compact_y = y
            target_y = max(0, y - self.EXPANDED)
        else:
            target_y = self.compact_y
        last = self.FRAME_COUNT if self.expanded else 0
        direction = 1 if self.expanded else -1
        self.animating = True
        self.hardware.itemconfigure(self.chevron, text="⌄" if self.expanded else "⌃")

        def step(frame):
            portion = abs(self.frame_heights[frame] - self.frame_heights[first]) / self.EXPANDED
            self.geometry(f"{self.WIDTH}x{self.frame_heights[frame]}+{x}+{round(y + (target_y - y) * portion)}")
            self.draw_housing(frame)
            if frame != last:
                pace = 12 + round(16 * (2 * portion - 1) ** 2)
                self.after(pace, step, frame + direction)
            else:
                self.animating = False

        step(first + direction)

    def drag_start(self, event):
        left, top, right, bottom = self.DISPLAY_BOUNDS
        delta = self.frame_heights[self.frame] - self.HEIGHT
        if event.widget == self.hardware and left <= event.x <= right and top <= event.y <= bottom + delta:
            self.drag_offset = None
            return
        self.drag_offset = (event.x_root - self.winfo_x(), event.y_root - self.winfo_y())

    def drag(self, event):
        if self.drag_offset is None or self.animating:
            return
        dx, dy = self.drag_offset
        y = max(0, event.y_root - dy)
        if self.expanded:
            self.compact_y = y + self.EXPANDED
        self.geometry(f"+{max(0, event.x_root - dx)}+{y}")

    def update_readout(self, line, summary, *, ready=False, busy=False, active=False):
        color = "#d5e780" if ready else "#ffc474"
        if self.last_readout != (line, color):
            self.lcd_photo = ImageTk.PhotoImage(lcd_image(line, color, (346, 54)))
            self.hardware.itemconfigure(self.screen, image=self.lcd_photo)
            self.last_readout = line, color
        self.summary.configure(text=summary)
        self.trigger.configure(state="normal" if active else "disabled")
        for widget in (self.add, self.destination):
            widget.configure(state="disabled" if busy else "normal")

    def append(self, text):
        self.log.configure(state="normal")
        self.log.insert("end", text)
        self.log.see("end")
        self.log.configure(state="disabled")


class PrepApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("3DS Korean Enhanced Edition")
        self.overrideredirect(True)
        if self.tk.call("tk", "windowingsystem") == "win32":
            self.configure(bg=CUTOUT)
            self.attributes("-transparentcolor", CUTOUT)
        screen_w, screen_h = self.winfo_screenwidth(), self.winfo_screenheight()
        width = min(840, max(540, screen_w - 465), int((screen_h - 94) * 1.36))
        height = round(width * 6.05 / 8.26)
        self.geometry(f"{width}x{height}+22+52")
        self.styles()
        self.inputs = {task: {} for task in ("plaza", "badge-arcade")}
        self.needs = {task: source_requirements(task) for task in self.inputs}
        self.saved_build = set()
        self.options = {key: tk.BooleanVar(value=False) for key in CDN_OPTIONS}
        self.rollback = tk.BooleanVar(value=False)
        self.badge_shutter = bool(shutter_sources(paths.EXTRACTED))
        self.selected = "plaza"
        self.panel_positioned = False
        self.panel_focus = False
        self.output: Path | None = None
        self.busy = False
        self.events = queue.Queue()
        self.finished: dict[str, bool] = {}
        self.completed = False
        self.result = ""
        self.active_job = ""
        self.notice = ""
        self.has_key = paths.ensure_boot9() is not None
        self.layout()
        self.remote = Remote(self)
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Control-o>", lambda _: self.pick_files())
        self.bind("<Control-r>", lambda _: self.remote.show())
        self.bind("<Alt-F4>", lambda _: self.close())
        self.bind("<F1>", lambda _: self.help())
        self.update_idletasks()
        self.drop = DropTarget(self, self.accept_files)
        self.refresh()
        self.remote.show()
        self.after(80, self.poll)

    def styles(self):
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("TButton", background="#3b453e", foreground=INK, bordercolor="#657467",
                        lightcolor="#505d54", darkcolor="#222a25", font=(FONT, 9, "bold"), padding=(11, 7))
        style.map("TButton", background=[("active", "#4f6053"), ("disabled", "#2d342f")],
                  foreground=[("disabled", "#8d9a8e")])
        style.configure("Small.Remote.TButton", padding=(4, 0), background="#3b3b36", font=("Segoe UI", 10, "bold"))
        style.configure("Remote.TButton", background="#373c37", padding=(6, 4), bordercolor="#817c68")
        style.configure("Trigger.TButton", background="#dfab66", foreground="#171a16", padding=(6, 4),
                        bordercolor="#9b6935", lightcolor="#f1c88f", darkcolor="#372b1d")
        style.map("Trigger.TButton", background=[("disabled", "#3a3d34"), ("active", "#f2c386")],
                  foreground=[("disabled", "#a5a491"), ("!disabled", "#1c1c14")])
        style.configure("TCheckbutton", background=RECESS, foreground=INK, font=(FONT, 9), focuscolor=AMBER)
        style.map("TCheckbutton", background=[("active", RECESS)])
        style.configure("Off.TButton", padding=(5, 2), background="#333b34", foreground=MUTED, font=(FONT, 8, "bold"))
        style.configure("On.TButton", padding=(5, 2), background="#56603a", foreground="#ecf1cf", font=(FONT, 8, "bold"))
        style.configure("Vertical.TScrollbar", background="#465047", troughcolor=RECESS, bordercolor=EDGE,
                        arrowcolor=INK, lightcolor="#5d695c", darkcolor="#273027")

    def layout(self):
        self.chamber = Chamber(self, LABELS, self.select_wing)
        self.chamber.pack(fill="both", expand=True)
        self.bind_drag(self.chamber, self, only_hub=True)
        menu = tk.Menu(self, tearoff=False)
        menu.add_command(label="리모컨 열기", command=lambda: self.remote.show())
        menu.add_command(label="선택한 날개 열기", command=lambda: self.select_wing(self.selected))
        menu.add_separator()
        menu.add_command(label="종료", command=self.close)
        self.chamber.bind("<Button-3>", lambda event: menu.tk_popup(event.x_root, event.y_root))

        detail = self.detail = tk.Toplevel(self, bg=PANEL, highlightthickness=2, highlightbackground=LINE)
        detail.withdraw()
        detail.overrideredirect(True)
        detail.transient(self)
        detail.protocol("WM_DELETE_WINDOW", detail.withdraw)
        detail.bind("<Escape>", lambda _: detail.withdraw())
        header = tk.Frame(detail, bg="#333b35")
        header.pack(fill="x", padx=4, pady=(4, 10))
        self.panel_title = label(header, "", font=13, bold=True, bg="#333b35")
        self.panel_title.pack(side="left", fill="x", expand=True, padx=10, pady=7)
        ttk.Button(header, text="×", width=2, style="Small.Remote.TButton", command=detail.withdraw).pack(side="right", padx=5)
        self.bind_drag(header, detail)
        self.bind_drag(self.panel_title, detail)
        self.panel_intro = label(detail, "", font=9, color=MUTED, wraplength=265)
        self.panel_intro.pack(fill="x", padx=16, pady=(0, 12))
        self.panel_actions = tk.Frame(detail, bg=PANEL)
        self.panel_actions.pack(side="bottom", fill="x", padx=15, pady=15)
        self.scroll = tk.Canvas(detail, bg=PANEL, highlightthickness=0)
        bar = ttk.Scrollbar(detail, command=self.scroll.yview)
        self.scroll.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y", padx=(2, 3), pady=(0, 5))
        self.scroll.pack(side="left", fill="both", expand=True, padx=(15, 2), pady=(0, 5))
        self.rows = tk.Frame(self.scroll, bg=PANEL)
        self.scroll_window = self.scroll.create_window((0, 0), anchor="nw", window=self.rows)
        self.rows.bind("<Configure>", lambda _: self.scroll.configure(scrollregion=self.scroll.bbox("all")))
        self.scroll.bind("<Configure>", lambda event: self.scroll.itemconfigure(self.scroll_window, width=event.width))
        self.bind_all("<MouseWheel>", self.scroll_details)

    def bind_drag(self, handle, window, *, only_hub=False):
        def press(event):
            if only_hub:
                x, y = self.chamber.middle
                if (event.x - x) ** 2 + (event.y - y) ** 2 > (self.chamber.units * 1.26) ** 2:
                    return
            handle.drag_offset = (event.x_root - window.winfo_x(), event.y_root - window.winfo_y())

        def move(event):
            if handle.drag_offset is not None:
                x, y = handle.drag_offset
                window.geometry(f"+{max(0, event.x_root - x)}+{max(0, event.y_root - y)}")

        handle.drag_offset = None
        handle.bind("<ButtonPress-1>", press, add=True)
        handle.bind("<B1-Motion>", move, add=True)
        handle.bind("<ButtonRelease-1>", lambda _: setattr(handle, "drag_offset", None), add=True)

    def scroll_details(self, event):
        widget = event.widget
        while widget is not None:
            if widget == self.scroll:
                self.scroll.yview_scroll(round(-event.delta / 120), "units")
                break
            widget = getattr(widget, "master", None)

    def select_wing(self, name):
        self.selected = name
        self.scroll.yview_moveto(0)
        self.refresh()
        if not self.panel_positioned:
            width = 330
            height = min(470, max(285, self.winfo_height() - 169))
            x = min(self.winfo_rootx() + self.winfo_width() + 10, self.winfo_screenwidth() - width - 10)
            self.detail.geometry(f"{width}x{height}+{max(0, x)}+{self.winfo_rooty()}")
            self.panel_positioned = True
        self.detail.deiconify()
        self.detail.lift()

    def chosen_options(self):
        return [key for key, value in self.options.items() if value.get()]

    def source_count(self, name):
        required, _ = self.needs[name]
        available = sum((title, version) in self.inputs[name] for title, version, _ in required)
        return available, len(required)

    def sealable(self):
        ready = set(self.saved_build)
        for name in self.inputs:
            count, total = self.source_count(name)
            optional = self.needs[name][1]
            auxiliary = optional is None or self.badge_shutter or any(key[0] == optional for key in self.inputs[name])
            if count == total and auxiliary:
                ready.add(name)
        return ready

    def rollback_ready(self):
        required = feature("plaza")["rollback"]
        return all((option["title_id"], option["version"]) in self.inputs["plaza"] for option in required)

    def plan(self):
        return [task for task in self.requested() if self.has_key or task in self.saved_build]

    def requested(self):
        sealed = self.sealable()
        result = [task for task in self.inputs if task in sealed]
        if self.chosen_options():
            result.append("system")
        return result

    def reset_result(self):
        self.completed = False
        self.finished.clear()
        self.result = ""

    def refresh(self, *, repaint=True):
        if not self.has_key:
            self.has_key = paths.ensure_boot9() is not None
        ready_sources = self.sealable()
        ready = self.plan()
        captions = {task: ("현재 빌드" if task in self.saved_build else f"파일 {self.source_count(task)[0]}/{self.source_count(task)[1]}")
                    for task in self.inputs}
        captions.update(system=f"{len(self.chosen_options())}개 선택", projects="공식 설치 안내")
        phase = "working" if self.busy else "done" if self.completed else "ready" if ready else "idle"
        sealed = ready_sources | ({"system"} if self.finished.get("system") else set())
        self.chamber.set_state(state=phase, sealed=sealed, selected=self.selected, captions=captions)
        if self.busy:
            line = f"생성 중 · {self.active_job}" if self.active_job else "생성 시작"
        elif self.result:
            line = self.result
        elif ready and self.output:
            line = f"생성 가능 · {len(ready)}개"
        elif ready:
            line = "저장 위치 선택"
        elif (self.chosen_options() or ready_sources) and not self.has_key:
            line = "본체 키 필요"
        else:
            line = "파일 입력 대기"
        states = [f"{LABELS[key]}  {value}" for key, value in captions.items() if key != "projects"]
        blocked = [LABELS[task] for task in self.requested() if task not in ready]
        if blocked and not self.finished:
            states.append("본체 키 필요 · " + ", ".join(blocked))
        if self.finished:
            states.append("   ".join(f"{LABELS[key]} {'완료' if ok else '확인 필요'}" for key, ok in self.finished.items()))
        if self.output:
            states.append(f"저장 위치 · {self.output.name or self.output.drive}")
        if self.notice:
            states.append(self.notice)
        self.remote.update_readout(line, "\n".join(states), ready=bool((ready and self.output) or self.completed) and not self.busy,
                                   busy=self.busy, active=bool(ready and self.output) and not self.busy)
        if repaint:
            self.paint_panel()

    def row(self, title, sub, *, color=INK):
        tile = tk.Frame(self.rows, bg=RECESS, highlightthickness=1, highlightbackground=EDGE)
        tile.pack(fill="x", pady=(0, 5))
        label(tile, title, font=9, color=color, bg=RECESS, bold=True, wraplength=232).pack(fill="x", padx=9, pady=(5, 0))
        label(tile, sub, font=8, color=MUTED, bg=RECESS, wraplength=228).pack(fill="x", padx=9, pady=(2, 5))
        return tile

    def paint_panel(self):
        for child in self.rows.winfo_children() + self.panel_actions.winfo_children():
            child.destroy()
        name = self.selected
        self.panel_title.configure(text=LABELS[name])
        if name == "system":
            self.panel_intro.configure(text="사용할 앱을 켜 두면 생성할 때 PC가 CIA를 준비합니다.")
            self.paint_system()
        elif name == "projects":
            self.panel_intro.configure(text="따로 설치하는 프로젝트의 공식 안내를 엽니다.")
            for project, url in LINKS.items():
                button = ttk.Button(self.rows, text=f"{project}  ↗", command=lambda link=url: webbrowser.open(link))
                button.pack(fill="x", pady=(0, 6))
        else:
            self.panel_intro.configure(text="이 날개에 필요한 원본 CIA입니다. 들어온 파일은 연두색으로 표시합니다.")
            self.paint_sources(name)

    def paint_system(self):
        for key, (title, _) in CDN_OPTIONS.items():
            tile = tk.Frame(self.rows, bg=RECESS, highlightthickness=1, highlightbackground=EDGE)
            tile.pack(fill="x", pady=(0, 6))
            enabled = self.options[key].get()
            count = len(cdn_selection([key]))
            detail = f"CIA {count}개"
            if key == "mcopy":
                detail += " · New 닌텐도 3DS 전용"
            elif key == "zone":
                detail += " · FBI에서 설치"
            label(tile, title, font=9, bg=RECESS, bold=True, wraplength=185).pack(fill="x", padx=9, pady=(6, 0))
            action = ttk.Button(tile, text="켜짐" if enabled else "꺼짐", style="On.TButton" if enabled else "Off.TButton",
                                width=6, command=lambda opt=key: self.toggle_option(opt))
            action.pack(side="right", padx=(0, 7), pady=(0, 5))
            action.configure(state="disabled" if self.busy else "normal")
            label(tile, detail, font=8, bg=RECESS, color=MUTED).pack(side="left", padx=9, pady=(2, 6))
        label(self.panel_actions, "캐시가 없으면 닌텐도 CDN에서 받습니다.\n본체 설치는 3DS에서 선택합니다.", font=8,
              color=MUTED, wraplength=262).pack(fill="x")

    def paint_sources(self, name):
        required, opt = self.needs[name]
        if name in self.saved_build:
            for row in feature(name)["install"]:
                self.row(row["label"], Path(row["build_path"]).name, color=GREEN)
        if name not in self.saved_build or self.inputs[name]:
            for title, version, heading in required:
                loaded = self.inputs[name].get((title, version))
                self.row(heading, loaded.name if loaded else f"v{version}  ·  {title}", color=GREEN if loaded else INK)
            if opt:
                values = [path.name for (title, _), path in self.inputs[name].items() if title == opt]
                note = values[0] if values else "작업공간의 본편 셔터 사용" if self.badge_shutter else "미국판 본편 CIA 필요"
                self.row("미국판 본편 · 보조 입력", note, color=GREEN if values or self.badge_shutter else INK)
        if name == "plaza" and self.rollback_ready():
            box = ttk.Checkbutton(self.panel_actions, text="정발 원복 CIA도 준비", variable=self.rollback,
                                  command=self.options_changed_for_rollback)
            box.pack(anchor="w", pady=(0, 6))
            box.configure(state="disabled" if self.busy else "normal")
        if not self.busy:
            if self.inputs[name] or name in self.saved_build:
                ttk.Button(self.panel_actions, text="이 날개 비우기", command=lambda: self.clear_wing(name)).pack(fill="x")
            if (name not in self.saved_build and name not in self.sealable()
                    and all((BUILD / row["build_path"]).is_file() for row in feature(name)["install"])):
                ttk.Button(self.panel_actions, text="작업공간 빌드 넣기", command=lambda: self.load_saved(name)).pack(fill="x")

    def options_changed_for_rollback(self):
        self.reset_result()
        self.refresh()

    def toggle_option(self, key):
        enabled = not self.options[key].get()
        self.options[key].set(enabled)
        self.remote.append(f"CDN · {CDN_OPTIONS[key][0]} {'켜짐' if enabled else '꺼짐'}\n")
        self.reset_result()
        self.refresh()

    def load_saved(self, name):
        if self.busy:
            return
        self.saved_build.add(name)
        self.chamber.insert(name, len(feature(name)["install"]))
        self.remote.append(f"작업공간 빌드 넣음 · {LABELS[name]}\n")
        self.reset_result()
        self.refresh()

    def clear_wing(self, name):
        if self.busy:
            return
        self.inputs[name].clear()
        self.saved_build.discard(name)
        if name == "plaza":
            self.rollback.set(False)
        self.reset_result()
        self.refresh()

    def pick_files(self):
        if not self.busy:
            selected = filedialog.askopenfilenames(parent=self, title="원본 CIA 고르기", filetypes=(("3DS 설치 파일", "*.cia"),))
            self.accept_files(selected)

    def accept_files(self, names):
        if not names or self.busy:
            return
        total, warnings = {}, []
        for file in names:
            path = Path(file)
            try:
                if not path.is_file() or path.suffix.lower() != ".cia":
                    raise ValueError("CIA 파일을 선택하세요.")
                identity = identify(path)
                group = next((task for task, (slots, optional) in self.needs.items() if identity[0] == optional
                              or identity in {(title, version) for title, version, _ in slots}), None)
                if not group:
                    raise ValueError("이 버전을 받는 날개가 없습니다.")
                current = self.inputs[group].get(identity)
                if current == path:
                    continue
                if current is not None:
                    raise ValueError("이 슬롯에 파일이 있습니다. 다시 넣으려면 날개를 비우세요.")
                self.inputs[group][identity] = path
                count, required = self.source_count(group)
                if count == required and (group != "badge-arcade" or self.badge_shutter or any(
                        key[0] == self.needs[group][1] for key in self.inputs[group])):
                    self.saved_build.discard(group)
                self.remote.append(f"파일 넣음 · {LABELS[group]} · {path.name}\n")
                total[group] = total.get(group, 0) + 1
            except (OSError, ValueError) as exc:
                warnings.append(f"{path.name} · {exc}")
        for group, count in total.items():
            self.chamber.insert(group, count)
        if total:
            self.selected = next(iter(total))
            self.reset_result()
        if warnings:
            self.remote.append("\n".join(warnings) + "\n")
        report = f"파일 {sum(total.values())}개 넣음" if total else "입력 파일을 확인하세요."
        if warnings:
            report += " · 리모컨 전광판에서 세부 내용 보기"
        self.notice = report
        self.refresh()

    def choose_output(self):
        if self.busy:
            return
        output = filedialog.askdirectory(parent=self, title="내보낼 SD 또는 폴더", mustexist=True,
                                         initialdir=str(self.output or ROOT))
        if output:
            self.output = Path(output)
            self.reset_result()
            self.remote.append(f"저장 위치 · {self.output}\n")
            self.refresh()

    def open_output(self):
        if self.output and self.output.is_dir():
            try:
                os.startfile(self.output)
            except OSError as exc:
                messagebox.showerror("저장 폴더", str(exc), parent=self)

    def help(self):
        messagebox.showinfo("설치 파일 준비 사용법",
                            "1. 원본 CIA를 기계 위에 끌어 놓거나 리모컨에서 파일을 고르세요.\n"
                            "2. 닌텐도 CDN 날개에서 준비할 순정 앱을 켤 수 있습니다.\n"
                            "3. 저장 위치를 정하고 생성하면 준비된 묶음을 한 번에 처리합니다.\n\n"
                            "전광판을 누르면 파일 상태와 작업 기록이 펼쳐집니다. 리모컨 테두리를 잡아 옮길 수 있습니다.\n"
                            "기계의 중심을 잡아 옮기고, 날개를 누르면 별도 패널이 열립니다.\n"
                            "기계를 우클릭하면 리모컨을 다시 열거나 앱을 종료할 수 있습니다.", parent=self)

    def generate(self):
        ready = self.plan()
        if self.busy or not ready or not self.output:
            return
        if not self.output.is_dir():
            self.notice = "저장 위치를 다시 선택하세요."
            self.remote.append(self.notice + "\n")
            self.refresh()
            return
        build = set(self.saved_build)
        selected = {task: [str(path) for path in self.inputs[task].values()] for task in self.inputs}
        options = self.chosen_options()
        restore = self.rollback.get() and self.rollback_ready()
        requested = self.requested()
        self.reset_result()
        self.busy = True
        self.active_job = LABELS[ready[0]]
        self.remote.append("\n생성 시작 · " + ", ".join(LABELS[task] for task in ready) + "\n")
        self.notice = ""
        self.refresh()
        thread = threading.Thread(target=self.run_batch, args=(requested, ready, build, selected, options, self.output, restore),
                                  daemon=True)
        self.after(570, thread.start)

    def run_batch(self, tasks, ready, saved, selected, options, output, restore=False):
        python = Path(sys.executable)
        if python.name.lower() == "pythonw.exe":
            python = python.with_name("python.exe")
        env = {**os.environ, "PYTHONIOENCODING": "utf-8:replace", "PYTHONDONTWRITEBYTECODE": "1"}
        try:
            with tempfile.TemporaryDirectory(prefix="k3ee-batch-") as tmp:
                for task in tasks:
                    if task not in ready:
                        self.events.put(("log", f"{LABELS[task]} · 본체 키가 필요합니다.\n"))
                        self.events.put(("result", (task, False)))
                        continue
                    self.events.put(("task", task))
                    command = [str(python), "-u", str(HERE / "worker.py"), task, "--output", str(output)]
                    if task == "system":
                        command.append("--download")
                        for option in options:
                            command.extend(("--system-option", option))
                    elif task not in saved or (task == "plaza" and restore):
                        listing = Path(tmp) / (task + ".json")
                        listing.write_text(json.dumps(selected[task], ensure_ascii=False), encoding="utf-8")
                        command.extend(("--inputs", str(listing)))
                        if task not in saved:
                            command.extend(("--mode", "rebuild"))
                        if task == "plaza" and restore:
                            command.append("--rollback")
                    passed = False
                    try:
                        with subprocess.Popen(command, cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                              encoding="utf-8", errors="replace", text=True,
                                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as process:
                            for line in process.stdout:
                                self.events.put(("log", line))
                            passed = process.wait() == 0
                    except OSError as exc:
                        self.events.put(("log", f"실행 실패 · {exc}\n"))
                    self.events.put(("result", (task, passed)))
        except OSError as exc:
            self.events.put(("log", f"작업 폴더 준비 실패 · {exc}\n"))
        finally:
            self.events.put(("done", tasks))

    def poll(self):
        for _ in range(80):
            try:
                kind, data = self.events.get_nowait()
            except queue.Empty:
                break
            if kind == "log":
                self.remote.append(data)
            elif kind == "task":
                self.active_job = LABELS[data]
                self.refresh(repaint=False)
            elif kind == "result":
                task, succeeded = data
                self.finished[task] = succeeded
                self.refresh(repaint=False)
            else:
                self.busy = False
                count = sum(self.finished.values())
                failed = len(data) - count
                self.completed = bool(count and not failed)
                self.result = f"생성 완료 · {count}개" if not failed else f"완료 {count} · 확인 필요 {failed}"
                self.notice = "준비 파일을 SD에서 설치하세요." if self.completed else "작업 기록에서 완료·실패 항목을 확인하세요."
                self.refresh()
        self.after(80, self.poll)

    def close(self):
        if self.busy:
            messagebox.showinfo("생성 중", "파일 준비가 끝나면 창을 닫을 수 있습니다.", parent=self)
            return
        self.drop.stop()
        self.destroy()


if __name__ == "__main__":
    PrepApp().mainloop()
