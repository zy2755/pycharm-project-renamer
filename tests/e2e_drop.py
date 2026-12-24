"""拖拽功能的端到端测试（Windows）。

    python tests/e2e_drop.py

分两层验证：
1. dnd 模块：真挂上窗口过程，自己造一个 WM_DROPFILES 消息（带 HDROP）
   发给窗口，确认路径能被读出来、回调能收到；
2. 界面路由：喂给 App._on_drop，确认单目录填进当前页、多目录切到批量页。
"""

from __future__ import annotations

import ctypes
import os
import shutil
import struct
import sys
import time
from ctypes import wintypes
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

LAB = Path("D:/Projects/_e2e_drop") if os.name == "nt" else Path(os.environ.get("TMP", ".")) / "_e2e_drop"

PASSED: list[str] = []
FAILED: list[str] = []


def check(cond: bool, label: str, detail: str = "") -> None:
    if cond:
        PASSED.append(label)
        print(f"  [OK] {label}")
    else:
        FAILED.append(label)
        print(f"  [FAIL] {label} {detail}")


def make_hdrop(paths: list[str]):
    """在全局内存里拼一个 DROPFILES 结构，模拟系统拖放时给的 HDROP。"""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]

    body = b"".join(p.encode("utf-16-le") + b"\x00\x00" for p in paths) + b"\x00\x00"
    # DROPFILES: DWORD pFiles, POINT pt, BOOL fNC, BOOL fWide  → 20 字节
    header = struct.pack("<Iiiii", 20, 0, 0, 0, 1)
    blob = header + body
    h = kernel32.GlobalAlloc(0x0042, len(blob))     # GMEM_MOVEABLE | GMEM_ZEROINIT
    ptr = kernel32.GlobalLock(h)
    ctypes.memmove(ptr, blob, len(blob))
    kernel32.GlobalUnlock(h)
    return h, len(blob)


def test_dnd_module() -> None:
    if os.name != "nt":
        print("  [SKIP] 非 Windows，跳过拖放测试")
        return

    import tkinter as tk
    from rename_tool import dnd

    root = tk.Tk()
    root.withdraw()
    root.update_idletasks()

    got: list[list[str]] = []
    target = dnd.enable_file_drop(root, got.append)
    check(target is not None, "拖放注册成功")
    check(dnd.accepts_drop(root), "窗口带上了 WS_EX_ACCEPTFILES 样式")

    a = LAB / "拖放甲"
    b = LAB / "拖放乙"
    a.mkdir(parents=True, exist_ok=True)
    b.mkdir(parents=True, exist_ok=True)

    user32 = ctypes.WinDLL("user32")
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT,
                                    wintypes.WPARAM, wintypes.LPARAM]
    user32.PostMessageW.restype = wintypes.BOOL

    hdrop, size = make_hdrop([str(a), str(b)])
    check(size > 20, "HDROP 构造出来了")
    ok = user32.PostMessageW(target.hwnd, dnd.WM_DROPFILES, hdrop, 0)
    check(bool(ok), "WM_DROPFILES 投递成功")

    deadline = time.time() + 3
    while time.time() < deadline and not got:
        root.update()
        time.sleep(0.02)

    check(bool(got), "回调收到了拖入事件")
    if got:
        names = [Path(p).name for p in got[0]]
        check(names == ["拖放甲", "拖放乙"],
              "路径按原样读出（含中文）", str(got[0]))

    # 发一条普通消息确认窗口过程链没断（标题设置走的就是原过程）
    root.title("拖放测试")
    root.update()
    check(root.title() == "拖放测试", "原来的窗口过程仍然正常")
    root.destroy()


