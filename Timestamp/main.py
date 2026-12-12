"""Timestamp (EverForgeLabs) - stamp a folder of photos with place, GPS and time.

Three simple screens, large text, dark theme:
  1. Drag a folder here (named like "Tulsa 36.153982,-95.992775")
  2. Check the details, press  Stamp my photos
  3. "Your photos are ready" -> Open folder  (saved on the Desktop)
"""

from __future__ import annotations

import json
import os
import random
import re
import subprocess
import sys
import threading
import tkinter as tk
from datetime import datetime
from tkinter import filedialog

import stamper

try:
    from tkinterdnd2 import DND_FILES, TkinterDnD

    DND_OK = True
except Exception:  # pragma: no cover
    DND_OK = False

APP_NAME = "Timestamp"
# characters Windows does not allow in folder names (angle brackets as chr codes)
BAD_NAME_CHARS = "[" + chr(60) + chr(62) + r':"/\\|?*' + "]"
SETTINGS_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "EverforgeTimestamp")
SETTINGS_FILE = os.path.join(SETTINGS_DIR, "settings.json")

# ---- look ----
BG = "#1e1f22"
PANEL = "#2a2c30"
PANEL_HI = "#34373c"
TEXT = "#f2f2f2"
MUTED = "#b5b8bd"
GOLD = "#e6c332"
GOLD_DARK = "#c9a91f"
GREEN = "#4cc38a"
RED = "#ff7b72"
FONT = "Segoe UI"


def EV(name: str) -> str:
    """Tk event name, e.g. EV("Enter") -> the Enter event (angle brackets added)."""
    return chr(60) + name + chr(62)


def F(size, weight="normal"):
    return (FONT, size, weight)


def load_settings() -> dict:
    try:
        with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_settings(values: dict) -> None:
    try:
        os.makedirs(SETTINGS_DIR, exist_ok=True)
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(values, f, indent=2)
    except Exception:
        pass


def desktop_dir() -> str:
    """The Desktop the user sees: where Timestamp.exe sits if that is a
    folder named Desktop, else the Windows Desktop, else ~/Desktop."""
    if getattr(sys, "frozen", False):
        here = os.path.dirname(os.path.abspath(sys.executable))
        if os.path.basename(here).lower() == "desktop" and os.path.isdir(here):
            return here
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
            # CSIDL_DESKTOPDIRECTORY = 0x10 (follows OneDrive redirection)
            if ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, buf) == 0 and os.path.isdir(buf.value):
                return buf.value
        except Exception:
            pass
    d = os.path.join(os.path.expanduser("~"), "Desktop")
    return d if os.path.isdir(d) else os.path.expanduser("~")


def unique_dir(path: str) -> str:
    if not os.path.exists(path):
        return path
    k = 2
    while os.path.exists(f"{path} ({k})"):
        k += 1
    return f"{path} ({k})"


def parse_coords_text(s: str):
    s = s.strip()
    if not s:
        return None
    m = re.match(r"^\s*([+-]?\d+(?:\.\d+)?)\s*[,;\s]\s*([+-]?\d+(?:\.\d+)?)\s*$", s)
    if not m:
        raise ValueError("GPS should look like:  36.153982, -95.992775")
    lat, lon = float(m.group(1)), float(m.group(2))
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError("Those GPS numbers are out of range.")
    return lat, lon


def parse_start(date_s: str, time_s: str) -> datetime:
    date_s, time_s = date_s.strip(), time_s.strip().upper().replace(".", "")
    for fmt in ("%m/%d/%Y", "%m/%d/%y", "%Y-%m-%d"):
        try:
            d = datetime.strptime(date_s, fmt)
            break
        except ValueError:
            continue
    else:
        raise ValueError("Date should look like:  12/1/2026")
    for fmt in ("%I:%M %p", "%I:%M%p", "%H:%M", "%I %p", "%I%p"):
        try:
            t = datetime.strptime(time_s, fmt)
            break
        except ValueError:
            continue
    else:
        raise ValueError("Times should look like:  8:05 AM  or  5:00 PM")
    return d.replace(hour=t.hour, minute=t.minute, second=0)


def time_text(t: datetime) -> str:
    return f"{t.hour % 12 or 12}:{t.minute:02d} {'AM' if t.hour < 12 else 'PM'}"


