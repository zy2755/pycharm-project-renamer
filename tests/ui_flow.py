"""三页完整交互流程测试：真实点击/双击/滚轮/拖拽 + 断言。

    python tests/ui_flow.py [截图输出目录]

覆盖：单项目改名、批量改名（规则按钮、双击改格、开关、滚轮、拖滚动条）、
只修虚拟环境（pip 启动器从坏到好）。全部断言通过才 exit 0。
"""

import pathlib
import shutil
import subprocess
import sys
import tempfile
import time
import tkinter as tk

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from rename_tool import gui, ui_widgets as uw  # noqa: E402
import screenshot  # noqa: E402

gui.messagebox.askyesno = lambda title=None, *a, **k: "确认" in str(title)
gui.messagebox.showinfo = lambda *a, **k: None
gui.messagebox.showwarning = lambda *a, **k: print("[WARN]", a)
gui.messagebox.showerror = lambda *a, **k: print("[ERROR]", a)

OUT = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else tempfile.gettempdir())
OUT.mkdir(parents=True, exist_ok=True)
ROOT = pathlib.Path(tempfile.gettempdir()) / "ui_flow"
if ROOT.exists():
    shutil.rmtree(ROOT)
NAMES = ["爬虫工具", "数据分析", "旧版备份", "接口服务",
         "可视化", "调度器", "笔记库", "沙盒"]
labs = []
for name in NAMES:
    root = ROOT / name
    (root / ".idea").mkdir(parents=True)
    (root / ".idea" / ".name").write_text(name, encoding="utf-8")
    (root / "main.py").write_text("print('hi')\n", encoding="utf-8")
    subprocess.run([sys.executable, "-m", "venv", str(root / ".venv")],
                   check=True, capture_output=True)
    labs.append(root)
print("labs ready:", len(labs))

app = gui.App()
TITLE = "PyCharm 项目改名小助手"
fails = []


def check(label, cond):
    print(("PASS " if cond else "FAIL ") + label)
    if not cond:
        fails.append(label)


def walk(w):
    for c in w.winfo_children():
        yield c
        yield from walk(c)


def click(w, dx=None, dy=None):
    w.update_idletasks()
    x = w.winfo_width() // 2 if dx is None else dx
    y = w.winfo_height() // 2 if dy is None else dy
    w.event_generate("<Button-1>", x=x, y=y)
    w.event_generate("<ButtonRelease-1>", x=x, y=y)


def pill(text):
    return next(w for w in walk(app)
                if isinstance(w, uw.PillButton) and w._text == text)


def toggle(var):
    return next(w for w in walk(app)
                if isinstance(w, uw.Toggle) and w._var is var)


def wait(cond, label, timeout=60000):
    done = tk.IntVar(value=0)
    t0 = time.perf_counter()

    def tick():
        if cond():
            done.set(1)
        elif time.perf_counter() - t0 > timeout / 1000:
            fails.append("timeout: " + label)
            print("FAIL timeout " + label)
            done.set(1)
        else:
            app.after(80, tick)
    app.after(0, tick)
    app.wait_variable(done)


def shot(name):
    app.update_idletasks()
    app.update()
    print(name, screenshot.grab_window(str(OUT / name), TITLE))


def pip_ok(proj):
    r = subprocess.run([str(proj / ".venv" / "Scripts" / "pip.exe"), "--version"],
                       capture_output=True, text=True)
    return r.returncode == 0


# ---------------------------------------------------------------- A 单项目改名
def a1():
    app.var_path.set(str(labs[0]))
    app.var_name.set("爬虫工具Pro")
    app._detect()
    wait(lambda: "项目名" in app.txt_detect.get("1.0", "end"), "detect A")
    a2()


def a2():
    check("A 检测出 .idea", ".idea 配置：有" in app.txt_detect.get("1.0", "end"))
    click(app.btn_start)
    wait(lambda: not app._busy and (ROOT / "爬虫工具Pro").exists(), "rename A")
    a3()


def a3():
    new = ROOT / "爬虫工具Pro"
    check("A 旧目录消失", not labs[0].exists())
    check("A .name 已改", (new / ".idea" / ".name").read_text(encoding="utf-8") == "爬虫工具Pro")
    check("A 日志有完成", "完成" in app.log.get("1.0", "end"))
    print("---- A log ----\n" + app.log.get("1.0", "end")[-1200:])
    shot("flow_a_rename.png")
    b1()