def test_app_routing() -> None:
    if os.name != "nt":
        return

    from rename_tool import gui

    # 造两个像项目的目录，外加一个装着项目的父目录
    proj1 = LAB / "项目一"
    proj2 = LAB / "项目二"
    for p in (proj1, proj2):
        p.mkdir(parents=True, exist_ok=True)
        (p / "main.py").write_text("print('hi')\n", encoding="utf-8")

    app = gui.App()
    app.withdraw()

    # --- 单目录拖到「项目改名」页：填路径、填名字、自动检测
    app._queue.put(("drop", [str(proj1)]))
    deadline = time.time() + 3
    while time.time() < deadline and app.var_path.get() != str(proj1):
        app.update()
        time.sleep(0.02)
    check(app.var_path.get() == str(proj1), "单目录拖入后路径已填入")
    check(app.var_name.get() == "项目一", "新名称自动填成当前目录名",
          app.var_name.get())
    check(str(app.var_path2.get()) == "", "没有误填到「只修虚拟环境」页")

    # 等后台检测收尾，确认界面没被拖入事件搞乱
    deadline = time.time() + 3
    while time.time() < deadline:
        app.update()
        time.sleep(0.02)
        txt = app.txt_detect.get("1.0", "end")
        if "项目名：项目一" in txt:
            break
    check("项目名：项目一" in app.txt_detect.get("1.0", "end"),
          "拖入后自动完成了检测")

    # --- 拖文件（不是文件夹）：按它所在的目录处理
    app.var_path.set("")
    app.var_name.set("")
    app._queue.put(("drop", [str(proj2 / "main.py")]))
    deadline = time.time() + 3
    while time.time() < deadline and app.var_path.get() != str(proj2):
        app.update()
        time.sleep(0.02)
    check(app.var_path.get() == str(proj2), "拖文件按所在目录处理")

    # --- 多目录：自动切到批量页并加入列表
    app.var_tab.set("0")
    app.update()
    app._queue.put(("drop", [str(proj1), str(proj2)]))
    deadline = time.time() + 3
    while time.time() < deadline and len(app.batch_items) < 2:
        app.update()
        time.sleep(0.02)
    check(app.var_tab.get() == "1", "拖入多个目录会自动切到批量页")
    names = sorted(it.current_name for it in app.batch_items)
    check(names == ["项目一", "项目二"], "两个项目都进了批量列表", str(names))

    # 重复拖同一个目录不会加出重复行
    app._queue.put(("drop", [str(proj1)]))
    deadline = time.time() + 0.5
    while time.time() < deadline:
        app.update()
        time.sleep(0.02)
    check(len(app.batch_items) == 2, "重复拖入不会产生重复项",
          str([it.path for it in app.batch_items]))

    # --- 拖「装着项目的父目录」进批量页：自动展开成子项目
    app.batch_items.clear()
    app._rebuild_tree()
    parent = LAB / "合集"
    shutil.rmtree(parent, ignore_errors=True)
    parent.mkdir(parents=True, exist_ok=True)
    for n in ("甲", "乙"):
        d = parent / n
        d.mkdir(parents=True, exist_ok=True)
        (d / "app.py").write_text("", encoding="utf-8")

    app._queue.put(("drop", [str(parent)]))
    deadline = time.time() + 3
    while time.time() < deadline and len(app.batch_items) < 2:
        app.update()
        time.sleep(0.02)
    names = sorted(it.current_name for it in app.batch_items)
    check(names == ["乙", "甲"] or names == ["甲", "乙"],
          "拖入父目录会展开成里面的项目", str(names))

    app.destroy()


def run_stage(stage: int) -> int:
    """只跑一层。两层必须分进程：同一进程里先后建两个 Tk 根，
    Tk 的 PhotoImage 颜色解析会出问题（跟被测功能无关）。"""
    if LAB.exists():
        shutil.rmtree(LAB, ignore_errors=True)
    LAB.mkdir(parents=True, exist_ok=True)
    try:
        if stage == 1:
            test_dnd_module()
        else:
            test_app_routing()
    finally:
        shutil.rmtree(LAB, ignore_errors=True)
    return 1 if FAILED else 0


def main() -> int:
    import subprocess

    if len(sys.argv) > 1 and sys.argv[1] in ("1", "2"):
        return run_stage(int(sys.argv[1]))

    rc = 0
    for stage, title in ((1, "1. dnd 模块"), (2, "2. 界面路由")):
        print(f"== {title} ==", flush=True)
        code = subprocess.run([sys.executable, str(Path(__file__)), str(stage)],
                              check=False).returncode
        rc = rc or code
    print("\n全部通过" if rc == 0 else "\n有失败项，往上翻看 [FAIL]")
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
