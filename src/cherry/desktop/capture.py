"""Screen capture that works from any thread, including GPU-rendered applications."""

import ctypes
import os
import time
from collections.abc import Iterator
from contextlib import contextmanager
from ctypes import wintypes

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
from PySide6.QtGui import QImage

from cherry.core.observation import Rect

SRCCOPY = 0x00CC0020
CAPTUREBLT = 0x40000000
WDA_NONE = 0x0
WDA_EXCLUDEFROMCAPTURE = 0x11
COMPOSITOR_SECONDS = 0.08
MAXIMUM_EDGE = 1568
MAXIMUM_PIXELS = 1_150_000


class BitmapInfoHeader(ctypes.Structure):
    _fields_ = [
        ("size", wintypes.DWORD),
        ("width", wintypes.LONG),
        ("height", wintypes.LONG),
        ("planes", wintypes.WORD),
        ("bit_count", wintypes.WORD),
        ("compression", wintypes.DWORD),
        ("image_size", wintypes.DWORD),
        ("x_pixels_per_meter", wintypes.LONG),
        ("y_pixels_per_meter", wintypes.LONG),
        ("colors_used", wintypes.DWORD),
        ("colors_important", wintypes.DWORD),
    ]


def image_has_visual_detail(image: QImage) -> bool:
    """Reject uniform GPU surfaces while preserving normal dark application UIs."""

    if image.isNull():
        return False
    sample = image.convertToFormat(QImage.Format.Format_RGB32).scaled(
        64,
        64,
        Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.FastTransformation,
    )
    luminance_min = 255
    luminance_max = 0
    quantized_colors: set[tuple[int, int, int]] = set()
    for y in range(sample.height()):
        for x in range(sample.width()):
            color = sample.pixelColor(x, y)
            luminance = (color.red() * 54 + color.green() * 183 + color.blue() * 19) // 256
            luminance_min = min(luminance_min, luminance)
            luminance_max = max(luminance_max, luminance)
            quantized_colors.add((color.red() // 16, color.green() // 16, color.blue() // 16))
    return luminance_max - luminance_min >= 12 and len(quantized_colors) >= 3


def model_image_size(width: int, height: int) -> tuple[int, int]:
    """Shrink to a size providers accept unresized, so coordinates stay exact."""

    if width <= 0 or height <= 0:
        return 0, 0
    scale = min(
        1.0,
        MAXIMUM_EDGE / max(width, height),
        (MAXIMUM_PIXELS / (width * height)) ** 0.5,
    )
    return max(1, int(width * scale)), max(1, int(height * scale))


def _gdi_libraries():
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    integer = ctypes.c_int
    user32.GetDC.argtypes = [wintypes.HWND]
    user32.GetDC.restype = wintypes.HDC
    user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    gdi32.CreateCompatibleDC.restype = wintypes.HDC
    gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, integer, integer]
    gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
    gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    gdi32.SelectObject.restype = wintypes.HGDIOBJ
    gdi32.BitBlt.argtypes = [
        wintypes.HDC,
        integer,
        integer,
        integer,
        integer,
        wintypes.HDC,
        integer,
        integer,
        wintypes.DWORD,
    ]
    gdi32.GetDIBits.argtypes = [
        wintypes.HDC,
        wintypes.HBITMAP,
        wintypes.UINT,
        wintypes.UINT,
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.UINT,
    ]
    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi32.DeleteDC.argtypes = [wintypes.HDC]
    return user32, gdi32


def grab_screen_region(region: Rect) -> QImage:
    """Copy composited screen pixels with GDI. Safe to call off the Qt thread."""

    if region.width <= 0 or region.height <= 0 or not hasattr(ctypes, "WinDLL"):
        return QImage()
    user32, gdi32 = _gdi_libraries()
    screen = user32.GetDC(None)
    memory = gdi32.CreateCompatibleDC(screen)
    bitmap = gdi32.CreateCompatibleBitmap(screen, region.width, region.height)
    try:
        previous = gdi32.SelectObject(memory, bitmap)
        copied = gdi32.BitBlt(
            memory,
            0,
            0,
            region.width,
            region.height,
            screen,
            region.left,
            region.top,
            SRCCOPY | CAPTUREBLT,
        )
        gdi32.SelectObject(memory, previous)
        if not copied:
            return QImage()
        header = BitmapInfoHeader(
            size=ctypes.sizeof(BitmapInfoHeader),
            width=region.width,
            height=-region.height,
            planes=1,
            bit_count=32,
        )
        pixels = ctypes.create_string_buffer(region.width * region.height * 4)
        lines = gdi32.GetDIBits(
            memory, bitmap, 0, region.height, pixels, ctypes.byref(header), 0
        )
        if lines != region.height:
            return QImage()
        return QImage(
            pixels,
            region.width,
            region.height,
            region.width * 4,
            QImage.Format.Format_RGB32,
        ).copy()
    finally:
        gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(memory)
        user32.ReleaseDC(None, screen)


def encode_for_model(image: QImage) -> tuple[str, tuple[int, int]] | None:
    """PNG data URL at model size, or None for a blank capture."""

    if not image_has_visual_detail(image):
        return None
    width, height = model_image_size(image.width(), image.height())
    scaled = image.scaled(
        width,
        height,
        Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )
    encoded = QByteArray()
    buffer = QBuffer(encoded)
    if not buffer.open(QIODevice.OpenModeFlag.WriteOnly) or not scaled.save(buffer, "PNG"):
        return None
    data = bytes(encoded.toBase64()).decode("ascii")
    return f"data:image/png;base64,{data}", (width, height)


_visible_in_recordings = False


def _set_affinity(window_id: int, affinity: int) -> bool:
    if not hasattr(ctypes, "WinDLL"):
        return False
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
    return bool(user32.SetWindowDisplayAffinity(window_id, affinity))


def _own_windows() -> list[int]:
    if not hasattr(ctypes, "WinDLL"):
        return []
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    found: list[int] = []
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def collect(handle: int, _parameter: int) -> bool:
        process_id = wintypes.DWORD()
        user32.GetWindowThreadProcessId(wintypes.HWND(handle), ctypes.byref(process_id))
        if process_id.value == os.getpid() and user32.IsWindowVisible(wintypes.HWND(handle)):
            found.append(int(handle))
        return True

    user32.EnumWindows(callback_type(collect), 0)
    return found


def exclude_from_capture(window_id: int) -> bool:
    """Hide a CHERRY window from screen capture, unless the user wants it recorded."""

    return _set_affinity(window_id, WDA_NONE if _visible_in_recordings else WDA_EXCLUDEFROMCAPTURE)


def set_visible_in_recordings(visible: bool) -> None:
    global _visible_in_recordings
    _visible_in_recordings = visible
    for window_id in _own_windows():
        exclude_from_capture(window_id)


@contextmanager
def hidden_from_own_capture() -> Iterator[None]:
    """Keep CHERRY out of the model's screenshot even while recordings can see it."""

    if not _visible_in_recordings:
        yield
        return
    windows = _own_windows()
    for window_id in windows:
        _set_affinity(window_id, WDA_EXCLUDEFROMCAPTURE)
    time.sleep(COMPOSITOR_SECONDS)
    try:
        yield
    finally:
        for window_id in windows:
            exclude_from_capture(window_id)
