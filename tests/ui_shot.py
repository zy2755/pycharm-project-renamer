"""新 UI 三页截图：造假项目 → 逐页截图 → 自动退出。

    python tests/ui_shot.py <输出目录>
"""

import pathlib
import shutil
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from rename_tool import gui  # noqa: E402
import screenshot  # noqa: E402

gui.messagebox.askyesno = lambda *a, **k: False
gui.messagebox.showinfo = lambda *a, **k: None
gui.messagebox.showwarning = lambda *a, **k: print("[WARN]", a[0] if a else "")
gui.messagebox.showerror = lambda *a, **k: print("[ERROR]", a[0] if a else "")

out = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else tempfile.gettempdir())
out.mkdir(parents=True, exist_ok=True)
lab_root = pathlib.Path(tempfile.gettempdir()) / "ui_lab"
if lab_root.exists():
    shutil.rmtree(lab_root)
labs = []
for name in ("爬虫工具", "数据分析", "旧版备份"):
    root = lab_root / name
    (root / ".idea").mkdir(parents=True)
    (root / ".idea" / ".name").write_text(name, encoding="utf-8")
    (root / "main.py").write_text("print('hi')\n", encoding="utf-8")
    venv = root / ".venv" / "Scripts"
    venv.mkdir(parents=True)
    (root / ".venv" / "pyvenv.cfg").write_text(
        "home = C:\\Python314\nversion = 3.14.7\n", encoding="utf-8")
    shutil.copy(sys.executable, venv / "python.exe")
    shutil.copy(sys.executable, venv / "pip.exe")
    labs.append(root)

app = gui.App()
TITLE = "PyCharm 项目改名小助手"


def shot(name):
    app.update_idletasks()
    app.update()
    print(name, screenshot.grab_window(str(out / name), TITLE))


def step1():
    app.var_path.set(str(labs[0]))
    app.var_name.set("爬虫工具Pro")
    app._detect()


def step2():
    shot("ui_rename.png")
    app.nb.select(1)
    app._batch_add_paths(labs)
    app.var_b_prefix.set("demo_")
    app._batch_apply_rule(True)


def step3():
    shot("ui_batch.png")
    app.nb.select(2)
    app.var_path2.set(str(labs[0]))
    app._detect_repair()


def step4():
    shot("ui_repair.png")
    app.destroy()


app.after(500, step1)
app.after(1600, step2)
app.after(2600, step3)
app.after(3800, step4)
app.after(20000, app.destroy)
app.mainloop()
print("shots done:", out)