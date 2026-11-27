#!/usr/bin/env python3
"""scrcpy lock-screen guide.

Android draws the PIN pad and pattern grid of the lock screen as a "secure" window, so screen mirroring tools such
as scrcpy receive a black picture there. Touches still reach the phone, but you cannot see where to press.

This tool asks the phone (over adb, which scrcpy already uses) where the lock-screen buttons are and draws a
see-through, click-through guide on top of the scrcpy window. It never reads, stores or types the PIN: the layout
lists button positions and labels only, and Android never exposes what was typed.

Usage: python3 guide.py [-s SERIAL] [--title "window title"] [--interval SECONDS] [--once]
Needs Python 3.8+ and adb (the one shipped with scrcpy works). Windows: nothing else. macOS: Xcode command line
tools (for the small Swift overlay). See README.md.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, asdict

HERE = os.path.dirname(os.path.abspath(__file__))
BOUNDS = re.compile(r"\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]")


# ---------------------------------------------------------------------------------------------------------------
# Reading the lock screen layout
# ---------------------------------------------------------------------------------------------------------------

@dataclass
class Key:
    label: str  # "1".."9", "0", "DEL", "OK", or "" for a pattern dot
    x: int      # left, top, width, height in phone pixels (current orientation)
    y: int
    w: int
    h: int


@dataclass
class Layout:
    kind: str          # "pin", "pattern", "password" or "none"
    width: int         # phone screen size in the current orientation
    height: int
    keys: list

    def to_json(self) -> str:
        return json.dumps({"kind": self.kind, "width": self.width, "height": self.height,
                           "keys": [asdict(k) for k in self.keys]})


def _bounds(node) -> tuple | None:
    m = BOUNDS.match(node.get("bounds", ""))
    if not m:
        return None
    l, t, r, b = map(int, m.groups())
    return l, t, r, b


def parse_layout(xml_text: str) -> Layout:
    """Finds the lock screen's PIN keys or pattern grid in a `uiautomator dump`."""
    start = xml_text.find("<?xml")
    if start < 0:
        start = xml_text.find("<hierarchy")
    if start < 0:
        return Layout("none", 0, 0, [])
    try:
        root = ET.fromstring(xml_text[start:xml_text.rfind(">") + 1])
    except ET.ParseError:
        return Layout("none", 0, 0, [])

    width = height = 0
    nodes = list(root.iter("node"))
    # The top-level node covers the whole screen in its current orientation.
    for n in root.findall("node"):
        b = _bounds(n)
        if b:
            width, height = max(width, b[2]), max(height, b[3])

    keyguard = [n for n in nodes if "systemui" in n.get("package", "")]

    # PIN pad: buttons whose text is a single digit, plus delete / enter by id or description.
    digits, extra = {}, []
    for n in keyguard:
        b = _bounds(n)
        if not b or b[2] - b[0] < 20:
            continue
        text = (n.get("text") or "").strip()
        rid = (n.get("resource-id") or "").lower()
        desc = (n.get("content-desc") or "").lower()
        # The digit is the button's text on some versions, and on others the description of a button whose
        # text sits in a smaller child label; the largest node carrying the digit is the button.
        digit = text if re.fullmatch(r"\d", text) else desc.strip() if re.fullmatch(r"\d", desc.strip()) else ""
        if digit:
            text = digit
            # Several nodes can carry the same digit (button and its label); keep the largest.
            area = (b[2] - b[0]) * (b[3] - b[1])
            if text not in digits or area > digits[text][1]:
                digits[text] = (b, area)
        elif "delete" in rid or desc in ("delete", "backspace"):
            extra.append(("DEL", b))
        elif "enter" in rid or desc in ("enter", "ok", "done"):
            extra.append(("OK", b))
    if len(digits) >= 10:
        keys = [Key(d, b[0], b[1], b[2] - b[0], b[3] - b[1]) for d, (b, _) in sorted(digits.items())]
        seen = set()
        for label, b in extra:
            if label not in seen:
                seen.add(label)
                keys.append(Key(label, b[0], b[1], b[2] - b[0], b[3] - b[1]))
        return Layout("pin", width, height, keys)

    # Pattern: one view (class or id mentions "pattern"); Android lays its 3x3 dots out evenly.
    for n in keyguard:
        rid = (n.get("resource-id") or "").lower()
        cls = (n.get("class") or "").lower()
        if "lockpatternview" in rid or "lockpattern" in cls or rid.endswith("lockpatternview"):
            b = _bounds(n)
            if not b:
                continue
            side = min(b[2] - b[0], b[3] - b[1])
            ox, oy = b[0] + (b[2] - b[0] - side) // 2, b[1] + (b[3] - b[1] - side) // 2
            cell = side / 3
            keys = [Key("", int(ox + c * cell), int(oy + r * cell), int(cell), int(cell))
                    for r in range(3) for c in range(3)]
            return Layout("pattern", width, height, keys)

    # Password: a text field on the keyguard. The on-screen keyboard is secure too; type on the computer instead.
    for n in keyguard:
        if n.get("class", "").endswith("EditText") or "passwordentry" in (n.get("resource-id") or "").lower():
            b = _bounds(n)
            if b:
                return Layout("password", width, height, [Key("", b[0], b[1], b[2] - b[0], b[3] - b[1])])

    return Layout("none", width, height, [])