class BigButton(tk.Label):
    """Flat, large, high-contrast button that looks the same on every PC."""

    def __init__(self, master, text, command, primary=True, size=20, **kw):
        self.bg = GOLD if primary else PANEL_HI
        self.bg_hover = GOLD_DARK if primary else "#43474d"
        fg = "#151515" if primary else TEXT
        super().__init__(master, text=text, bg=self.bg, fg=fg, font=F(size, "bold"),
                         padx=28, pady=12, cursor="hand2", **kw)
        self.command = command
        self.bind(EV("Button-1"), lambda e: self.command())
        self.bind(EV("Enter"), lambda e: self.config(bg=self.bg_hover))
        self.bind(EV("Leave"), lambda e: self.config(bg=self.bg))


class App:
    def __init__(self, root: tk.Tk, initial_folder: str | None):
        self.root = root
        self.settings = load_settings()
        self.scan: stamper.FolderScan | None = None
        self.busy = False

        root.title("Timestamp")
        root.configure(bg=BG)
        root.geometry("880x780")
        root.minsize(780, 720)
        try:
            root.iconbitmap(stamper.resource_path("icon.ico"))
        except Exception:
            pass
        if DND_OK:
            root.drop_target_register(DND_FILES)
            root.dnd_bind(EV(EV("Drop")), self.on_drop)

        header = tk.Frame(root, bg=BG)
        header.pack(fill="x", padx=30, pady=(22, 0))
        tk.Label(header, text="Timestamp", bg=BG, fg=GOLD, font=F(30, "bold")).pack(side="left")
        tk.Label(header, text="  by EverForgeLabs", bg=BG, fg=MUTED, font=F(14)).pack(side="left", pady=(14, 0))

        self.body = tk.Frame(root, bg=BG)
        self.body.pack(fill="both", expand=True, padx=30, pady=20)

        if initial_folder:
            root.after(50, lambda: self.load_folder(initial_folder))
        else:
            self.show_drop()

    # ------------------------------------------------------------ helpers ----
    def clear(self):
        for w in self.body.winfo_children():
            w.destroy()

    def step(self, n, text):
        tk.Label(self.body, text=f"Step {n} of 2", bg=BG, fg=MUTED, font=F(14)).pack(anchor="w")
        tk.Label(self.body, text=text, bg=BG, fg=TEXT, font=F(22, "bold"),
                 justify="left").pack(anchor="w", pady=(0, 14))

    # ------------------------------------------------------- screen 1 -------
    def show_drop(self, error: str | None = None):
        self.clear()
        self.step(1, "Drag your photo folder into the box")
        zone = tk.Frame(self.body, bg=PANEL, highlightthickness=3,
                        highlightbackground=GOLD, cursor="hand2")
        zone.pack(fill="both", expand=True)
        inner = tk.Frame(zone, bg=PANEL)
        inner.place(relx=0.5, rely=0.5, anchor="center")
        tk.Label(inner, text="Drop folder here", bg=PANEL, fg=GOLD, font=F(30, "bold")).pack()
        tk.Label(inner, text="Name the folder with the place, GPS, date and start time:",
                 bg=PANEL, fg=TEXT, font=F(16)).pack(pady=(18, 4))
        tk.Label(inner, text="Tulsa 36.153982,-95.992775 12-1-26 9am", bg=PANEL_HI, fg=GOLD,
                 font=(FONT, 18, "bold"), padx=14, pady=6).pack()
        tk.Label(inner, text="(date and time are optional, you can also type them on the next screen)",
                 bg=PANEL, fg=MUTED, font=F(12)).pack(pady=(6, 0))
        tk.Label(inner, text="or click here to choose a folder", bg=PANEL, fg=MUTED,
                 font=F(14, "underline")).pack(pady=(22, 0))
        for w in (zone, inner, *inner.winfo_children()):
            w.bind(EV("Button-1"), lambda e: self.browse())
            if DND_OK:
                w.drop_target_register(DND_FILES)
                w.dnd_bind(EV(EV("Drop")), self.on_drop)
        if error:
            tk.Label(self.body, text=error, bg=BG, fg=RED, font=F(15), wraplength=740,
                     justify="left").pack(anchor="w", pady=(12, 0))

    def on_drop(self, event):
        if self.busy:
            return
        paths = self.root.tk.splitlist(event.data)
        if paths:
            p = paths[0]
            if os.path.isfile(p):
                p = os.path.dirname(p)
            self.load_folder(p)

    def browse(self):
        if self.busy:
            return
        p = filedialog.askdirectory(title="Choose your photo folder")
        if p:
            self.load_folder(p)

    def load_folder(self, folder: str):
        if not os.path.isdir(folder):
            self.show_drop("That was not a folder. Please drag a folder, not single photos.")
            return
        self.root.config(cursor="watch")
        self.root.update()
        try:
            scan = stamper.scan_folder(folder)
        finally:
            self.root.config(cursor="")
        if not scan.photos:
            self.show_drop(f'No photos were found in "{os.path.basename(folder)}". Try another folder.')
            return
        self.scan = scan
        self.show_confirm()

    # ------------------------------------------------------- screen 2 -------
    def show_confirm(self):
        scan = self.scan
        self.clear()
        self.step(2, "Check the details, then press Stamp")

        coords, src = scan.coords, scan.coords_source
        if coords is None:
            saved = self.settings.get("places", {}).get(scan.place.lower())
            if saved:
                coords, src = tuple(saved), "used last time"

        day = scan.folder_date or scan.first_photo_time or datetime.now()
        hh, mm = scan.folder_time or stamper.default_day_start()
        start = day.replace(hour=hh, minute=mm, second=0, microsecond=0)

        card = tk.Frame(self.body, bg=PANEL, padx=24, pady=18)
        card.pack(fill="x")
        card.columnconfigure(1, weight=1)

        self.place_var = tk.StringVar(value=scan.place)
        self.gps_var = tk.StringVar(value=stamper.format_coords(*coords) if coords else "")
        self.date_var = tk.StringVar(value=f"{start.month}/{start.day}/{start.year}")
        self.time_var = tk.StringVar(value=time_text(start))
        self.end_var = tk.StringVar(value=self.settings.get("day_end", "5:00 PM"))

        def row(r, label, var, width=None, hint=None):
            tk.Label(card, text=label, bg=PANEL, fg=MUTED, font=F(15)).grid(row=r, column=0, sticky="w", pady=6, padx=(0, 16))
            e = tk.Entry(card, textvariable=var, font=F(17), bg=PANEL_HI, fg=TEXT,
                         insertbackground=TEXT, relief="flat", width=width or 28)
            e.grid(row=r, column=1, sticky="w", ipady=5)
            if hint:
                tk.Label(card, text=hint, bg=PANEL, fg=MUTED, font=F(12)).grid(row=r, column=2, sticky="w", padx=10)
            return e

        tk.Label(card, text=f"{len(scan.photos)} photos in  \"{os.path.basename(scan.folder)}\"",
                 bg=PANEL, fg=TEXT, font=F(16, "bold")).grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 8))
        row(1, "Place", self.place_var)
        row(2, "GPS", self.gps_var, hint=("from folder name" if src == "folder name" else src) if coords else "not found - type it")
        row(3, "Date", self.date_var, width=12)
        row(4, "First photo at", self.time_var, width=12)
        row(5, "Last photo by", self.end_var, width=12)
        tk.Label(card, text="Photos are spread through the day in order, at least 2 minutes apart.\n"
                            "GPS moves a few feet from photo to photo.", justify="left",
                 bg=PANEL, fg=MUTED, font=F(13)).grid(row=6, column=0, columnspan=3, sticky="w", pady=(10, 0))

        self.msg = tk.Label(self.body, text="", bg=BG, fg=RED, font=F(15), wraplength=740, justify="left")
        self.msg.pack(anchor="w", pady=(10, 0))

        btns = tk.Frame(self.body, bg=BG)
        btns.pack(side="bottom", fill="x", pady=(10, 0))
        BigButton(btns, "Stamp my photos", self.start, primary=True, size=22).pack(side="right")
        BigButton(btns, "Back", self.show_drop, primary=False, size=16).pack(side="left")

    def start(self):
        if self.busy:
            return
        try:
            place = self.place_var.get().strip()
            if not place:
                raise ValueError("Please type the place name.")
            coords = parse_coords_text(self.gps_var.get())
            if coords is None:
                raise ValueError("Please type the GPS, or add it to the folder name.")
            start = parse_start(self.date_var.get(), self.time_var.get())
            end = parse_start(self.date_var.get(), self.end_var.get())
            if end <= start:
                raise ValueError("\"Last photo by\" must be later than the first photo time.")
        except ValueError as e:
            self.msg.config(text=str(e))
            return
        self.settings["day_end"] = self.end_var.get().strip()
        self.settings.setdefault("places", {})[place.lower()] = list(coords)
        save_settings(self.settings)

        safe = re.sub(BAD_NAME_CHARS, "", place).strip() or "Photos"
        out_dir = unique_dir(os.path.join(desktop_dir(), f"{safe} - Timestamped"))
        photos = list(self.scan.photos)
        times = stamper.make_workday_schedule(len(photos), start, end)
        self.busy = True
        self.show_working(len(photos))
        threading.Thread(target=self.work, args=(photos, times, place, coords, out_dir), daemon=True).start()

    # ------------------------------------------------------- working --------
    def show_working(self, n):
        self.clear()
        tk.Label(self.body, text="Stamping your photos...", bg=BG, fg=TEXT, font=F(24, "bold")).pack(pady=(80, 20))
        self.bar_bg = tk.Frame(self.body, bg=PANEL_HI, height=28, width=600)
        self.bar_bg.pack()
        self.bar_bg.pack_propagate(False)
        self.bar = tk.Frame(self.bar_bg, bg=GOLD, height=28, width=0)
        self.bar.place(x=0, y=0, relheight=1, width=0)
        self.count = tk.Label(self.body, text=f"0 of {n}", bg=BG, fg=MUTED, font=F(16))
        self.count.pack(pady=12)

    def work(self, photos, times, place, coords, out_dir):
        os.makedirs(out_dir, exist_ok=True)
        font = stamper.find_font_path()
        errors, used = [], set()
        # each photo gets its own GPS a couple of feet from the base point
        spots = stamper.jitter_series(coords, len(photos), random.Random())
        for i, (src, when, spot) in enumerate(zip(photos, times, spots), 1):
            name = stamper.output_name(src)
            base, ext = os.path.splitext(name)
            k = 2
            while name.lower() in used:
                name = f"{base}_{k}{ext}"
                k += 1
            used.add(name.lower())
            try:
                stamper.save_stamped(src, os.path.join(out_dir, name), when, place, spot, font)
            except Exception as e:
                errors.append(f"{os.path.basename(src)} ({e})")
            self.root.after(0, self.tick, i, len(photos))
        self.root.after(0, self.show_done, out_dir, len(photos) - len(errors), errors, times)

    def tick(self, i, n):
        self.bar.place_configure(width=int(600 * i / n))
        self.count.config(text=f"{i} of {n}")

    # ------------------------------------------------------- done -----------
    def show_done(self, out_dir, ok, errors, times):
        self.busy = False
        self.clear()
        tk.Label(self.body, text="Done! Your photos are ready", bg=BG, fg=GREEN, font=F(28, "bold")).pack(anchor="w", pady=(10, 6))
        tk.Label(self.body, text=f"{ok} stamped photos were saved on your Desktop in the folder:",
                 bg=BG, fg=TEXT, font=F(16)).pack(anchor="w")
        tk.Label(self.body, text=os.path.basename(out_dir), bg=PANEL, fg=GOLD, font=F(20, "bold"),
                 padx=14, pady=8).pack(anchor="w", pady=(10, 4))
        tk.Label(self.body, text=out_dir, bg=BG, fg=MUTED, font=F(12), wraplength=780,
                 justify="left").pack(anchor="w", pady=(0, 10))
        tk.Label(self.body, text="The folder is on your Desktop. Click \"Open my photos\" to look at them.",
                 bg=BG, fg=TEXT, font=F(14)).pack(anchor="w", pady=(0, 8))
        if times:
            tk.Label(self.body, text=f"Times: {stamper.format_time(times[0])}  to  {stamper.format_time(times[-1])}",
                     bg=BG, fg=MUTED, font=F(14)).pack(anchor="w")
        if errors:
            tk.Label(self.body, text=f"{len(errors)} file(s) could not be opened: " + ", ".join(errors[:3]),
                     bg=BG, fg=RED, font=F(13), wraplength=740, justify="left").pack(anchor="w", pady=(8, 0))
        btns = tk.Frame(self.body, bg=BG)
        btns.pack(side="bottom", fill="x")
        BigButton(btns, "Open my photos", lambda: self.open_dir(out_dir), primary=True, size=22).pack(side="right")
        BigButton(btns, "Do another folder", self.show_drop, primary=False, size=16).pack(side="left")

    @staticmethod
    def open_dir(path):
        try:
            if sys.platform == "win32":
                os.startfile(path)
            else:
                subprocess.Popen(["xdg-open", path])
        except Exception:
            pass


def main():
    if sys.platform == "win32":
        try:  # crisp text on high-DPI screens
            import ctypes

            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    initial = None
    for a in sys.argv[1:]:
        if os.path.isdir(a):
            initial = a
            break
        if os.path.isfile(a):
            initial = os.path.dirname(a)
            break
    root = TkinterDnD.Tk() if DND_OK else tk.Tk()
    App(root, initial)
    root.mainloop()


if __name__ == "__main__":
    main()
