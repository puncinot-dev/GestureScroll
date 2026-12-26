"""Look of every GestureScroll surface: colours, fonts and the few shapes Tk cannot draw smoothly.

Black, red and white, from the app icon (assets/icon.png). Red is the brand: buttons, selection and
the joints of the hand. Green only ever means "on", gold "paused", orange "something is wrong".
The font is Poppins (assets/fonts, SIL Open Font License), loaded for this program only.
"""
from __future__ import annotations

import ctypes
import sys
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ASSETS = Path(__file__).resolve().parent.parent / "assets"
BG, PANEL, PANEL_HI, LINE = "#0B0A0B", "#191718", "#2B2729", "#443D40"
TEXT, DIM, OFF = "#F8F6F9", "#B9B1B5", "#8E858A"
RED, RED_HI, GREEN, GOLD, ORANGE, FLESH = "#E3101F", "#FF2D3B", "#4FD58A", "#FFB930", "#FF9352", "#54474C"

STATE_COLOR = {"on": GREEN, "paused": GOLD, "off": OFF, "lost": ORANGE, "retrying": ORANGE, "calibrating": GOLD}
HEAD, BODY, FALLBACK = "Poppins SemiBold", "Poppins", "Segoe UI"
FONT_FILES = {HEAD: "Poppins-SemiBold.ttf", BODY: "Poppins-Regular.ttf"}
SS = 4


@lru_cache(maxsize=1)
def load_fonts():
    """Makes the bundled fonts usable by Tk in this process only (nothing is installed)."""
    if sys.platform == "win32":
        for name in FONT_FILES.values():
            ctypes.windll.gdi32.AddFontResourceExW(str(ASSETS / "fonts" / name), 0x10, 0)   # FR_PRIVATE


@lru_cache(maxsize=32)
def pil_font(family, size):
    try:
        return ImageFont.truetype(str(ASSETS / "fonts" / FONT_FILES[family]), size)
    except OSError:
        return ImageFont.load_default(size)


@lru_cache(maxsize=256)
def rounded(w, h, r, fill, outline=None, line=0):
    img = Image.new("RGBA", (w * SS, h * SS), (0, 0, 0, 0))
    ImageDraw.Draw(img).rounded_rectangle((0, 0, w * SS - 1, h * SS - 1), r * SS, fill=fill, outline=outline,
                                          width=line * SS)
    return img.resize((w, h), Image.LANCZOS)


@lru_cache(maxsize=16)
def switch(w, h, on):
    img = Image.new("RGBA", (w * SS, h * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    W, H = w * SS, h * SS
    d.rounded_rectangle((0, 0, W - 1, H - 1), H // 2, fill=GREEN if on else LINE)
    pad = H // 7
    x = W - H + pad if on else pad
    d.ellipse((x, pad, x + H - 2 * pad, H - pad), fill=BG if on else DIM)
    return img.resize((w, h), Image.LANCZOS)


@lru_cache(maxsize=512)
def ring(size, progress, color, width):
    """A progress ring; progress in hundredths (0-100)."""
    n = size * SS
    img = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    box = (SS, SS, n - SS, n - SS)
    d.ellipse(box, fill=PANEL, outline=LINE, width=width * SS)
    if progress > 0:
        d.arc(box, -90, -90 + 3.6 * progress, fill=color, width=width * SS)
    return img.resize((size, size), Image.LANCZOS)


@lru_cache(maxsize=1)
def _icon_art():
    try:
        return Image.open(ASSETS / "icon.png").convert("RGB")
    except OSError:
        return Image.new("RGB", (512, 512), RED)


@lru_cache(maxsize=64)
def app_icon(size, state=None):
    """The app icon with rounded corners; with a state, a dot in its colour (tray)."""
    n = max(size * 4, 256)
    img = _icon_art().resize((n, n), Image.LANCZOS)
    mask = Image.new("L", (n, n), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, n - 1, n - 1), n * 0.2, fill=255)
    img.putalpha(mask)
    if state is not None:
        d = ImageDraw.Draw(img)
        d.ellipse((n * 0.54, n * 0.54, n - 1, n - 1), fill=BG)
        d.ellipse((n * 0.61, n * 0.61, n * 0.93, n * 0.93), fill=STATE_COLOR.get(state, OFF))
    return img.resize((size, size), Image.LANCZOS)