def find_adb() -> str:
    for name in (os.environ.get("ADB"), "adb"):
        if name and shutil.which(name):
            return shutil.which(name)
    # scrcpy's Windows release ships its own adb next to scrcpy.exe.
    scrcpy = shutil.which("scrcpy")
    if scrcpy:
        cand = os.path.join(os.path.dirname(os.path.realpath(scrcpy)), "adb.exe" if os.name == "nt" else "adb")
        if os.path.exists(cand):
            return cand
    sys.exit("adb not found: put it on PATH or set ADB=/path/to/adb (scrcpy's folder has one on Windows)")


class Phone:
    def __init__(self, adb: str, serial: str | None):
        self.base = [adb] + (["-s", serial] if serial else [])

    def dump(self) -> Layout:
        try:
            # Dump to the phone's tmp folder and print it; nothing is left on shared storage.
            cmd = "uiautomator dump /data/local/tmp/lsg.xml >/dev/null && cat /data/local/tmp/lsg.xml; " \
                  "rm -f /data/local/tmp/lsg.xml"
            out = subprocess.run(self.base + ["exec-out", "sh", "-c", cmd], capture_output=True, timeout=20)
            return parse_layout(out.stdout.decode("utf-8", "replace"))
        except (subprocess.TimeoutExpired, OSError):
            return Layout("none", 0, 0, [])


# ---------------------------------------------------------------------------------------------------------------
# Windows overlay (Tk + Win32, standard library only)
# ---------------------------------------------------------------------------------------------------------------

def run_windows(phone: Phone, title: str | None, interval: float) -> None:
    import ctypes
    from ctypes import wintypes
    import tkinter as tk

    user32 = ctypes.windll.user32
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # per-monitor: Tk and Win32 agree on pixels
    except Exception:
        user32.SetProcessDPIAware()

    def scrcpy_window():
        """The scrcpy window: by title if given, else the first visible window of a scrcpy.exe process."""
        if title:
            h = user32.FindWindowW(None, title)
            return h or None
        pids = set()
        snap = subprocess.run(["tasklist", "/fi", "imagename eq scrcpy.exe", "/fo", "csv", "/nh"],
                              capture_output=True, text=True).stdout
        for line in snap.splitlines():
            parts = [p.strip('"') for p in line.split('","')]
            if len(parts) > 1 and parts[1].isdigit():
                pids.add(int(parts[1]))
        found = []

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def cb(hwnd, _):
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value in pids and user32.IsWindowVisible(hwnd) and user32.GetWindowTextLengthW(hwnd) > 0:
                found.append(hwnd)
            return True
        user32.EnumWindows(cb, 0)
        return found[0] if found else None

    def client_rect(hwnd):
        r = wintypes.RECT()
        user32.GetClientRect(hwnd, ctypes.byref(r))
        p = wintypes.POINT(0, 0)
        user32.ClientToScreen(hwnd, ctypes.byref(p))
        return p.x, p.y, r.right - r.left, r.bottom - r.top

    # The see-through colour: near-black, so anti-aliased text edges blend into the black lock screen.
    key = "#010101"
    root = tk.Tk()
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.attributes("-transparentcolor", key)
    root.configure(bg=key)
    canvas = tk.Canvas(root, bg=key, highlightthickness=0)
    canvas.pack(fill="both", expand=True)
    root.update_idletasks()
    hwnd_overlay = int(root.wm_frame(), 16)
    GWL_EXSTYLE = -20
    style = user32.GetWindowLongW(hwnd_overlay, GWL_EXSTYLE)
    # layered + click-through + no taskbar button + never takes focus
    user32.SetWindowLongW(hwnd_overlay, GWL_EXSTYLE, style | 0x80000 | 0x20 | 0x80 | 0x8000000)

    state = {"layout": Layout("none", 0, 0, []), "geom": None, "drawn": None}
    lock = threading.Lock()

    def poll():
        while True:
            lay = phone.dump()
            with lock:
                state["layout"] = lay
            time.sleep(interval)
    threading.Thread(target=poll, daemon=True).start()

    def tick():
        h = scrcpy_window()
        if not h:
            root.destroy()
            return
        if user32.IsIconic(h):
            root.withdraw()
        else:
            x, y, w, hgt = client_rect(h)
            geom = f"{w}x{hgt}+{x}+{y}"
            if geom != state["geom"]:
                root.geometry(geom)
                state["geom"] = geom
            root.deiconify()
            root.attributes("-topmost", True)
            with lock:
                lay = state["layout"]
            sig = (geom, lay.to_json())
            if sig != state["drawn"]:
                draw(canvas, lay, w, hgt)
                state["drawn"] = sig
        root.after(250, tick)

    root.after(100, tick)
    root.mainloop()


