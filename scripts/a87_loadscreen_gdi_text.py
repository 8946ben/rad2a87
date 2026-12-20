# -*- coding: utf-8 -*-
"""Render one line of text with Windows GDI/Uniscribe so complex scripts
(Arabic, Thai, Devanagari) are shaped correctly. Pillow alone has no shaping.

Used by scripts/build_a87_loadscreen.py for the 21-language slogan ribbon.
"""
import ctypes
from ctypes import wintypes

from PIL import Image

_gdi32 = ctypes.windll.gdi32
_user32 = ctypes.windll.user32


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class _BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", _BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


def render(text, font="Segoe UI", size=32, weight=400, rtl=False):
    """Return an RGBA image whose alpha is the anti-aliased glyph coverage."""
    hdc = _gdi32.CreateCompatibleDC(0)
    hfont = _gdi32.CreateFontW(-size, 0, 0, 0, weight, 0, 0, 0, 1, 0, 0, 4, 0, font)
    _gdi32.SelectObject(hdc, hfont)

    measured = wintypes.SIZE()
    _gdi32.GetTextExtentPoint32W(hdc, text, len(text), ctypes.byref(measured))
    pad = max(6, size // 3)
    width, height = measured.cx + pad * 2, measured.cy + pad * 2

    bmi = _BITMAPINFO()
    bmi.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
    bmi.bmiHeader.biWidth = width
    bmi.bmiHeader.biHeight = -height
    bmi.bmiHeader.biPlanes = 1
    bmi.bmiHeader.biBitCount = 32
    bmi.bmiHeader.biCompression = 0

    bits = ctypes.c_void_p()
    hbitmap = _gdi32.CreateDIBSection(hdc, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
    _gdi32.SelectObject(hdc, hbitmap)
    ctypes.memset(bits, 0, width * height * 4)

    _gdi32.SetBkMode(hdc, 1)  # TRANSPARENT
    _gdi32.SetTextColor(hdc, 0x00FFFFFF)
    flags = 0x00000000 | 0x00000010 | 0x00000020 | 0x00020000  # LEFT TOP SINGLELINE NOPREFIX
    if rtl:
        flags |= 0x00010000  # DT_RTLREADING
    rect = wintypes.RECT(0, 0, width, height)
    _user32.DrawTextW(hdc, text, -1, ctypes.byref(rect), flags)

    raw = ctypes.string_at(bits, width * height * 4)
    image = Image.frombytes("RGBA", (width, height), raw, "raw", "BGRA")
    out = Image.new("RGBA", (width, height), (255, 255, 255, 0))
    out.putalpha(image.convert("L"))

    _gdi32.DeleteObject(hbitmap)
    _gdi32.DeleteObject(hfont)
    _gdi32.DeleteDC(hdc)
    return out
