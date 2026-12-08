"""用 ctypes + GDI 抓屏或抓窗口存成 PNG（不依赖任何第三方库）。

    python screenshot.py out.png              # 抓全屏
    python screenshot.py out.png 窗口标题      # 只抓某个窗口（推荐，不受屏幕尺寸限制）
"""

import ctypes
import ctypes.wintypes as wt
import struct
import sys
import zlib


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG),
        ("biPlanes", wt.WORD), ("biBitCount", wt.WORD), ("biCompression", wt.DWORD),
        ("biSizeImage", wt.DWORD), ("biXPelsPerMeter", wt.LONG),
        ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD),
        ("biClrImportant", wt.DWORD),
    ]


def _chunk(typ: bytes, data: bytes) -> bytes:
    return (struct.pack(">I", len(data)) + typ + data
            + struct.pack(">I", zlib.crc32(typ + data) & 0xFFFFFFFF))


def _aware() -> None:
    """切到 per-monitor v2 —— 必须用线程级的，进程级在这个环境里不生效。"""
    u = ctypes.windll.user32
    try:
        u.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
        u.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        return
    except Exception:      # noqa: BLE001
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:      # noqa: BLE001
        pass


def _save(path: str, w: int, h: int, raw: bytes, max_w: int) -> tuple[int, int]:
    step = max(1, (w + max_w - 1) // max_w) if w > max_w else 1
    ow, oh = w // step, h // step
    rows = []
    for y in range(0, h, step):
        off = y * w * 4
        line = raw[off:off + w * 4]
        merged = bytearray(ow * 3)
        merged[0::3] = line[2::4][::step][:ow]
        merged[1::3] = line[1::4][::step][:ow]
        merged[2::3] = line[0::4][::step][:ow]
        rows.append(b"\x00" + bytes(merged))

    png = b"\x89PNG\r\n\x1a\n"
    png += _chunk(b"IHDR", struct.pack(">IIBBBBB", ow, oh, 8, 2, 0, 0, 0))
    png += _chunk(b"IDAT", zlib.compress(b"".join(rows), 6))
    png += _chunk(b"IEND", b"")
    with open(path, "wb") as f:
        f.write(png)
    return ow, oh


def _blit(hdc: int, x: int, y: int, w: int, h: int) -> bytes:
    gdi32 = ctypes.windll.gdi32
    memdc = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, w, h)
    gdi32.SelectObject(memdc, bmp)
    gdi32.BitBlt(memdc, 0, 0, w, h, hdc, x, y, 0x00CC0020)

    bi = BITMAPINFOHEADER()
    bi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bi.biWidth = w
    bi.biHeight = -h
    bi.biPlanes = 1
    bi.biBitCount = 32
    buf = ctypes.create_string_buffer(w * h * 4)
    gdi32.GetDIBits(memdc, bmp, 0, h, buf, ctypes.byref(bi), 0)
    gdi32.DeleteObject(bmp)
    gdi32.DeleteDC(memdc)
    return buf.raw


def grab_window(path: str, title: str, max_w: int = 1500) -> tuple[int, int]:
    # 必须和窗口处在同一个 DPI 上下文里，否则 GetWindowRect 返回的是缩放值，
    # 截出来只有窗口的一角。
    _aware()
    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32

    hwnd = user32.FindWindowW(None, title)
    if not hwnd:
        raise SystemExit(f"没找到窗口：{title}")

    rect = wt.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    w, h = rect.right - rect.left, rect.bottom - rect.top

    hdc = user32.GetWindowDC(hwnd)
    memdc = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, w, h)
    gdi32.SelectObject(memdc, bmp)
    # PrintWindow 让窗口自己把内容画到位图里，比 BitBlt 靠谱：
    # BitBlt 在高 DPI 下会受坐标虚拟化影响，只能拿到一部分画面。
    user32.PrintWindow(hwnd, memdc, 2)          # PW_RENDERFULLCONTENT

    bi = BITMAPINFOHEADER()
    bi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bi.biWidth = w
    bi.biHeight = -h
    bi.biPlanes = 1
    bi.biBitCount = 32
    buf = ctypes.create_string_buffer(w * h * 4)
    gdi32.GetDIBits(memdc, bmp, 0, h, buf, ctypes.byref(bi), 0)
    gdi32.DeleteObject(bmp)
    gdi32.DeleteDC(memdc)
    user32.ReleaseDC(hwnd, hdc)
    return _save(path, w, h, buf.raw, max_w)


def grab_screen(path: str, max_w: int = 1500) -> tuple[int, int]:
    _aware()
    user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32
    hdc = user32.GetDC(0)
    w = gdi32.GetDeviceCaps(hdc, 118) or user32.GetSystemMetrics(0)
    h = gdi32.GetDeviceCaps(hdc, 117) or user32.GetSystemMetrics(1)
    raw = _blit(hdc, 0, 0, w, h)
    user32.ReleaseDC(0, hdc)
    return _save(path, w, h, raw, max_w)


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "shot.png"
    if len(sys.argv) > 2:
        print(grab_window(out, sys.argv[2]))
    else:
        print(grab_screen(out))
