"""界面冒烟：真的点一次「开始批量改名」，看线程、日志、状态回写是否正常。

    pythonw tests/gui_batch_smoke.py <目录1> [目录2 ...]
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rename_tool import gui  # noqa: E402

gui.messagebox.askyesno = lambda *a, **k: True      # 确认改名
gui.messagebox.showinfo = lambda *a, **k: print("[INFO]", a[0] if a else "")
gui.messagebox.showwarning = lambda *a, **k: print("[WARN]", a[0] if a else "")
gui.messagebox.showerror = lambda *a, **k: print("[ERR]", a[0] if a else "")

app = gui.App()
dirs = [Path(p) for p in sys.argv[1:]]
app._batch_add_paths(dirs)
app.nb.select(1)
app.var_b_prefix.set("新_")
app._batch_apply_rule(True)

app.after(800, app._start_batch)
app.after(20000, app.destroy)
app.mainloop()
