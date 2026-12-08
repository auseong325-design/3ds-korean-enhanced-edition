"""Original single-screen interface for the K3EE installation-file tool."""
from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from tempfile import TemporaryDirectory
from tkinter import filedialog, messagebox

# The bundled isolated runtime omits the script's directory from sys.path.
if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from flow import HERE, PORTABLE, PROFILES, ROOT, console_python, known_builds, worker

# This adapter is shared with the working prototype. Its artwork is never loaded here.
from app import DropTarget

FONT = "맑은 고딕"
INK, MUTED = "#233342", "#526571"
BLUE, NAVY = "#245b77", "#213b54"
AMBER, GREEN = "#a54c21", "#2b6551"
PAPER, FIELD, EDGE = "#f4f2e9", "#e5e9e5", "#aab7b5"

NAMES = {"plaza": "엇갈림 Mii 광장", "badge-arcade": "배지 뽑기 센터", "system": "순정 앱", "projects": "외부 프로젝트"}
LINKS = {"Nimbus": "https://pretendo.network/docs/install/3ds", "NetPass": "https://netpass.cafe/installation.html",
         "BadgeCade": "https://badgecade.com/guide/", "SatellaZone": "https://github.com/Aftendo/SatellaZone",
         "Anemone3DS": "https://github.com/astronautlevel2/Anemone3DS/releases"}


