"""界面冒烟测试：真的点一次"开始改名"，看线程和日志输出是否正常。

    python tests/gui_smoke.py "D:\\Projects\\_e2e\\某个项目" "新名字"

会自动确认所有对话框，跑完停在结果界面，方便截图。
"""

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from rename_tool import gui  # noqa: E402

# 只确认"改名"那个对话框，"要不要打开目录"一律拒绝
gui.messagebox.askyesno = lambda title=None, *a, **k: "确认" in str(title)
gui.messagebox.showinfo = lambda *a, **k: None
gui.messagebox.showwarning = lambda *a, **k: print("[WARN]", a[0] if a else "")
gui.messagebox.showerror = lambda *a, **k: print("[ERROR]", a[0] if a else "")

target = sys.argv[1]
new_name = sys.argv[2]

app = gui.App()
app.var_path.set(target)
app.var_name.set(new_name)

app.after(600, app._detect)
app.after(1500, app._start_rename)
app.after(30000, app.destroy)      # 兜底退出，正常由外部结束
app.mainloop()