# ---------------------------------------------------------------- B 批量改名
def b1():
    w = app.nb.winfo_width()
    app.nb.event_generate("<Button-1>", x=int(w * 1.5 / 3), y=app.nb.winfo_height() // 2)
    app.nb.event_generate("<ButtonRelease-1>", x=int(w * 1.5 / 3), y=app.nb.winfo_height() // 2)
    wait(lambda: app.var_tab.get() == "1", "tab switch B")
    cur = [ROOT / "爬虫工具Pro"] + labs[1:]
    app._batch_add_paths(cur)
    wait(lambda: len(app.tree.get_children()) == 8, "batch add")
    b2()


def b2():
    check("B 列表 8 行", len(app.batch_items) == 8)
    app.var_b_prefix.set("fx_")
    click(pill("应用到全部"))
    wait(lambda: all(i.new_name.startswith("fx_") for i in app.batch_items), "rule apply")
    iid = app.tree.get_children()[0]
    x, y, bw, bh = app.tree.bbox(iid, "#3")
    cx, cy = x + bw // 2, y + bh // 2
    for _ in range(2):                      # 连发两次单击 = 双击
        app.tree.event_generate("<Button-1>", x=cx, y=cy)
        app.tree.event_generate("<ButtonRelease-1>", x=cx, y=cy)
    app.update()
    entry = app.focus_get()
    check("B 双击出编辑框", isinstance(entry, tk.Entry))
    entry.delete(0, "end")
    entry.insert(0, "fx_特别版")
    entry.event_generate("<Return>")
    wait(lambda: app.batch_items[0].new_name == "fx_特别版", "cell edit")
    b3()


def b3():
    tg = toggle(app.var_b_scan)
    click(tg)
    check("B 开关点开", app.var_b_scan.get() is True)
    click(tg)
    check("B 开关点回", app.var_b_scan.get() is False)
    click(toggle(app.var_b_venv))
    check("B 关 venv 修复", app.var_b_venv.get() is False)
    for _ in range(4):
        app.tree.event_generate("<MouseWheel>", delta=-120)
    app.update()
    check("B 滚轮下滚", app.tree.yview()[0] > 0)
    sb = next(w for w in walk(app) if isinstance(w, uw.VScroll))
    h = sb.winfo_height()
    _, th, y0 = sb._geom()
    sb.event_generate("<Button-1>", x=5, y=int(y0 + th / 2))
    sb.event_generate("<B1-Motion>", x=5, y=h - 2)
    sb.event_generate("<ButtonRelease-1>", x=5, y=h - 2)
    app.update()
    check("B 拖滚动条到底", app.tree.yview()[1] > 0.99)
    sb.event_generate("<Button-1>", x=5, y=2)
    sb.event_generate("<ButtonRelease-1>", x=5, y=2)
    app.update()
    check("B 点轨道回顶", app.tree.yview()[0] == 0.0)
    shot("flow_b_before.png")
    click(app.btn_batch)
    wait(lambda: not app._busy and (ROOT / "fx_特别版").exists(), "batch run", 120000)
    b4()


def b4():
    want = ["fx_特别版"] + ["fx_" + n for n in NAMES[1:]]
    check("B 八个目录都改名", all((ROOT / n).exists() for n in want))
    check("B 成功计数 8", app._cnt_ok == 8)
    check("B 失败计数 0", app._cnt_bad == 0)
    shot("flow_b_batch.png")
    c1()


# ---------------------------------------------------------------- C 只修虚拟环境
def c1():
    w = app.nb.winfo_width()
    app.nb.event_generate("<Button-1>", x=int(w * 2.5 / 3), y=app.nb.winfo_height() // 2)
    app.nb.event_generate("<ButtonRelease-1>", x=int(w * 2.5 / 3), y=app.nb.winfo_height() // 2)
    wait(lambda: app.var_tab.get() == "2", "tab switch C")
    proj = ROOT / "fx_数据分析"
    check("C 改名后 pip 启动器坏", not pip_ok(proj))
    app.var_path2.set(str(proj))
    app._detect_repair()
    wait(lambda: "入口程序" in app.txt_detect2.get("1.0", "end"), "detect C")
    c2()


def c2():
    check("C 检测列出 pip", "pip" in app.txt_detect2.get("1.0", "end"))
    click(app.btn_repair)
    wait(lambda: not app._busy, "repair C")
    c3()


def c3():
    check("C 修复后 pip 可用", pip_ok(ROOT / "fx_数据分析"))
    shot("flow_c_repair.png")
    print("FAILS:", fails if fails else "none")
    app.destroy()


app.after(400, a1)
app.after(150000, app.destroy)
app.mainloop()
sys.exit(1 if fails else 0)