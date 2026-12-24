"""Windows 文件拖放：不依赖第三方库，直接用系统自带的壳层拖放协议。

tkinter 本身没有拖放绑定；在 Windows 上最轻的接法是：

1. 让窗口登记为文件拖放目标（``DragAcceptFiles``），系统就会给它贴
   ``WS_EX_ACCEPTFILES`` 样式，拖到窗口上时鼠标会变成「可放置」；
2. 等用户松手，系统发来 ``WM_DROPFILES``，里面是一个 ``HDROP``，
   用 ``DragQueryFileW`` 把路径读出来，再 ``DragFinish`` 释放。

为了截住这条消息，把顶层窗口的窗口过程换成我们自己的，不是
``WM_DROPFILES`` 的照原样转给原来的过程。回调里**不做任何 Tk 调用**，
只把结果丢给调用方的队列 —— 窗口过程是在消息循环最深处被调用的，
在那里重入 Tk 容易出怪事。
"""

from __future__ import annotations

import ctypes
import os
from ctypes import wintypes
from typing import Callable

WM_DROPFILES = 0x0233
GWL_WNDPROC = -4
GWL_EXSTYLE = -20
WS_EX_ACCEPTFILES = 0x00000010
GA_ROOT = 2

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT,
                             wintypes.WPARAM, wintypes.LPARAM)

# 窗口过程函数对象必须一直活着：一旦被回收，系统再回调就是野指针
_keepalive: list = []


class DropTarget:
    """一次拖放注册的句柄，留着方便以后取消（目前唯一用途是防回收）。"""

    def __init__(self, hwnd: int, proc) -> None:
        self.hwnd = hwnd
        self._proc = proc


def enable_file_drop(tk_widget, callback: Callable[[list[str]], None]):
    """让 tk 顶层窗口接受从资源管理器拖进来的文件/文件夹。

    ``callback(paths)`` 在 ``WM_DROPFILES`` 到达时被调用，传入绝对路径列表。
    成功返回 :class:`DropTarget`，非 Windows 或注册失败返回 ``None``。
    """
    if os.name != "nt":
        return None

    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        shell32 = ctypes.WinDLL("shell32", use_last_error=True)

        hwnd = int(tk_widget.winfo_id())
        user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        user32.GetAncestor.restype = wintypes.HWND
        top = int(user32.GetAncestor(hwnd, GA_ROOT) or hwnd)

        shell32.DragAcceptFiles.argtypes = [wintypes.HWND, wintypes.BOOL]
        shell32.DragAcceptFiles.restype = None
        shell32.DragQueryFileW.argtypes = [wintypes.HANDLE, wintypes.UINT,
                                           wintypes.LPWSTR, wintypes.UINT]
        shell32.DragQueryFileW.restype = wintypes.UINT
        shell32.DragFinish.argtypes = [wintypes.HANDLE]
        shell32.DragFinish.restype = None

        # 64 位系统上必须用 Ptr 版本，否则装不下指针
        set_long = getattr(user32, "SetWindowLongPtrW", None) or user32.SetWindowLongW
        set_long.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
        set_long.restype = ctypes.c_void_p

        call_proc = user32.CallWindowProcW
        call_proc.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT,
                              wintypes.WPARAM, wintypes.LPARAM]
        call_proc.restype = LRESULT

        def paths_from(hdrop) -> list[str]:
            count = shell32.DragQueryFileW(hdrop, 0xFFFFFFFF, None, 0)
            files: list[str] = []
            for i in range(count):
                n = shell32.DragQueryFileW(hdrop, i, None, 0)
                if not n:
                    continue
                buf = ctypes.create_unicode_buffer(n + 1)
                shell32.DragQueryFileW(hdrop, i, buf, n + 1)
                if buf.value:
                    files.append(buf.value)
            return files

        old_proc = None

        @WNDPROC
        def proc(h, msg, wp, lp):
            if msg == WM_DROPFILES:
                try:
                    files = paths_from(wp)
                except Exception:      # noqa: BLE001
                    files = []
                finally:
                    try:
                        shell32.DragFinish(wp)
                    except Exception:  # noqa: BLE001
                        pass
                if files:
                    try:
                        callback(files)
                    except Exception:  # noqa: BLE001
                        pass
                return 0
            return call_proc(old_proc, h, msg, wp, lp)

        old = set_long(top, GWL_WNDPROC, ctypes.cast(proc, ctypes.c_void_p))
        if not old:
            return None
        old_proc = int(old) if not isinstance(old, int) else old

        shell32.DragAcceptFiles(top, True)
        _keepalive.append(proc)
        return DropTarget(top, proc)
    except Exception:      # noqa: BLE001
        return None


def accepts_drop(tk_widget) -> bool:
    """窗口是否已带上「接受拖放」样式 —— 调试和测试时用来确认注册成功。"""
    if os.name != "nt":
        return False
    try:
        user32 = ctypes.WinDLL("user32")
        get_long = getattr(user32, "GetWindowLongPtrW", None) or user32.GetWindowLongW
        get_long.argtypes = [wintypes.HWND, ctypes.c_int]
        get_long.restype = LRESULT
        hwnd = int(tk_widget.winfo_id())
        user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        user32.GetAncestor.restype = wintypes.HWND
        top = int(user32.GetAncestor(hwnd, GA_ROOT) or hwnd)
        style = get_long(top, GWL_EXSTYLE)
        return bool(style & WS_EX_ACCEPTFILES)
    except Exception:      # noqa: BLE001
        return False
