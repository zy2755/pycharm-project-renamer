"""双击启动入口（无控制台窗口）。"""

import os
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)


def _alert(title: str, text: str) -> None:
    """没有 tkinter 时的原生弹窗兜底。"""
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, text, title, 0x10)
    except Exception:
        try:
            with open(os.path.join(HERE, "启动错误.log"), "w", encoding="utf-8") as f:
                f.write(text)
        except OSError:
            pass


try:
    import tkinter  # noqa: F401
except ImportError:
    _alert(
        "缺少 tkinter",
        "当前 Python 没装 tkinter，界面起不来。\n\n"
        "办法一：双击同目录下的「启动.bat」，它会自动找一个带 tkinter 的 Python。\n"
        "办法二：装官方 Python 时勾选 \"tcl/tk and IDLE\"。",
    )
    sys.exit(1)

try:
    from rename_tool.gui import main
    main()
except Exception:      # noqa: BLE001
    _alert("启动失败", traceback.format_exc())
    raise
