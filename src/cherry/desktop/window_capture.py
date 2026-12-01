"""Picture one window without bringing it forward, even when others cover it."""

import ctypes
from ctypes import wintypes

from PySide6.QtGui import QImage

from cherry.desktop.capture import BitmapInfoHeader

PW_RENDERFULLCONTENT = 2
MAXIMUM_SIDE = 8000


def grab_window(handle: int) -> QImage:
    """An empty image when the window is minimised, gone or refuses to draw."""

    if not hasattr(ctypes, "WinDLL"):
        return QImage()
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    user32.GetDC.restype = wintypes.HDC
    user32.GetDC.argtypes = [wintypes.HWND]
    user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.c_void_p]
    user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
    gdi32.CreateCompatibleDC.restype = wintypes.HDC
    gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
    gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
    gdi32.SelectObject.restype = wintypes.HGDIOBJ
    gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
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

    rectangle = wintypes.RECT()
    if user32.IsIconic(handle) or not user32.GetWindowRect(handle, ctypes.byref(rectangle)):
        return QImage()
    width = rectangle.right - rectangle.left
    height = rectangle.bottom - rectangle.top
    if not (0 < width <= MAXIMUM_SIDE and 0 < height <= MAXIMUM_SIDE):
        return QImage()
    screen = user32.GetDC(None)
    memory = gdi32.CreateCompatibleDC(screen)
    bitmap = gdi32.CreateCompatibleBitmap(screen, width, height)
    try:
        previous = gdi32.SelectObject(memory, bitmap)
        drawn = user32.PrintWindow(handle, memory, PW_RENDERFULLCONTENT)
        gdi32.SelectObject(memory, previous)
        if not drawn:
            return QImage()
        header = BitmapInfoHeader(
            size=ctypes.sizeof(BitmapInfoHeader),
            width=width,
            height=-height,
            planes=1,
            bit_count=32,
        )
        pixels = ctypes.create_string_buffer(width * height * 4)
        if gdi32.GetDIBits(memory, bitmap, 0, height, pixels, ctypes.byref(header), 0) != height:
            return QImage()
        return QImage(pixels, width, height, width * 4, QImage.Format.Format_RGB32).copy()
    finally:
        gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(memory)
        user32.ReleaseDC(None, screen)
