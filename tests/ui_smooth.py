"""动效流畅度探针：真实测量补间帧间隔 + 开关 6 倍放大裁切。

    python tests/ui_smooth.py [输出目录]

断言：每次切页补间 ≥8 帧、最大帧间隔 ≤40ms（1ms 定时器粒度下应 ~16ms），
页面滑入确实发生且归位。全部通过才 exit 0。
"""

import pathlib
import sys
import tempfile
import time
import tkinter as tk

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from rename_tool import gui, ui_widgets as uw  # noqa: E402
import screenshot  # noqa: E402

OUT = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else tempfile.gettempdir())
OUT.mkdir(parents=True, exist_ok=True)

app = gui.App()
TITLE = "PyCharm 项目改名小助手"
fails = []


def check(label, cond):
    print(("PASS " if cond else "FAIL ") + label)
    if not cond:
        fails.append(label)


# 只记录「切页」这一个补间的真实时间戳（导航指示条另有自己的补间，混进来会失真）
gaps = []
_last = [None]
_orig_run = app._page_tween.run


def _run(frm, to, dur, step):
    def rec(v):
        now = time.perf_counter()
        if _last[0] is not None:
            gaps.append((now - _last[0]) * 1000)
        _last[0] = now
        step(v)
    _orig_run(frm, to, dur, rec)


app._page_tween.run = _run


def walk(w):
    for c in w.winfo_children():
        yield c
        yield from walk(c)


def switch(idx):
    gaps.clear()
    _last[0] = None
    app.var_tab.set(str(idx))
    seen = []

    def sample():
        seen.append(app._inners[idx].winfo_y())
        if len(seen) < 40:
            app.after(8, sample)
    app.after(8, sample)
    done = tk.IntVar(value=0)
    t0 = time.perf_counter()

    def tick():
        if time.perf_counter() - t0 > 0.6:
            done.set(1)
        else:
            app.after(20, tick)
    app.after(20, tick)
    app.wait_variable(done)
    moved = any(y != 0 for y in seen)
    settled = app._inners[idx].winfo_y() == 0
    n = len(gaps)
    mx = max(gaps) if gaps else 999
    med = sorted(gaps)[n // 2] if gaps else 999
    print(f"  tab{idx}: frames={n} median={med:.1f}ms max={mx:.1f}ms "
          f"moved={moved} settled={settled}")
    check(f"tab{idx} 补间帧数 ≥8", n >= 8)
    check(f"tab{idx} 最大帧间隔 ≤40ms", mx <= 40)
    check(f"tab{idx} 中位帧间隔 ≤22ms", med <= 22)
    check(f"tab{idx} 页面滑入发生", moved)
    check(f"tab{idx} 页面归位", settled)


app.update()
app.after(300, lambda: None)
app.update()

switch(1)
switch(2)
switch(0)
switch(2)

# 开关 6 倍放大：证明边缘是平滑的覆盖率渐变而不是锯齿
app.var_tab.set("0")
done = tk.IntVar(value=0)
app.after(450, lambda: done.set(1))
app.wait_variable(done)
shot = OUT / "smooth_full.png"
screenshot.grab_window(str(shot), TITLE)
from PIL import Image  # noqa: E402
im = Image.open(shot).convert("RGB")
px = im.load()
W, H = im.size
# 按开关控件自己的位置圈一块，再在里面找强调色轨道
# （截图含标题栏，纵向留足余量；强调色是 #60cdff）
tg = next(w for w in walk(app)
          if isinstance(w, uw.Toggle) and w._var is app.var_idea)
app.update_idletasks()
dx = tg.winfo_rootx() - app.winfo_rootx()
dy = tg.winfo_rooty() - app.winfo_rooty()
sx0, sx1 = max(0, dx - 20), min(W, dx + max(tg.winfo_width(), 1) + 20)
sy0, sy1 = max(0, dy - 20), min(H, dy + max(tg.winfo_height(), 1) + 80)
print(f"toggle at dx={dx} dy={dy} w={tg.winfo_width()} h={tg.winfo_height()} "
      f"scan=({sx0},{sy0})-({sx1},{sy1})")
cols = {}
for y in range(sy0, sy1):
    run = []
    for x in range(sx0, sx1 + 1):
        r, g, b = px[x, y]
        if x < sx1 and g > 170 and r < 140 and b > 200:
            run.append(x)
            continue
        # 只认连续 ≥8 像素的横条：文字是 ClearType 亚像素渲染，
        # 单个偏蓝的像素会被误判成强调色
        if len(run) >= 8:
            for xx in run:
                cols.setdefault(xx, []).append(y)
        run = []
xs = sorted(cols)
check("找到开关轨道", bool(xs))
if not xs:
    print("FAILS:", fails or "none")
    sys.exit(1)
first = [xs[0]]
for x in xs[1:]:
    if x - first[-1] <= 2:
        first.append(x)
    else:
        break
ys = [y for x in first for y in cols[x]]
pad = 8
box = (first[0] - pad, min(ys) - pad, first[-1] + pad, max(ys) + pad)
crop = im.crop(box).resize(((box[2] - box[0]) * 6, (box[3] - box[1]) * 6),
                           Image.NEAREST)
crop.save(OUT / "smooth_toggle_zoom.png")
print("toggle zoom:", crop.size, "box:", box)

# 分段控件滑动中途抓一帧，看滑块是否真的在两段之间
app.var_tab.set("1")
app.update()
app.after(90, lambda: screenshot.grab_window(
    str(OUT / "smooth_midslide.png"), TITLE))
app.after(500, app.destroy)
app.mainloop()

print("FAILS:", fails or "none")
sys.exit(1 if fails else 0)