class Screen(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("SD 설치 준비 | 3DS Korean Enhanced Edition")
        self.overrideredirect(True)
        scale = min(3, (self.winfo_screenwidth() - 58) / 400, (self.winfo_screenheight() - 106) / 240)
        self.geometry(f"{round(400 * scale)}x{round(240 * scale)}+60+62")
        self.minsize(700, 420)
        self.configure(bg="#283744")
        self.surface = tk.Canvas(self, bg="#283744", highlightthickness=0, takefocus=True)
        self.surface.pack(fill="both", expand=True)
        self.scale, self.x0, self.y0 = scale, 0.0, 0.0
        self.targets = []
        self.focus_action = None
        self.drag_origin = None
        self.selected, self.view, self.offset = "plaza", "detail", 0
        self.specs = {name: worker.feature(name) for name in PROFILES}
        self.requirements = {name: worker.source_requirements(name) for name in PROFILES}
        self.metadata = known_builds()
        self.prepared = {name: {} for name in PROFILES}
        self.raw = {name: {} for name in PROFILES}
        self.show_raw = {name: not PORTABLE for name in PROFILES}
        self.options: set[str] = set()
        self.include_restore = False
        self.output: Path | None = None
        self.key = worker.paths.ensure_boot9()
        self.shutter = bool(worker.shutter_sources(worker.paths.EXTRACTED))
        self.busy = False
        self.results: dict[str, bool] = {}
        self.events = queue.Queue()
        self.log: list[str] = []
        self.message = "CIA를 창에 놓거나 파일 넣기를 누르세요."
        self.surface.bind("<Configure>", self.render)
        self.surface.bind("<Button-1>", self.click)
        self.surface.bind("<B1-Motion>", self.drag)
        self.surface.bind("<ButtonRelease-1>", self.release)
        self.surface.bind("<Motion>", self.hover)
        self.surface.bind("<MouseWheel>", lambda event: self.scroll(-int(event.delta / 120)))
        self.bind("<Up>", lambda _: self.navigate(-1))
        self.bind("<Down>", lambda _: self.navigate(1))
        self.bind("<Tab>", lambda _: self.cycle_focus(1))
        self.bind("<Shift-Tab>", lambda _: self.cycle_focus(-1))
        self.bind("<Return>", lambda _: self.activate())
        self.bind("<Escape>", lambda _: self.select(self.selected))
        self.bind("<Control-o>", lambda _: self.pick())
        self.bind("<Control-Return>", lambda _: self.generate())
        self.bind("<F1>", lambda _: self.change_view("help"))
        self.bind("<Alt-F4>", lambda _: self.close())
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.update_idletasks()
        self.drop = DropTarget(self, self.ingest)
        self.surface.focus_set()
        self.after(90, self.poll)

    def at(self, x, y):
        return self.x0 + x * self.scale, self.y0 + y * self.scale

    def box(self, x, y, w, h, fill, stroke=None):
        self.surface.create_rectangle(*self.at(x, y), *self.at(x+w, y+h), fill=fill,
                                      outline=stroke or fill, width=max(1, round(self.scale / 2)))

    def line(self, x, y, x2, y2, color, width=1):
        self.surface.create_line(*self.at(x, y), *self.at(x2, y2), fill=color, width=max(1, round(self.scale*width)))

    def text(self, x, y, value, size=6, *, color=INK, bold=False, anchor="w", width=None):
        font = (FONT, -max(9, round(size*self.scale)), "bold" if bold else "normal")
        self.surface.create_text(*self.at(x, y), text=value, fill=color, font=font, anchor=anchor,
                                 width=round(width * self.scale) if width else 0)

    def band(self, x, y, width, height, colors):
        stops = [tuple(int(color[i:i+2], 16) for i in (1, 3, 5)) for color in colors]
        rows = max(2, round(height * self.scale))
        left, top = self.at(x, y)
        right, _ = self.at(x+width, y)
        for row in range(rows):
            position = row * (len(stops)-1) / (rows-1)
            index = min(int(position), len(stops)-2)
            fraction = position-index
            channels = [round(a+(b-a)*fraction) for a, b in zip(stops[index], stops[index+1])]
            color = "#%02x%02x%02x" % tuple(channels)
            self.surface.create_line(left, round(top)+row, right, round(top)+row, fill=color)

    def round_icon(self, x, y, profile, dark=False):
        colors = {"plaza": "#346782", "badge-arcade": "#8b5a36", "system": "#416a64", "projects": "#65638c"}
        color = "#eff4f0" if dark else colors[profile]
        a = self.at
        self.surface.create_oval(*a(x-9, y-9), *a(x+9, y+9), fill="#6c91a3" if dark else "#e3e9e4",
                                 outline="#aac1c3" if dark else "#bcc9bf", width=max(1, round(self.scale/2)))
        if profile == "plaza":
            for dx, dy in ((-3, -2), (2, 2)):
                self.box(x+dx-3, y+dy-4, 6, 8, color, "#dae6e3")
                self.line(x+dx-1, y+dy, x+dx+1, y+dy, "#dae6e3", .55)
                self.line(x+dx-1, y+dy+2, x+dx+0.5, y+dy+2, "#dae6e3", .55)
        elif profile == "badge-arcade":
            coords = [a(x+dx, y+dy) for dx,dy in ((0,-6),(5,-2),(4,5),(-4,5),(-5,-2))]
            self.surface.create_polygon(*[v for p in coords for v in p], fill=color)
            self.line(x-2, y, x+2, y, "#dcc6a5", .8)
        elif profile == "system":
            self.line(x, y-5, x, y+3, color, 1.1)
            self.line(x-3, y, x, y+3, color, 1.1)
            self.line(x, y+3, x+3, y, color, 1.1)
            self.line(x-5, y+5, x+5, y+5, color)
        else:
            self.line(x-4, y+4, x+4, y-4, color, 1.1)
            self.line(x, y-4, x+4, y-4, color, 1.1)
            self.line(x+4, y-4, x+4, y, color, 1.1)

    def button(self, x, y, w, h, title, action, *, primary=False, enabled=True):
        self.box(x+1, y+1, w, h, "#a5adb0")
        shades = ("#467589", "#3a6b82", "#2d5d76") if primary and enabled else ("#faf9f2", "#f0f0e8", "#e4e9e2")
        self.band(x, y, w, h, shades)
        self.line(x, y, x+w, y, "#b1c6cf" if primary and enabled else "#ffffff", .5)
        self.box_outline(x, y, w, h, NAVY if primary and enabled else "#9eafad")
        self.text(x+w/2, y+h/2, title, 6, color="#fffdef" if primary and enabled else INK if enabled else "#687772",
                  bold=True, anchor="center")
        if enabled:
            self.hit(x, y, w, h, action)

    def box_outline(self, x, y, w, h, color):
        self.surface.create_rectangle(*self.at(x, y), *self.at(x+w, y+h), outline=color, width=max(1, round(self.scale*.6)))

    def hit(self, x, y, w, h, action):
        self.targets.append((x, y, w, h, action))

    def render(self, _=None):
        w, h = self.surface.winfo_width(), self.surface.winfo_height()
        self.scale = max(.01, min(w/400, h/240))
        self.x0, self.y0 = (w-400*self.scale)/2, (h-240*self.scale)/2
        self.surface.delete("all")
        self.targets = []
        self.box(0, 0, 400, 240, PAPER)
        self.band(0, 0, 400, 32, ("#224454", "#244958", "#284f5c", "#2b5260"))
        self.line(0, 31, 400, 31, "#b7cfa4", 1.0)
        self.round_icon(19, 16, "system", dark=True)
        self.text(34, 14, "SD 설치 준비", 12, color="#fbfbef", bold=True)
        self.text(35, 24, "3DS Korean Enhanced Edition", 4.5, color="#d4e0da")
        self.button(267, 7, 45, 17, "도움말" if self.view != "help" else "항목 보기",
                    lambda: self.change_view("detail" if self.view == "help" else "help"))
        self.button(318, 7, 49, 17, "작업 기록" if self.view != "log" else "항목 보기", self.toggle_log)
        self.button(373, 7, 16, 17, "×", self.close)
        self.text(11, 42, "준비할 항목", 6, bold=True, color=MUTED)
        for index, (name, label) in enumerate(NAMES.items()):
            y = 50 + 35*index
            active = name == self.selected and self.view == "detail"
            self.band(11, y, 113, 30, ("#f7f9ee", "#e9eee5", "#e0e7e0") if not active
                      else ("#d9eae4", "#ccded8", "#c3d9d5"))
            self.box_outline(11, y, 113, 30, "#7a9a96" if active else "#bdc8be")
            if active:
                self.box(11, y, 2.6, 30, "#426c83")
            self.round_icon(24, y+15, name)
            self.text(38, y+11, label, 6.7, bold=True)
            self.text(38, y+22, self.caption(name), 5, color=GREEN if self.ready(name) else MUTED)
            self.hit(11, y, 113, 30, lambda group=name: self.select(group))
        self.box(133, 42, 256, 150, "#fbfbf4", "#bac4bd")
        self.line(134, 43, 387, 43, "#ffffff", .7)
        self.details()
        self.box(0, 198, 400, 13, FIELD)
        self.line(0, 198, 400, 198, EDGE, .7)
        self.text(11, 204.5, self.short(self.message, 65), 5.5, color=MUTED)
        self.box(0, 211, 400, 29, "#d6e0d8")
        self.button(11, 216, 76, 17, "파일 넣기", self.pick, enabled=not self.busy)
        self.button(93, 216, 81, 17, "저장 위치", self.choose_output, enabled=not self.busy)
        self.text(180, 224, self.short(self.output.name or self.output.drive, 20) if self.output else "SD 또는 폴더 미지정",
                  5.4, color=MUTED)
        self.button(322, 216, 67, 17, "생성 중" if self.busy else "설치 파일 만들기", self.generate, primary=True,
                    enabled=bool(self.output and self.jobs()) and not self.busy)
        self.line(393, 236, 397, 232, "#71858a", .6)
        self.line(396, 236, 397, 235, "#71858a", .6)
        if self.focus_action is not None and self.targets:
            self.focus_action %= len(self.targets)
            x,y,tw,th,_ = self.targets[self.focus_action]
            self.box_outline(x-1, y-1, tw+2, th+2, "#bb6a31")

    def details(self):
        title = "작업 기록" if self.view == "log" else "사용 안내" if self.view == "help" else NAMES[self.selected]
        self.text(145, 56, title, 10, bold=True)
        self.line(145, 66, 377, 66, "#aabcb4", .7)
        if self.view == "log":
            rows = self.log or ["아직 실행한 작업이 없습니다."]
            end = max(0, len(rows) - self.offset)
            visible = rows[max(0, end-8):end]
            for i, item in enumerate(visible):
                self.text(145, 74+13*i, self.short(item, 59), 5.5, color=INK)
            self.button(341, 173, 35, 13, "폴더 열기", self.open_output, enabled=bool(self.output))
            self.text(145, 181, "휠로 앞선 작업 보기", 5.3, color=MUTED)
        elif self.view == "help":
            for i, item in enumerate(("파일을 놓으면 맞는 항목에 들어갑니다.", "순정 앱은 항목을 켜면 닌텐도 CDN에서 준비합니다.",
                                      "SD 또는 폴더를 고른 뒤 설치 파일 만들기를 누르세요.", "본체에서 설치합니다. 광장은 세이브를 먼저 백업하세요.",
                                      "↑ ↓ 항목 이동   Tab 버튼 이동   Enter 선택   Esc 뒤로")):
                self.text(145, 78+17*i, item, 6, color=INK)
        elif self.selected == "system":
            self.text(145, 73, "켠 앱의 설치 파일을 PC에서 준비합니다.", 5.3, color=MUTED)
            for i, (option, (name, _)) in enumerate(worker.CDN_OPTIONS.items()):
                y = 81+i*20
                self.item_row(y, name, "New 계열 전용" if option == "mcopy" else "FBI에서 설치" if option == "zone" else "순정 타이틀", option in self.options)
                self.button(345, y+2, 30, 13, "켜짐" if option in self.options else "꺼짐", lambda key=option: self.toggle_option(key),
                            primary=option in self.options, enabled=not self.busy)
            self.text(145, 181, "본체 키 확인됨" if self.key else "콘텐츠 검증에 본체 키가 필요합니다.", 5.5,
                      color=GREEN if self.key else AMBER)
            self.button(337, 173, 39, 13, "키 고르기", self.choose_key, enabled=not self.busy)
        elif self.selected == "projects":
            self.text(145, 73, "별도로 설치하는 프로젝트의 공식 안내를 엽니다.", 5.4, color=MUTED)
            for index, (title, url) in enumerate(LINKS.items()):
                self.button(145, 82+18*index, 231, 14, f"{title}   ↗", lambda address=url: webbrowser.open(address))
        else:
            self.profile(self.selected)

    def item_row(self, y, title, extra, positive=False):
        self.box(145, y, 232, 17, "#eaf1e6" if positive else "#edf0e9")
        self.line(145, y+17, 377, y+17, "#c8d2c6", .55)
        self.box(148, y+6, 2.5, 4.5, GREEN if positive else "#acb9ab")
        self.text(154, y+8, title, 5.9, bold=True)
        self.text(263, y+8, self.short(extra, 28), 5.1, color=GREEN if positive else MUTED)

    def profile(self, profile):
        show_raw = self.show_raw[profile]
        if not PORTABLE:
            self.button(332, 47, 44, 15, "원본 보기" if not show_raw else "준비본 보기", lambda: self.swap_view(profile))
        if show_raw:
            rows = [(label, f"v{version}", (title,version) in self.raw[profile])
                    for title,version,label in self.requirements[profile][0]]
            optional = self.requirements[profile][1]
            if optional:
                rows.append(("미국판 본편", "참조 리소스", self.shutter or any(t == optional for t,_ in self.raw[profile])))
        else:
            rows = [(item["label"], f"v{self.metadata[item['title_id']].version}" if item["title_id"] in self.metadata else "확인 정보 없음",
                     item["title_id"] in self.prepared[profile]) for item in self.specs[profile]["install"]]
        self.text(145, 73, "타이틀과 버전으로 원본을 확인합니다." if show_raw else "관리 앱에서 확인한 설치 파일을 선택하세요.",
                  5.4, color=MUTED)
        start = min(max(0, len(rows)-4), self.offset)
        for i, (title, version, have) in enumerate(rows[start:start+4]):
            self.item_row(81+20*i, title, version+" · "+("입력됨" if have else "필요"), have)
        if len(rows) <= 2:
            self.box(145, 128, 232, 34, "#f1f3ea", "#d6dfd1")
            self.round_icon(159, 145, "system")
            hint = ("설치하기 전에 광장 세이브를 백업하세요." if profile == "plaza"
                    else "별도로 설치한 미국판 본편이 필요합니다.")
            self.text(173, 145, hint, 5.4, color=MUTED)
        if len(rows) > 4:
            self.text(145, 169, f"{start+1}–{min(len(rows),start+4)} / {len(rows)}", 5, color=MUTED)
            self.button(218, 165, 27, 11, "이전", lambda: self.scroll(-4), enabled=start>0)
            self.button(250, 165, 27, 11, "다음", lambda: self.scroll(4), enabled=start+4<len(rows))
        if profile == "plaza" and self.rollback_files():
            self.button(145, 178, 87, 10, "정발 원복 파일 포함" if self.include_restore else "정발 원복 파일 제외",
                        self.toggle_restore, primary=self.include_restore, enabled=not self.busy)
        elif not PORTABLE:
            spec = self.specs[profile]["install"]
            if all((worker.BUILD / entry["build_path"]).is_file() and entry["title_id"] in self.metadata for entry in spec):
                self.button(145, 178, 76, 10, "개발 빌드 넣기", lambda: self.use_workspace(profile), enabled=not self.busy)
        if self.raw[profile] or self.prepared[profile]:
            self.button(342, 177, 35, 11, "비우기", lambda: self.clear(profile), enabled=not self.busy)

    @staticmethod
    def short(value: str, max_chars: int) -> str:
        value = value.strip()
        return value if len(value) <= max_chars else value[:max_chars-1]+"…"

    def point(self, event):
        return (event.x-self.x0)/self.scale, (event.y-self.y0)/self.scale

    def target(self, event):
        ix, iy = self.point(event)
        return next((fn for x,y,w,h,fn in reversed(self.targets) if x<=ix<x+w and y<=iy<y+h), None)

    def click(self, event):
        self.surface.focus_force()
        action = self.target(event)
        if action:
            self.focus_action = None
            action()
        else:
            area = self.drag_area(event)
            if area == "move":
                self.drag_origin = area, event.x_root-self.winfo_x(), event.y_root-self.winfo_y()
            elif area == "resize":
                self.drag_origin = area, event.x_root, self.winfo_width()

    def drag_area(self, event):
        x, y = self.point(event)
        if 390 <= x <= 400 and 227 <= y <= 240:
            return "resize"
        if 0 <= x <= 400 and 0 <= y <= 31:
            return "move"
        return None

    def drag(self, event):
        if self.drag_origin:
            area, first, second = self.drag_origin
            if area == "move":
                self.geometry(f"+{event.x_root-first}+{event.y_root-second}")
            else:
                ceiling = min(self.winfo_screenwidth(), self.winfo_screenheight()*5//3)
                width = max(700, min(ceiling, second + event.x_root-first))
                self.geometry(f"{width}x{round(width*3/5)}")

    def release(self, _event):
        self.drag_origin = None

    def hover(self, event):
        area = self.drag_area(event)
        if self.target(event):
            cursor = "hand2"
        elif area == "resize":
            cursor = "sizing"
        elif area == "move":
            cursor = "fleur"
        else:
            cursor = ""
        self.surface.configure(cursor=cursor)

    def cycle_focus(self, step):
        if self.targets:
            if self.focus_action is None:
                self.focus_action = 0 if step > 0 else len(self.targets) - 1
            else:
                self.focus_action = (self.focus_action + step) % len(self.targets)
        self.render()
        return "break"

    def activate(self):
        if self.focus_action is not None and self.targets:
            self.targets[self.focus_action][4]()
        return "break"

    def select(self, name):
        self.selected, self.view, self.offset, self.focus_action = name, "detail", 0, None
        self.render()

    def navigate(self, direction):
        names = list(NAMES)
        self.select(names[(names.index(self.selected)+direction)%len(names)])
        return "break"

    def scroll(self, step):
        if self.view == "log":
            self.offset = max(0, min(max(0,len(self.log)-8), self.offset-step))
        elif self.view == "detail" and self.selected in PROFILES:
            required, optional = self.requirements[self.selected]
            count = len(required) + bool(optional) if self.show_raw[self.selected] else 0
            self.offset = max(0, min(max(0,count-4), self.offset+step))
        self.render()

    def toggle_log(self):
        self.change_view("detail" if self.view == "log" else "log")

    def change_view(self, view):
        self.view, self.offset, self.focus_action = view, 0, None
        self.render()

    def swap_view(self, name):
        self.show_raw[name] = not self.show_raw[name]
        self.offset = 0
        self.render()

    def caption(self, name):
        if name in self.results:
            return "준비 완료" if self.results[name] else "기록 확인 필요"
        if name in PROFILES:
            if self.prepared[name] or PORTABLE:
                return f"준비본 {len(self.prepared[name])}/{len(self.specs[name]['install'])}"
            total = len(self.requirements[name][0])
            have = sum((t,v) in self.raw[name] for t,v,_ in self.requirements[name][0])
            return f"원본 {have}/{total}"
        if name == "system":
            return f"{len(self.options)}개 선택"
        return "공식 설치 안내"

    def ready(self, name):
        if name == "system":
            return bool(self.options and self.key)
        if name not in PROFILES:
            return False
        if len(self.prepared[name]) == len(self.specs[name]["install"]):
            return True
        required, optional = self.requirements[name]
        return bool(not PORTABLE and self.key and all((t,v) in self.raw[name] for t,v,_ in required)
                    and (optional is None or self.shutter or any(t == optional for t,_ in self.raw[name])))

    def rollback_files(self):
        files = [self.raw["plaza"].get((it["title_id"], it["version"])) for it in self.specs["plaza"]["rollback"]]
        return [str(path) for path in files] if files and all(files) else []

    def jobs(self):
        result = []
        for name in PROFILES:
            if not self.ready(name):
                continue
            prepared = len(self.prepared[name]) == len(self.specs[name]["install"])
            rollback = self.rollback_files() if self.include_restore and (PORTABLE or self.key) and name == "plaza" else []
            result.append({"profile":name,"mode":"prepared" if prepared else "rebuild",
                           "files":{t:str(p) for t,p in self.prepared[name].items()} if prepared else [str(p) for p in self.raw[name].values()],
                           "rollback":rollback})
        if self.ready("system"):
            result.append({"profile":"system","mode":"cdn","options": [option for option in worker.CDN_OPTIONS if option in self.options]})
        return result

    def invalidate(self):
        self.results.clear()
        self.render()

    def toggle_option(self, key):
        self.options.symmetric_difference_update({key})
        self.invalidate()

    def toggle_restore(self):
        self.include_restore = not self.include_restore
        self.invalidate()

    def clear(self, name):
        self.prepared[name].clear()
        self.raw[name].clear()
        if name == "plaza":
            self.include_restore = False
        self.invalidate()

    def use_workspace(self, name):
        self.ingest([worker.BUILD / i["build_path"] for i in self.specs[name]["install"]])

    def pick(self):
        if not self.busy:
            self.ingest(filedialog.askopenfilenames(parent=self, title="CIA 파일 고르기", filetypes=[("CIA 파일", "*.cia")]))

    def ingest(self, files):
        if not files or self.busy:
            return
        imported, warnings = 0, 0
        for file in files:
            path = Path(file)
            try:
                if path.suffix.lower() != ".cia":
                    raise ValueError("CIA 형식을 선택하세요.")
                identity = worker.identify(path)
                if not self.route(path, identity):
                    raise ValueError("지원하는 타이틀 ID와 버전을 확인하세요.")
                imported += 1
                self.log.append(f"파일 확인 · {path.name}")
            except (OSError, ValueError) as exc:
                self.log.append(f"{path.name} · {exc}")
                warnings += 1
        self.message = f"파일 {imported}개 확인" + (f" · 작업 기록 {warnings}건" if warnings else "")
        self.view, self.offset = "detail", 0
        self.invalidate()

    def route(self, path, identity):
        title, version = identity
        for name, (needed, auxiliary) in self.requirements.items():
            spec = self.specs[name]
            book = self.metadata.get(title)
            if book and book.version == version and any(it["title_id"] == title for it in spec["install"]):
                self.prepared[name][title] = path
                self.show_raw[name] = False
                self.selected = name
                return True
            restore = name == "plaza" and any((row["title_id"],row["version"]) == identity for row in spec["rollback"])
            if restore or (not PORTABLE and (title == auxiliary or any((t,v) == identity for t,v,_ in needed))):
                self.raw[name][identity] = path
                self.show_raw[name] = not PORTABLE and not self.prepared[name]
                self.selected = name
                return True
        return False

    def choose_output(self):
        path = filedialog.askdirectory(parent=self, title="SD 카드 또는 저장 폴더", mustexist=True)
        if path:
            self.output = Path(path)
            self.message = "저장 위치를 지정했어요."
            self.invalidate()

    def choose_key(self):
        path = filedialog.askopenfilename(parent=self, title="본체에서 덤프한 boot9 파일 고르기", filetypes=[("키 파일", "*.bin")])
        if path:
            path = Path(path)
            try:
                if path.stat().st_size not in (32768, 65536):
                    raise ValueError("boot9 파일의 크기를 확인하세요.")
                self.key = path
                self.message = "본체 키를 선택했어요. 생성할 때 콘텐츠를 확인합니다."
            except (OSError, ValueError) as exc:
                self.message = str(exc)
            self.invalidate()

    def open_output(self):
        if self.output:
            try:
                os.startfile(self.output)
            except OSError:
                self.message = "저장 폴더를 열 수 없습니다."
                self.render()

    def generate(self):
        jobs = self.jobs()
        if self.busy or not jobs or self.output is None:
            return "break"
        self.busy = True
        self.results.clear()
        self.change_view("log")
        self.log.append("준비 시작 · " + ", ".join(NAMES[job["profile"]] for job in jobs))
        blocked = []
        if self.options and not self.key:
            blocked.append("순정 앱 · 본체 키 필요")
        if self.include_restore and self.rollback_files() and not (PORTABLE or self.key):
            blocked.append("정발 원복 · 본체 키 필요")
        for name in PROFILES:
            if not self.ready(name) and (self.raw[name] or self.prepared[name]):
                blocked.append(NAMES[name] + " · 나머지 입력 또는 본체 키 확인")
        self.log.extend(blocked)
        self.message = "선택한 설치 파일을 만드는 중이에요."
        threading.Thread(target=self.run_batch, args=(jobs, self.output, self.key, len(blocked)), daemon=True).start()
        self.render()
        return "break"

    def run_batch(self, jobs, output, key, blocked):
        env = {**os.environ, "PYTHONIOENCODING":"utf-8:replace", "PYTHONDONTWRITEBYTECODE":"1"}
        if key:
            env["BOOT9_PATH"] = str(key)
        try:
            with TemporaryDirectory(prefix="k3ee-screen-plan-") as tmp:
                for job in jobs:
                    name = job["profile"]
                    passed = False
                    self.events.put(("log", NAMES[name] + " · 준비 중"))
                    try:
                        plan = Path(tmp) / "job.json"
                        plan.write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
                        with subprocess.Popen([console_python(), "-u", str(HERE/"flow.py"), str(plan), str(output)], cwd=ROOT,
                                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, text=True,
                                              encoding="utf-8", errors="replace",
                                              creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)) as process:
                            for line in process.stdout:
                                self.events.put(("log", line.rstrip()))
                            passed = process.wait() == 0
                    except OSError as exc:
                        self.events.put(("log", str(exc)))
                    self.events.put(("result",(name,passed)))
        except OSError as exc:
            self.events.put(("log", str(exc)))
        finally:
            self.events.put(("done",len(jobs)+blocked))

    def poll(self):
        dirty = False
        for _ in range(80):
            try:
                state, data = self.events.get_nowait()
            except queue.Empty:
                break
            if state == "log":
                self.log.append(data)
            elif state == "result":
                name, ok = data
                self.results[name] = ok
            else:
                self.busy = False
                passed = sum(self.results.values())
                self.message = f"{passed}개 묶음 준비 완료" + (f" · {data-passed}개 확인 필요" if data>passed else "")
            dirty = True
        if dirty:
            self.render()
        self.after(90, self.poll)

    def close(self):
        if self.busy:
            messagebox.showinfo("파일 준비 중", "파일 준비가 끝나면 창을 닫을 수 있어요.", parent=self)
        else:
            self.drop.stop()
            self.destroy()


if __name__ == "__main__":
    Screen().mainloop()