def draw(canvas, lay: Layout, w: int, h: int) -> None:
    canvas.delete("all")
    if lay.kind == "none" or not lay.width:
        return
    # scrcpy keeps the phone's shape and centres it in the window.
    s = min(w / lay.width, h / lay.height)
    ox, oy = (w - lay.width * s) / 2, (h - lay.height * s) / 2
    yellow, black = "#ffd400", "#000000"
    if lay.kind == "password":
        k = lay.keys[0]
        canvas.create_rectangle(ox + k.x * s, oy + k.y * s, ox + (k.x + k.w) * s, oy + (k.y + k.h) * s,
                                outline=yellow, width=3)
        canvas.create_text(w / 2, oy + (k.y + k.h) * s + 30, text="Password: type it on your keyboard, then Enter",
                           fill=yellow, font=("Segoe UI", 12, "bold"))
        return
    for k in lay.keys:
        cx, cy = ox + (k.x + k.w / 2) * s, oy + (k.y + k.h / 2) * s
        r = max(8.0, min(k.w, k.h) * s * 0.45)
        if lay.kind == "pattern":
            r = max(6.0, r * 0.35)
        canvas.create_oval(cx - r, cy - r, cx + r, cy + r, outline=yellow, width=max(2, int(r / 12)))
        if k.label:
            size = int(r * (0.8 if len(k.label) == 1 else 0.45))
            for dx, dy in ((-2, 0), (2, 0), (0, -2), (0, 2)):
                canvas.create_text(cx + dx, cy + dy, text=k.label, fill=black, font=("Segoe UI", size, "bold"))
            canvas.create_text(cx, cy, text=k.label, fill=yellow, font=("Segoe UI", size, "bold"))


# ---------------------------------------------------------------------------------------------------------------
# macOS overlay (small Swift program; layouts are sent to it as JSON lines on stdin)
# ---------------------------------------------------------------------------------------------------------------

def run_macos(phone: Phone, title: str | None, interval: float) -> None:
    src = os.path.join(HERE, "macos", "Overlay.swift")
    cache = os.path.join(os.path.expanduser("~/Library/Caches"), "scrcpy-lockscreen-guide")
    os.makedirs(cache, exist_ok=True)
    binary = os.path.join(cache, "overlay")
    if not os.path.exists(binary) or os.path.getmtime(binary) < os.path.getmtime(src):
        if not shutil.which("swiftc"):
            sys.exit("swiftc not found: install the Xcode command line tools (xcode-select --install)")
        print("Building the overlay (first run only)...", file=sys.stderr)
        subprocess.run(["swiftc", "-O", src, "-o", binary], check=True)
    args = [binary] + (["--title", title] if title else [])
    proc = subprocess.Popen(args, stdin=subprocess.PIPE, text=True)
    try:
        last = None
        while proc.poll() is None:
            j = phone.dump().to_json()
            if j != last:
                proc.stdin.write(j + "\n")
                proc.stdin.flush()
                last = j
            time.sleep(interval)
    except (BrokenPipeError, KeyboardInterrupt):
        pass
    finally:
        if proc.poll() is None:
            proc.terminate()


def main() -> None:
    ap = argparse.ArgumentParser(description="Show where the lock-screen buttons are on a black scrcpy window.")
    ap.add_argument("-s", "--serial", help="device serial (as in `adb devices`), if several are connected")
    ap.add_argument("--title", help="scrcpy window title, if several scrcpy windows are open")
    ap.add_argument("--interval", type=float, default=2.0, help="seconds between layout reads (default 2)")
    ap.add_argument("--once", action="store_true", help="print the detected layout as JSON and exit")
    a = ap.parse_args()
    phone = Phone(find_adb(), a.serial)
    if a.once:
        print(phone.dump().to_json())
        return
    system = platform.system()
    if system == "Windows":
        run_windows(phone, a.title, a.interval)
    elif system == "Darwin":
        run_macos(phone, a.title, a.interval)
    else:
        sys.exit("The overlay supports Windows and macOS for now; --once works everywhere.")


if __name__ == "__main__":
    main()
