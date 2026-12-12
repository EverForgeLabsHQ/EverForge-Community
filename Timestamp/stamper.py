"""Core logic for Timestamp by EverForgeLabs.

Draws a timestamp in the bottom-left corner of each photo, laid out like a
GPS timestamp camera app:

    Place name
    +36.153982,-95.992775
    12/1/26, 10:09 AM

Layout values were measured from two reference photos (see the style
section below). Portrait photos follow the Rome example, square and
landscape photos follow the Kansas City example.
"""

from __future__ import annotations

import math
import os
import random
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from PIL import Image, ImageDraw, ImageFont, ImageOps

try:  # iPhone photos (.heic) support
    from pillow_heif import register_heif_opener

    register_heif_opener()
    HEIF_OK = True
except Exception:  # pragma: no cover
    HEIF_OK = False

# ---------------------------------------------------------------- style ----
# Measured from two reference photos:
#   Kansas City (square)   720 x 720  -> em 33.9 px = 4.71% of the short side
#   Rome (portrait 3:4)   1320 x 1759 -> em 53 px   = 4.02% of the width
# In both, the left and bottom margins are 1.06 em and the box hugs the text.
EM_FRACTION_PORTRAIT = 53 / 1320
EM_FRACTION_LANDSCAPE = 33.9 / 720  # square and landscape photos
MARGIN_EM = 1.06
BOX_RIGHT_PAD_EM = 0.05
LINE_HEIGHT_EM = 1.15
TRACKING_EM = 0.012  # slight extra letter spacing seen in the references
TEXT_RGB = (229, 194, 62)
BOX_RGB = (202, 191, 179)
BOX_ALPHA = 0.28

SUPERSAMPLE = 3  # text is drawn 3x larger, then shrunk, for smooth edges
MIN_SHORT_SIDE = 1500  # smaller photos are enlarged before stamping
MAX_UPSCALE = 8
JPEG_OPTS = dict(quality=95, subsampling=0, optimize=True)  # 4:4:4 keeps gold edges crisp

PHOTO_EXTS = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp", ".bmp", ".tif", ".tiff"}

OUTPUT_SUBFOLDER = "Stamped"

# A few known places used when the folder name has no coordinates and the
# photos carry no GPS. Users can type any coordinates in the app instead.
KNOWN_PLACES = {
    "tulsa": (36.153982, -95.992775),
    "kansas city": (39.100845, -94.581058),
}


def resource_path(rel: str) -> str:
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, rel)


def find_font_path() -> str:
    windir = os.environ.get("WINDIR", r"C:\Windows")
    for p in (os.path.join(windir, "Fonts", "arial.ttf"),):
        if os.path.exists(p):
            return p
    return resource_path(os.path.join("fonts", "LiberationSans-Regular.ttf"))


# ------------------------------------------------------- folder parsing ----
_COORD_RE = re.compile(
    r"([+-]?\d{1,2}(?:\.\d+)?)\s*[,;\s_]\s*([+-]?\d{1,3}(?:\.\d+)?)"
)
# Windows folder names can't hold "/" or ":", so dates use - . or _
_DATE_US_RE = re.compile(r"(?:^|(?<=[^\d.]))(\d{1,2})[-._](\d{1,2})[-._](\d{4}|\d{2})(?=[^\d.]|$)")
_DATE_ISO_RE = re.compile(r"(?:^|(?<=[^\d.]))(\d{4})[-._](\d{1,2})[-._](\d{1,2})(?=[^\d.]|$)")
_TIME_RE = re.compile(r"(?:^|(?<=[^\d.]))(\d{1,2})(?:[.\-h ]?(\d{2}))?\s*([ap])\.?m?\.?(?=[^a-z]|$)", re.I)


@dataclass
class FolderInfo:
    place: str
    coords: tuple[float, float] | None = None
    date: datetime | None = None  # date only (midnight)
    time: tuple[int, int] | None = None  # (hour24, minute)


