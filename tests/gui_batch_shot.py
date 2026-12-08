"""界面截图辅助：把批量页填好内容再让人截屏。

    pythonw tests/gui_batch_shot.py D:\\Projects\\_demo\\爬虫工具 ...
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rename_tool import gui  # noqa: E402

# 自动确认所有弹窗，避免卡住
gui.messagebox.askyesno = lambda *a, **k: False
gui.messagebox.showinfo = lambda *a, **k: None
gui.messagebox.showwarning = lambda *a, **k: print("[WARN]", a[0] if a else "")
gui.messagebox.showerror = lambda *a, **k: print("[ERR]", a[0] if a else "")

app = gui.App()
dirs = [Path(p) for p in sys.argv[1:]]
if dirs:
    app._batch_add_paths(dirs)
app.nb.select(1)
app.var_b_prefix.set("项目_")
app._batch_apply_rule(True)
# 故意留一个坏名字，看界面会不会标红
if app.batch_items:
    app.batch_items[-1].new_name = "带*星号"
    app._refresh_batch()
app.after(7000, app.destroy)
app.mainloop()
