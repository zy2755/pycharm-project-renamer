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


# 记录每一次补间 step 的真实时间戳
gaps = []
_last = [None]
_orig_run = uw._Tween.run


def _run(self, frm, to, dur, step):
    def rec(v):
        now = time.perf_counter()
        if _last[0] is not None:
            gaps.append((now - _last[0]) * 1000)
        _last[0] = now
        step(v)
    _orig_run(self, frm, to, dur, rec)


uw._Tween.run = _run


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
        seen.append(app._inners[idx].winfo_x())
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
    moved = any(x != 0 for x in seen)
    settled = app._inners[idx].winfo_x() == 0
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
# 按绿色轨道定位第一个开关，避免 DWM 边框造成的坐标偏移
cols = {}
for y in range(H):
    for x in range(W):
        r, g, b = px[x, y]
        if g > 170 and r < 120 and 110 < b < 200 and g - r > 80:
            cols.setdefault(x, []).append(y)
xs = sorted(cols)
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