def parse_folder_info(name: str) -> FolderInfo:
    """Read place, GPS, date and start time from a folder name.

    'Tulsa 36.153982,-95.992775 12-1-26 9-05am' ->
        place 'Tulsa', coords, date 2026-12-01, time 09:05
    Every part except the place is optional and can be in any order.
    """
    rest = name
    date = None
    m = _DATE_ISO_RE.search(rest)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    else:
        m = _DATE_US_RE.search(rest)
        if m:
            mo, d, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
            y = y + 2000 if y < 100 else y
    if m:
        try:
            date = datetime(y, mo, d)
            rest = rest[: m.start()] + " " + rest[m.end():]
        except ValueError:
            date = None

    tm = None
    m = _TIME_RE.search(rest)
    if m:
        hh, mm, ap = int(m.group(1)), int(m.group(2) or 0), m.group(3).lower()
        if 1 <= hh <= 12 and mm < 60:
            hh = hh % 12 + (12 if ap == "p" else 0)
            tm = (hh, mm)
            rest = rest[: m.start()] + " " + rest[m.end():]

    coords = None
    for m in _COORD_RE.finditer(rest):
        lat, lon = float(m.group(1)), float(m.group(2))
        if -90 <= lat <= 90 and -180 <= lon <= 180 and ("." in m.group(1) or "." in m.group(2)):
            coords = (lat, lon)
            rest = rest[: m.start()] + " " + rest[m.end():]
            break

    place = re.sub(r"[\s_,;()\[\]]+", " ", rest)
    place = re.sub(r"(\s-\s*)+$|^(\s*-\s)+", "", place)
    # drop leftover bits with no letters (e.g. ".72126" stuck to the GPS)
    words = [w for w in place.split() if re.search(r"[^\W\d_]", w)]
    place = " ".join(words).strip(" -.") or name.strip()
    if place == place.lower():  # "tulsa" -> "Tulsa"
        place = place.title()
    return FolderInfo(place, coords, date, tm)


def parse_folder_name(name: str) -> tuple[str, tuple[float, float] | None]:
    info = parse_folder_info(name)
    return info.place, info.coords


def format_coords(lat: float, lon: float) -> str:
    return f"{lat:+.6f},{lon:+.6f}"


JITTER_MIN_M = 0.5  # each photo's GPS is moved 0.5-2 m (about 1.5-6.5 ft)
JITTER_MAX_M = 2.0


def jitter_coords(lat: float, lon: float, rng: random.Random | None = None,
                  previous: tuple[float, float] | None = None) -> tuple[float, float]:
    """A point a couple of feet from (lat, lon), rounded to 6 decimals.

    Never returns the same 6-decimal pair as `previous`."""
    rng = rng or random.Random()
    for _ in range(100):
        d = rng.uniform(JITTER_MIN_M, JITTER_MAX_M)
        a = rng.uniform(0, 2 * math.pi)
        dlat = d * math.cos(a) / 111320
        dlon = d * math.sin(a) / (111320 * max(0.01, math.cos(math.radians(lat))))
        p = (round(lat + dlat, 6), round(lon + dlon, 6))
        if p != previous and p != (round(lat, 6), round(lon, 6)):
            return p
    return p


def jitter_series(coords: tuple[float, float], n: int,
                  rng: random.Random | None = None) -> list[tuple[float, float]]:
    """One jittered GPS point per photo, no two in a row the same."""
    rng = rng or random.Random()
    out, prev = [], None
    for _ in range(n):
        prev = jitter_coords(*coords, rng=rng, previous=prev)
        out.append(prev)
    return out


def format_time(dt: datetime) -> str:
    h = dt.hour % 12 or 12
    ampm = "AM" if dt.hour < 12 else "PM"
    return f"{dt.month}/{dt.day}/{dt.year % 100:02d}, {h}:{dt.minute:02d} {ampm}"


# ------------------------------------------------------------ photo info ----
def _exif_datetime(img: Image.Image) -> datetime | None:
    try:
        ex = img.getexif()
        sub = ex.get_ifd(0x8769)
        raw = sub.get(36867) or ex.get(306)
        if raw:
            return datetime.strptime(str(raw).strip("\x00 "), "%Y:%m:%d %H:%M:%S")
    except Exception:
        pass
    return None


def _exif_gps(img: Image.Image) -> tuple[float, float] | None:
    try:
        gps = img.getexif().get_ifd(0x8825)
        if not gps or 2 not in gps or 4 not in gps:
            return None

        def conv(v):
            d, m, s = (float(x) for x in v)
            return d + m / 60 + s / 3600

        lat = conv(gps[2]) * (-1 if gps.get(1) == "S" else 1)
        lon = conv(gps[4]) * (-1 if gps.get(3) == "W" else 1)
        return lat, lon
    except Exception:
        return None


def list_photos(folder: str) -> list[str]:
    out = []
    for n in os.listdir(folder):
        p = os.path.join(folder, n)
        if os.path.isfile(p) and os.path.splitext(n)[1].lower() in PHOTO_EXTS:
            out.append(p)
    return out


@dataclass
class FolderScan:
    folder: str
    place: str
    coords: tuple[float, float] | None
    coords_source: str  # "folder name" / "photo GPS" / "known place" / ""
    photos: list[str]
    first_photo_time: datetime | None
    folder_date: datetime | None = None
    folder_time: tuple[int, int] | None = None


def scan_folder(folder: str) -> FolderScan:
    folder = os.path.normpath(folder)
    info = parse_folder_info(os.path.basename(folder))
    place, coords = info.place, info.coords
    source = "folder name" if coords else ""
    photos = list_photos(folder)
    times: dict[str, datetime | None] = {}
    photo_gps = None
    for p in photos:
        try:
            with Image.open(p) as im:
                times[p] = _exif_datetime(im)
                if photo_gps is None:
                    photo_gps = _exif_gps(im)
        except Exception:
            times[p] = None
    # order: camera time when present, then file name
    photos.sort(key=lambda p: (times.get(p) or datetime.max, os.path.basename(p).lower()))
    if coords is None and photo_gps:
        coords, source = photo_gps, "photo GPS"
    if coords is None and place.lower() in KNOWN_PLACES:
        coords, source = KNOWN_PLACES[place.lower()], "known place"
    known = [t for t in times.values() if t]
    return FolderScan(folder, place, coords, source, photos, min(known) if known else None,
                      info.date, info.time)


# ------------------------------------------------------------- schedule ----
MIN_GAP_MIN = 2


def make_workday_schedule(n: int, start: datetime, end: datetime,
                          seed: int | None = None) -> list[datetime]:
    """Times for n photos between start and end, like a real work day.

    * whole-minute gaps, never less than 2 minutes apart
    * mostly short gaps (2-6 min) in little bursts, some 8-15 min, a few long
      breaks; the long breaks stretch so the photos spread across the day
    * the last photo lands somewhere in the final part of the day, before end
    """
    rng = random.Random(seed)
    start = start.replace(second=0, microsecond=0)
    if n <= 0:
        return []
    span = max(0, int((end - start).total_seconds() // 60))
    if n == 1:
        return [start.replace(second=rng.randint(0, 59))]

    gaps, kinds = [], []
    for i in range(n - 1):
        r = rng.random()
        if i < 2 or r < 0.6:  # the day starts with a quick burst of photos
            gaps.append(rng.randint(2, 6)); kinds.append("short")
        elif r < 0.88:
            gaps.append(rng.randint(8, 15)); kinds.append("mid")
        else:
            gaps.append(rng.randint(20, 45)); kinds.append("long")

    min_total = MIN_GAP_MIN * (n - 1)
    if span <= min_total:  # too many photos for the day: just keep 2 min apart
        gaps = [MIN_GAP_MIN] * (n - 1)
    else:
        # spread over most of the day, but a handful of photos shouldn't
        # have hours between them (about 40 min per gap at most on average)
        target = int(min(span * rng.uniform(0.82, 0.96), (n - 1) * rng.uniform(30, 40)))
        target = max(target, min_total)
        total = sum(gaps)
        if total > target:  # squeeze: shrink the part above 2 min evenly
            extra = total - min_total
            keep = (target - min_total) / extra if extra else 0
            gaps = [MIN_GAP_MIN + int((g - MIN_GAP_MIN) * keep) for g in gaps]
        else:  # stretch: breaks grow first (max ~75 min), then the rest
            spare = target - total
            caps = [rng.randint(50, 85) for _ in gaps]  # each break has its own limit
            for pool, big in ((("long", "mid"), False), (("long", "mid", "short"), False),
                              (("long", "mid", "short"), True)):
                cap = (lambda i: 10 ** 6) if big else (lambda i: caps[i])
                # keep the opening burst (first photos of the morning) tight
                idx = [i for i, k in enumerate(kinds)
                       if k in pool and gaps[i] < cap(i) and (big or k != "short" or i >= 3)]
                while spare > 0 and idx:
                    i = rng.choice(idx)
                    add = min(spare, cap(i) - gaps[i], rng.randint(1, 8))
                    gaps[i] += add
                    spare -= add
                    if gaps[i] >= cap(i):
                        idx.remove(i)
                if spare <= 0:
                    break

    out, t = [], start
    for i in range(n):
        if i:
            t = t + timedelta(minutes=gaps[i - 1])
        out.append(t.replace(second=rng.randint(0, 59)))
    return out


def default_day_start(rng: random.Random | None = None) -> tuple[int, int]:
    """8:00 to 8:10 AM."""
    rng = rng or random.Random()
    return 8, rng.randint(0, 10)


# --------------------------------------------------------------- render ----
def stamp_image(img: Image.Image, lines: list[str], font_path: str | None = None) -> Image.Image:
    img = ImageOps.exif_transpose(img)
    if img.mode not in ("RGB", "RGBA"):
        img = img.convert("RGB")
    # Small photos (e.g. ones shrunk when shared from a phone) are enlarged
    # first, so the stamp is drawn with enough pixels to stay sharp.
    short = min(img.size)
    if short < MIN_SHORT_SIDE:
        k = min(MAX_UPSCALE, -(-MIN_SHORT_SIDE // short))
        img = img.resize((img.width * k, img.height * k), Image.LANCZOS)
    base = img.convert("RGBA")
    w, h = base.size
    if h > w:  # portrait, like the Rome example
        size = max(8, round(EM_FRACTION_PORTRAIT * w))
    else:  # square / landscape, like the Kansas City example
        size = max(8, round(EM_FRACTION_LANDSCAPE * h))

    # Measure at 1x, then draw the box and text at SS x size on their own
    # layer and shrink it back down: smooth letter edges, exact spacing.
    font = ImageFont.truetype(font_path or find_font_path(), size)
    ascent, descent = font.getmetrics()
    line_h = LINE_HEIGHT_EM * size
    margin = MARGIN_EM * size
    track = TRACKING_EM * size

    def line_width(s: str) -> float:
        return font.getlength(s) + track * max(0, len(s) - 1)

    text_w = max(line_width(s) for s in lines)
    x0 = margin
    bottom = h - margin
    top = bottom - (len(lines) - 1) * line_h - ascent - descent
    box = (round(x0), round(top), round(x0 + text_w + BOX_RIGHT_PAD_EM * size), round(bottom))
    # the layer covers the box plus a little room for letters that overhang it
    pad = max(2, round(size * 0.3))
    lx, ly = max(0, box[0] - pad), max(0, box[1] - pad)
    lw, lh = min(w, box[2] + pad) - lx, min(h, box[3] + pad) - ly

    ss = SUPERSAMPLE
    big_font = ImageFont.truetype(font_path or find_font_path(), size * ss)
    layer = Image.new("RGBA", (lw * ss, lh * ss), BOX_RGB + (0,))
    box_layer = Image.new("RGBA", layer.size, BOX_RGB + (0,))
    ImageDraw.Draw(box_layer).rectangle(
        [(box[0] - lx) * ss, (box[1] - ly) * ss, (box[2] - lx) * ss - 1, (box[3] - ly) * ss - 1],
        fill=BOX_RGB + (round(255 * BOX_ALPHA),))
    text_layer = Image.new("RGBA", layer.size, TEXT_RGB + (0,))
    d = ImageDraw.Draw(text_layer)
    for i, s in enumerate(lines):
        baseline = (top + ascent + i * line_h - ly) * ss
        x = (x0 - lx) * ss
        for ch in s:
            d.text((x, baseline), ch, font=big_font, fill=TEXT_RGB + (255,), anchor="ls")
            x += (font.getlength(ch) + track) * ss
    layer = Image.alpha_composite(box_layer, text_layer)
    layer = layer.resize((lw, lh), Image.LANCZOS)
    base.alpha_composite(layer, (lx, ly))
    return base.convert("RGB")


def _deg_to_rational(v: float):
    v = abs(v)
    d = int(v)
    m = int((v - d) * 60)
    s = round(((v - d) * 60 - m) * 60 * 10000)
    from PIL.TiffImagePlugin import IFDRational

    return (IFDRational(d, 1), IFDRational(m, 1), IFDRational(s, 10000))


def save_stamped(src: str, dst: str, when: datetime, place: str,
                 coords: tuple[float, float] | None, font_path: str | None = None) -> None:
    lines = [place]
    if coords:
        lines.append(format_coords(*coords))
    lines.append(format_time(when))
    with Image.open(src) as im:
        exif = im.getexif()
        out = stamp_image(im, lines, font_path)
    # keep camera metadata, but make it agree with the stamp
    stamp = when.strftime("%Y:%m:%d %H:%M:%S")
    exif[0x0112] = 1  # orientation already applied to pixels
    exif[306] = stamp
    sub = exif.get_ifd(0x8769)
    sub[36867] = stamp
    sub[36868] = stamp
    if 40962 in sub or 40963 in sub:  # pixel size may have changed (small photos are enlarged)
        sub[40962], sub[40963] = out.size
    if coords:
        gps = exif.get_ifd(0x8825)
        gps.clear()
        gps[0] = b"\x02\x02\x00\x00"
        gps[1] = "N" if coords[0] >= 0 else "S"
        gps[2] = _deg_to_rational(coords[0])
        gps[3] = "E" if coords[1] >= 0 else "W"
        gps[4] = _deg_to_rational(coords[1])
    try:
        out.save(dst, "JPEG", exif=exif.tobytes(), **JPEG_OPTS)
    except Exception:
        out.save(dst, "JPEG", **JPEG_OPTS)
    ts = when.timestamp()
    os.utime(dst, (ts, ts))


def output_name(src: str) -> str:
    return os.path.splitext(os.path.basename(src))[0] + ".jpg"
