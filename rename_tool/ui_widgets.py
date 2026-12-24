"""Fluent Acrylic 深色控件库（tkinter 落地版，参照 Mechrevo_Widget / fluent-acrylic-ui）。

令牌对齐 references/tokens.css：
- 玻璃层次 = 白色 alpha 阶梯预合成到面板基色（tkinter 无 backdrop-filter，走降级条款）；
- 文字 = 冷白 alpha 阶梯预合成，不用纯灰；
- 小圆角语言：面板 8 / 卡片 9 / 控件 7 / 条 1.5；
- 实时数字等宽（Consolas）防抖；分段选中态 = 滑动色块；动效 140ms CubicEase。
"""

from __future__ import annotations

import math
import time
import tkinter as tk
import tkinter.font as tkfont

FONT = "Microsoft YaHei UI"
NUM_FONT = "Consolas"

# 面板基色：参考项目的中青绿；所有层次由它 + 白/黑 alpha 预合成
BASE = "#0f4c5c"
BG = BASE
CARD = None            # 下面按阶梯填
CARD_HI = None
INSET = None
BORDER = None
BORDER_DIM = None
TRACK = None
CHIP = None


def mix(a: str, b: str, t: float) -> str:
    t = max(0.0, min(1.0, t))
    pa = tuple(int(a[i:i + 2], 16) for i in (1, 3, 5))
    pb = tuple(int(b[i:i + 2], 16) for i in (1, 3, 5))
    return "#%02x%02x%02x" % tuple(round(x + (y - x) * t) for x, y in zip(pa, pb))


CARD = mix(BG, "#ffffff", 0.06)        # --w06 卡片底
CARD_HI = mix(BG, "#ffffff", 0.10)     # --w10 卡片渐变顶
INSET = mix(BG, "#000000", 0.18)       # --scrim 暗罩井（输入/日志/表格）
BORDER = mix(BG, "#ffffff", 0.12)      # --w12 描边
BORDER_DIM = mix(BG, "#ffffff", 0.10)  # --w10 弱描边
TRACK = mix(BG, "#ffffff", 0.12)       # --w12 分段轨道
CHIP = mix(BG, "#ffffff", 0.08)        # --w08 chip / ghost 按钮

INK = mix(CARD, "#ffffff", 0.95)       # --t-hi
MAIN_CARD = mix(CARD, "#e2e8f0", 0.90)   # --t-main（卡片上）
MAIN_INSET = mix(INSET, "#e2e8f0", 0.90)  # --t-main（井上）
MUTED = mix(BG, "#cbd5e1", 0.55)       # --t-sub（页面底上）
CARD_LABEL = mix(CARD, "#cbd5e1", 0.50)  # --t-label
CARD_SUB = mix(CARD, "#cbd5e1", 0.55)    # --t-sub
FAINT = mix(BG, "#cbd5e1", 0.45)       # --t-faint

# 语义色：一色一义（成功/信息/强调/高能/警告/危险/常温/风扇/电池/未连接）
GREEN = "#34d399"
BLUE = "#60a5fa"
PURPLE = "#a78bfa"
PINK = "#f472b6"
AMBER = "#fbbf24"
RED = "#f87171"
MINT = "#5eead4"
FAN = "#93c5fd"
BATT = "#86efac"
IDLE = "#94a3b8"

DARK_ON_BRIGHT = "#11141a"

R_PANEL = 8
R_CARD = 9
R_CTL = 7
R_CHIP = 8
R_BAR = 1.5
DUR = 140


def ease_out(t: float) -> float:
    return 1 - (1 - t) ** 3


def hires_timer(on: bool) -> None:
    """Windows 默认定时器粒度 15.6ms，after(16) 实际只有 ~30-45fps 且抖。
    动画期间把粒度调到 1ms，补间才能跑满 60fps。"""
    try:
        import ctypes
        (ctypes.windll.winmm.timeBeginPeriod if on
         else ctypes.windll.winmm.timeEndPeriod)(1)
    except Exception:      # noqa: BLE001
        pass


# ---------------------------------------------------------------- 抗锯齿引擎
# Tk canvas 的 arc/oval 原生无抗锯齿，高对比曲线（开关旋钮、滑块）毛刺明显。
# 这里按像素解析覆盖率生成带 alpha 的 photo：内部整段 put、边缘逐像素合成，
# 每行只有 O(1) 次 put 调用，补间每帧重绘也够快。

def _rgb(c: str):
    return tuple(int(c[i:i + 2], 16) for i in (1, 3, 5))


def _rgba(c: str, a: float) -> str:
    r, g, b = _rgb(c)
    return "#%02x%02x%02x%02x" % (r, g, b, max(0, min(255, round(a * 255))))


def _supports_alpha(master) -> bool:
    """PhotoImage 是否支持 #rrggbbaa（Tk 9 支持，Tk 8.6 不支持）。"""
    try:
        root = master._root()
    except Exception:      # noqa: BLE001
        root = master
    cached = getattr(root, "_hw_alpha_ok", None)
    if cached is not None:
        return cached
    ok = False
    try:
        probe = tk.PhotoImage(master=master, width=1, height=1)
        probe.put("#00000000", to=(0, 0, 1, 1))
        ok = True
    except Exception:      # noqa: BLE001
        ok = False
    try:
        root._hw_alpha_ok = ok
    except Exception:      # noqa: BLE001
        pass
    return ok


def _blend(base: str, under: str, t: float) -> str:
    """按权重 t 把 base 叠在 under 上，返回不透明的 #rrggbb。"""
    r1, g1, b1 = _rgb(base)
    r2, g2, b2 = _rgb(under)
    return "#%02x%02x%02x" % (round(r1 * t + r2 * (1 - t)),
                              round(g1 * t + g2 * (1 - t)),
                              round(b1 * t + b2 * (1 - t)))


def _rr_span_at(x0, y0, x1, y1, r, yc):
    """圆角矩形在连续高度 yc 处的 [xl, xr) 区间；None = 该行无覆盖。"""
    if yc <= y0 or yc >= y1:
        return None
    if y0 + r <= yc <= y1 - r:
        return (x0, x1)
    dy = (y0 + r - yc) if yc < y0 + r else (yc - (y1 - r))
    dx = math.sqrt(max(0.0, r * r - dy * dy))
    return (x0 + r - dx, x1 - r + dx)


def _rr_col_at(x0, y0, x1, y1, r, xc):
    if xc <= x0 or xc >= x1:
        return None
    if x0 + r <= xc <= x1 - r:
        return (y0, y1)
    dx = (x0 + r - xc) if xc < x0 + r else (xc - (x1 - r))
    dy = math.sqrt(max(0.0, r * r - dx * dx))
    return (y0 + r - dy, y1 - r + dy)


def _cir_span_at(cx, cy, rad, yc):
    dy = yc - cy
    if abs(dy) >= rad:
        return None
    dx = math.sqrt(rad * rad - dy * dy)
    return (cx - dx, cx + dx)


def _coverage(sat, xe, y):
    """像素 (xe,y) 被形状覆盖的面积比：4x4 子像素中心采样。
    只用于边缘像素，圆周长约 O(周长) 个，补间每帧也算得起。"""
    n = 0
    for j in range(4):
        s = sat(y + (j + 0.5) / 4)
        if s is None:
            continue
        xl, xr = s
        for i in range(4):
            if xl <= xe + (i + 0.5) / 4 <= xr:
                n += 1
    return n / 16


def _span_pair(sat, a, b):
    """像素上下（或左右）边界的连续区间；形状边界正好压在整数坐标上时
    取内侧极限，避免整行/整列被误判为空。"""
    sa = sat(a)
    if sa is None:
        sa = sat(a + 1e-7)
    sb = sat(b)
    if sb is None:
        sb = sat(b - 1e-7)
    return sa, sb


def aa_photo(master, w, h, layers):
    """layers = [(span_at, color_or_fn, col_at_or_None), ...] 自底向上叠。
    span_at(yc)->(xl,xr)|None 描述连续行区间；内部整段 put，
    边缘像素按 2D 覆盖率与「下层固色」解析合成（上下左右都抗锯齿）。
    color 为 fn(x) 时是横向渐变，配 col_at 整列 put。"""
    img = tk.PhotoImage(master=master, width=w, height=h)
    # Tk 8.6 的 PhotoImage 不认 #rrggbbaa：边缘像素只能直接和画布底色混好
    alpha_ok = _supports_alpha(master)
    backdrop = "#000000"
    if not alpha_ok:
        try:
            backdrop = master.cget("bg")
        except Exception:      # noqa: BLE001
            backdrop = "#000000"
        if not (isinstance(backdrop, str) and backdrop.startswith("#")
                and len(backdrop) == 7):
            try:
                r, g, b = master.winfo_rgb(backdrop)
                backdrop = "#%02x%02x%02x" % (r >> 8, g >> 8, b >> 8)
            except Exception:  # noqa: BLE001
                backdrop = "#000000"
    prev = None
    for sat, color, cat in layers:
        fn = color if callable(color) else None
        for y in range(h):
            sa, sb = _span_pair(sat, y, y + 1)
            if sa is None and sb is None:
                continue
            sa = sa or (0.0, 0.0)
            sb = sb or (0.0, 0.0)
            lo = max(0.0, min(sa[0], sb[0]))
            hi = min(float(w), max(sa[1], sb[1]))
            if hi <= lo:
                continue
            ia = max(0, math.ceil(max(sa[0], sb[0]) - 1e-9))
            ib = min(w, math.floor(min(sa[1], sb[1]) + 1e-9))
            if fn is None and ib > ia:
                img.put(color, to=(ia, y, ib, y + 1))
            for xe in range(int(math.floor(lo)), int(math.ceil(hi))):
                if ia <= xe < ib:
                    continue
                cov = _coverage(sat, xe, y)
                if cov <= 0:
                    continue
                if cov >= 1:
                    # 子像素全在内但角点在外：按实心补，否则留 1px 洞
                    img.put(fn(xe) if fn else color,
                            to=(xe, y, xe + 1, y + 1))
                    continue
                base = fn(xe) if fn else color
                under = None
                if prev is not None:
                    psat, pc = prev
                    pa, pb = _span_pair(psat, y, y + 1)
                    if (pa and pb and pa[0] <= xe and xe + 1 <= pa[1]
                            and pb[0] <= xe and xe + 1 <= pb[1]):
                        under = pc(xe) if callable(pc) else pc
                if under is None and not alpha_ok:
                    under = backdrop
                if under is not None:
                    img.put(_blend(base, under, cov),
                            to=(xe, y, xe + 1, y + 1))
                else:
                    img.put(_rgba(base, cov), to=(xe, y, xe + 1, y + 1))
        if fn is not None and cat is not None:
            for x in range(w):
                ca, cb = _span_pair(cat, x, x + 1)
                if ca is None or cb is None:
                    continue
                ya = max(0, math.ceil(max(ca[0], cb[0]) - 1e-9))
                yb = min(h, math.floor(min(ca[1], cb[1]) + 1e-9))
                if yb > ya:
                    img.put(fn(x), to=(x, ya, x + 1, yb))
        prev = (sat, color)
    return img


def rr_layer(w, h, x0, y0, x1, y1, r, color, gradient=False):
    r = max(0.0, min(r, (x1 - x0) / 2, (y1 - y0) / 2))
    sat = lambda yc: _rr_span_at(x0, y0, x1, y1, r, yc)
    cat = (lambda xc: _rr_col_at(x0, y0, x1, y1, r, xc)) if gradient else None
    return (sat, color, cat)


def circle_layer(w, h, cx, cy, rad, color):
    return (lambda yc: _cir_span_at(cx, cy, rad, yc), color, None)


def rect_layer(w, h, color):
    """整幅固色底：给运动件提供正确的边缘合成底色（不依赖 Tk 的 alpha 混合）。"""
    return (lambda yc: (0.0, float(w)) if 0 <= yc <= h else None, color, None)


def _stops_color(stops: list[str], t: float) -> str:
    if len(stops) == 1:
        return stops[0]
    pos = t * (len(stops) - 1)
    i = min(int(pos), len(stops) - 2)
    return mix(stops[i], stops[i + 1], pos - i)


class _Tween:
    """140ms 档 CubicEase 补间；新动画取消旧动画，控件销毁后自动停。"""

    def __init__(self, widget):
        self.w = widget
        self.id = None

    def cancel(self) -> None:
        if self.id is not None:
            try:
                self.w.after_cancel(self.id)
            except tk.TclError:
                pass
            self.id = None

    def run(self, frm, to, dur, step) -> None:
        self.cancel()
        if frm == to:
            step(to)
            return
        t0 = time.perf_counter()

        def tick():
            if not self.w.winfo_exists():
                return
            t = (time.perf_counter() - t0) / (dur / 1000.0)
            if t >= 1:
                self.id = None
                step(to)
                return
            step(frm + (to - frm) * ease_out(t))
            self.id = self.w.after(16, tick)

        self.id = self.w.after(16, tick)


class RoundedFrame(tk.Frame):
    """圆角卡片：矩形 Frame + 四角抗锯齿四分之一圆 photo（含 1px 描边环）。"""

    def __init__(self, parent, *, fill=CARD, border=BORDER, radius=R_CARD,
                 outer=None, k=1.0, **kw):
        outer = outer if outer is not None else parent.cget("bg")
        super().__init__(parent, bg=fill, highlightthickness=1,
                         highlightbackground=border, highlightcolor=border, **kw)
        r = max(3, int(round(radius * k)))
        self._corner_imgs = []
        specs = (
            (dict(x=0, y=0), (r, r)),
            (dict(relx=1.0, x=0, y=0, anchor="ne"), (0, r)),
            (dict(x=0, rely=1.0, y=0, anchor="sw"), (r, 0)),
            (dict(relx=1.0, rely=1.0, x=0, y=0, anchor="se"), (0, 0)),
        )
        for place_kw, (cx, cy) in specs:
            c = tk.Canvas(self, width=r, height=r, bg=outer,
                          highlightthickness=0, bd=0)
            c.place(**place_kw)
            img = aa_photo(c, r, r, [
                circle_layer(r, r, cx, cy, r, border),
                circle_layer(r, r, cx, cy, r - 1, fill),
            ])
            self._corner_imgs.append(img)
            c.create_image(0, 0, anchor="nw", image=img)


class GradientBand(tk.Canvas):
    """横向多段渐变条（页眉）+ 径向柔光。
    柔光不用 stipple（位图抖点在部分渲染路径下会变实色），
    而是把光晕强度按列×band 预合成进渐变颜色里。"""

    def __init__(self, parent, *, height, stops, k=1.0, glow=True, **kw):
        super().__init__(parent, height=int(round(height * k)),
                         highlightthickness=0, bd=0, **kw)
        self._stops = stops
        self._glow = glow
        self._redraw_id = None
        self.bind("<Configure>", lambda _e: self._schedule())

    def _schedule(self) -> None:
        if self._redraw_id is not None:
            self.after_cancel(self._redraw_id)
        self._redraw_id = self.after(40, self._draw)

    def _draw(self) -> None:
        self._redraw_id = None
        self.delete("grad")
        w, h = self.winfo_width(), self.winfo_height()
        if w < 2 or h < 2:
            return
        bands = 8
        for x in range(w):
            base = _stops_color(self._stops, x / (w - 1))
            for b in range(bands):
                y0 = h * b / bands
                y1 = h * (b + 1) / bands
                g = 0.0
                if self._glow:
                    cy = (y0 + y1) / 2
                    for cx, cy0, rad in ((w * 0.85, -h * 0.2, w * 0.55),
                                         (w * 0.10, h * 1.3, w * 0.40)):
                        d = (((x - cx) / rad) ** 2 + ((cy - cy0) / rad) ** 2) ** 0.5
                        g = max(g, max(0.0, 1 - d) ** 2 * 0.12)
                self.create_line(x, y0, x, y1 + 1,
                                 fill=mix(base, "#ffffff", g), tags="grad")
        self.tag_lower("grad")


class PillButton(tk.Canvas):
    """圆角按钮（r-ctl）。primary = 粉→紫渐变深字；ghost = w08 chip 浅字。
    hover 淡白罩、press 内缩反馈。"""

    def __init__(self, parent, text, *, command=None, kind="ghost", k=1.0,
                 outer=None, size=10, height=34, padx=18):
        self.k = k
        self.kind = kind
        self._text = text
        self._command = command
        self._state = "normal"
        self._hover = False
        self._pressed = False
        self._font = (FONT, size, "bold" if kind == "primary" else "normal")
        self._pad = int(round(padx * k))
        h = int(round(height * k))
        w = tkfont.Font(root=parent, font=self._font).measure(text) + 2 * self._pad
        super().__init__(parent, width=w, height=h,
                         bg=outer if outer is not None else parent.cget("bg"),
                         highlightthickness=0, bd=0, cursor="hand2")
        self.bind("<Configure>", lambda _e: self._draw())
        self.bind("<Enter>", lambda _e: self._set_hover(True))
        self.bind("<Leave>", lambda _e: self._set_hover(False))
        self.bind("<Button-1>", lambda _e: self._press(True))
        self.bind("<ButtonRelease-1>", self._release)

    def _set_hover(self, on: bool) -> None:
        self._hover = on
        self._draw()

    def _press(self, on: bool) -> None:
        if self._state != "normal":
            return
        self._pressed = on
        self._draw()

    def _release(self, _e) -> None:
        was = self._pressed
        self._pressed = False
        self._draw()
        if was and self._state == "normal" and self._command:
            self._command()

    def configure(self, cnf=None, **kw):
        if cnf:
            kw.update(cnf)
        if "state" in kw:
            self._state = str(kw.pop("state"))
            super().configure(cursor="hand2" if self._state == "normal" else "arrow")
        if "text" in kw:
            self._text = str(kw.pop("text"))
        if "command" in kw:
            self._command = kw.pop("command")
        if kw:
            super().configure(**kw)
        self._draw()

    config = configure

    def _draw(self) -> None:
        w, h = self.winfo_width(), self.winfo_height()
        if w < 4 or h < 4:
            return
        k = self.k
        ins = int(round(1 * k)) if self._pressed else 0
        disabled = self._state != "normal"
        key = (w, h, ins, self._hover, disabled)
        if getattr(self, "_bg_key", None) != key:
            self._bg_key = key
            r = R_CTL * k
            if self.kind == "primary":
                a, b = (PINK, PURPLE) if not disabled else (INSET, INSET)
                if self._hover and not disabled:
                    a, b = mix(a, "#ffffff", 0.08), mix(b, "#ffffff", 0.08)
                if self._pressed:
                    a, b = mix(a, "#000000", 0.06), mix(b, "#000000", 0.06)
                color = lambda x, a=a, b=b, w=w: mix(a, b, x / max(1, w - 1))
                self._bg_img = aa_photo(self, w, h, [
                    rr_layer(w, h, ins, ins, w - ins, h - ins, r, color,
                             gradient=True)])
            else:
                fill = CHIP if not disabled else INSET
                if self._hover and not disabled:
                    fill = mix(fill, "#ffffff", 0.08)
                if self._pressed:
                    fill = mix(fill, "#000000", 0.06)
                edge = BORDER_DIM if not disabled else mix(BG, "#000000", 0.1)
                self._bg_img = aa_photo(self, w, h, [
                    rr_layer(w, h, ins, ins, w - ins, h - ins, r, edge),
                    rr_layer(w, h, ins + 1, ins + 1, w - ins - 1, h - ins - 1,
                             r - 1, fill)])
            if getattr(self, "_bg_item", None) is None:
                self._bg_item = self.create_image(0, 0, anchor="nw")
                self._txt_item = self.create_text(0, 0, font=self._font)
            self.itemconfigure(self._bg_item, image=self._bg_img)
        fg = (DARK_ON_BRIGHT if self.kind == "primary" else INK) \
            if not disabled else FAINT
        self.itemconfigure(self._txt_item, text=self._text, fill=fg)
        self.coords(self._bg_item, 0, 0)
        self.coords(self._txt_item, w / 2, h / 2 + 1)


class Segmented(tk.Canvas):
    """分段控件：w12 轨道 + 滑动语义色块（r-ctl），选中文字深色。
    hover 淡白罩、press 内缩；滑块 140ms×1.6 CubicEase 平移。"""

    def __init__(self, parent, items, variable, *, k=1.0, outer=None,
                 height=34, colors=None, size=10, bold=True):
        self.k = k
        self._items = list(items)
        self._var = variable
        self._colors = colors or [PURPLE] * len(self._items)
        self._font = (FONT, size, "bold" if bold else "normal")
        self._pos = float(self._index())
        self._hover_i = None
        self._pressed = False
        self._tween = _Tween(self)
        self._photo_key = None
        self._track_item = None
        self._slider_item = None
        self._hover_item = None
        self._text_items = []
        super().__init__(parent, height=int(round(height * k)),
                         bg=outer if outer is not None else parent.cget("bg"),
                         highlightthickness=0, bd=0, cursor="hand2")
        variable.trace_add("write", lambda *_a: self._slide())
        self.bind("<Configure>", lambda _e: self._draw())
        self.bind("<Button-1>", self._click)
        self.bind("<ButtonRelease-1>", lambda _e: self._set_press(False))
        self.bind("<Motion>", self._motion)
        self.bind("<Leave>", lambda _e: self._set_hover(None))

    def _index(self) -> int:
        cur = self._var.get()
        for i, (_label, value) in enumerate(self._items):
            if value == cur:
                return i
        return 0

    def select(self, index: int) -> None:
        self._var.set(self._items[index][1])

    def _slide(self) -> None:
        target = float(self._index())
        self._tween.run(self._pos, target, DUR * 1.6, self._set_pos)

    def _set_pos(self, p: float) -> None:
        self._pos = p
        self._place()

    def _set_press(self, on: bool) -> None:
        self._pressed = on
        self._draw()

    def _set_hover(self, i) -> None:
        self._hover_i = i
        self._place()

    def _motion(self, event) -> None:
        w = self.winfo_width()
        n = len(self._items)
        i = max(0, min(n - 1, int(event.x / (w / n))))
        if i != self._hover_i:
            self._set_hover(i)

    def _click(self, event) -> None:
        w = self.winfo_width()
        n = len(self._items)
        i = max(0, min(n - 1, int(event.x / (w / n))))
        self._pressed = True
        self._var.set(self._items[i][1])

    def _draw(self) -> None:
        """尺寸/press 变化时重建 photo 与持久 item；补间帧只走 _place。"""
        w, h = self.winfo_width(), self.winfo_height()
        if w < 8 or h < 8:
            return
        k = self.k
        n = len(self._items)
        seg = w / n
        pad = 3 * k + (1 * k if self._pressed else 0)
        sw = max(4, int(round(seg - 2 * pad)))
        sh = max(4, int(round(h - 2 * pad)))
        sel = self._index()
        color = self._colors[sel % len(self._colors)]
        key = (w, h, sw, sh, color)
        if key != self._photo_key:
            self._photo_key = key
            self._track_img = aa_photo(self, w, h, [
                rr_layer(w, h, 0, 0, w, h, R_CARD * k, BORDER_DIM),
                rr_layer(w, h, 1, 1, w - 1, h - 1, R_CARD * k - 1, TRACK)])
            self._slider_img = aa_photo(self, sw, sh, [
                rect_layer(sw, sh, TRACK),
                rr_layer(sw, sh, 0, 0, sw, sh, R_CTL * k, color)])
            hw = max(4, int(round(seg - 6 * k)))
            hh = max(4, int(round(h - 6 * k)))
            self._hover_img = aa_photo(self, hw, hh, [
                rect_layer(hw, hh, TRACK),
                rr_layer(hw, hh, 0, 0, hw, hh, R_CTL * k,
                         mix(TRACK, "#ffffff", 0.08))])
            if self._track_item is None:
                self._track_item = self.create_image(0, 0, anchor="nw")
                self._hover_item = self.create_image(0, 0, anchor="nw",
                                                     state="hidden")
                self._slider_item = self.create_image(0, 0, anchor="nw")
                self._text_items = [
                    self.create_text(0, 0, text=label, font=self._font)
                    for label, _v in self._items]
            self.itemconfigure(self._track_item, image=self._track_img)
            self.itemconfigure(self._slider_item, image=self._slider_img)
            self.itemconfigure(self._hover_item, image=self._hover_img)
        self._seg = seg
        self._pad = pad
        self._place()

    def _place(self) -> None:
        """每帧只动坐标与文字颜色：零重建，补间才能满帧。"""
        if self._track_item is None:
            return
        w, h = self.winfo_width(), self.winfo_height()
        seg, pad = self._seg, self._pad
        sel = self._index()
        if self._hover_i is not None and self._hover_i != sel:
            self.itemconfigure(self._hover_item, state="normal")
            self.coords(self._hover_item, self._hover_i * seg + 3 * self.k,
                        3 * self.k)
        else:
            self.itemconfigure(self._hover_item, state="hidden")
        self.coords(self._slider_item, self._pos * seg + pad, pad)
        near = int(round(self._pos))
        for i, item in enumerate(self._text_items):
            self.coords(item, (i + 0.5) * seg, h / 2 + 1)
            self.itemconfigure(
                item, fill=DARK_ON_BRIGHT if i == near
                else mix(TRACK, "#cbd5e1", 0.75))


class Toggle(tk.Canvas):
    """迷你开关：关 = w20 轨道 + 浅旋钮；开 = 成功色轨道 + 深旋钮，140ms 滑动。"""

    def __init__(self, parent, text, variable, *, k=1.0, outer=None, size=9):
        self.k = k
        self._var = variable
        self._text = text
        self._font = (FONT, size)
        self._tw = int(round(40 * k))
        self._th = int(round(22 * k))
        self._p = 1.0 if variable.get() else 0.0
        self._tween = _Tween(self)
        gap = int(round(8 * k))
        tw = tkfont.Font(root=parent, font=self._font).measure(text)
        super().__init__(parent, width=self._tw + gap + tw + int(round(4 * k)),
                         height=self._th + int(round(4 * k)),
                         bg=outer if outer is not None else parent.cget("bg"),
                         highlightthickness=0, bd=0, cursor="hand2")
        variable.trace_add("write", lambda *_a: self._slide())
        self.bind("<Configure>", lambda _e: self._draw())
        self.bind("<Button-1>", lambda _e: self._var.set(not self._var.get()))

    def _slide(self) -> None:
        self._tween.run(self._p, 1.0 if self._var.get() else 0.0, DUR,
                        self._set_p)

    def _set_p(self, p: float) -> None:
        self._p = p
        self._draw()

    def _draw(self) -> None:
        k = self.k
        w, h = self.winfo_width(), self.winfo_height()
        tw, th = self._tw, self._th
        if w < tw or h < th:
            return
        y0 = (h - th) / 2
        p = self._p
        track = mix(mix(BG, "#ffffff", 0.20), GREEN, p)
        outline = mix(BORDER_DIM, mix(GREEN, "#ffffff", 0.25), p)
        knob = mix("#e5e7eb", DARK_ON_BRIGHT, p)
        kr = th / 2 - 3 * k
        kx = th / 2 + (tw - th) * p
        # 抗锯齿 photo：轨道每帧重生成（颜色补间），行数少、put 次数 O(h)
        timg = aa_photo(self, tw, th, [
            rr_layer(tw, th, 0, 0, tw, th, th / 2, outline),
            rr_layer(tw, th, 1, 1, tw - 1, th - 1, th / 2 - 1, track)])
        kd = int(math.ceil(kr * 2))
        kimg = aa_photo(self, kd, kd, [
            rect_layer(kd, kd, track),
            circle_layer(kd, kd, kd / 2, kd / 2, kr, knob)])
        if getattr(self, "_track_item", None) is None:
            self._track_item = self.create_image(0, 0, anchor="nw")
            self._knob_item = self.create_image(0, 0, anchor="nw")
            self._txt_item = self.create_text(
                tw + 8 * k, h / 2 + 1, anchor="w", text=self._text,
                font=self._font, fill=INK)
        self.itemconfigure(self._track_item, image=timg)
        self.coords(self._track_item, 0, y0)
        self.itemconfigure(self._knob_item, image=kimg)
        self.coords(self._knob_item, kx - kr, y0 + th / 2 - kr)
        self._imgs = (timg, kimg)
        self.itemconfigure(self._txt_item, fill=mix(MUTED, INK, p))


class StatCard(tk.Canvas):
    """指标卡：w06→w10 渐变圆角底 + 10px 标签 + 19px 等宽主值 + 3px 语义条 + 副行。
    进度条宽度 140ms 展开，数字等宽不抖。"""

    def __init__(self, parent, label, *, k=1.0, height=96, unit="",
                 bar=MINT, outer=None):
        self.k = k
        self._label = label
        self._unit = unit
        self._bar = bar
        self._value = "0"
        self._sub = ""
        self._ratio = 0.0
        self._shown = 0.0
        self._tween = _Tween(self)
        super().__init__(parent, height=int(round(height * k)),
                         bg=outer if outer is not None else parent.cget("bg"),
                         highlightthickness=0, bd=0)
        self.bind("<Configure>", lambda _e: self._draw())

    def set(self, value, sub="", ratio=0.0, bar=None) -> None:
        self._value = str(value)
        self._sub = sub
        self._ratio = max(0.0, min(1.0, ratio))
        if bar:
            self._bar = bar
        self._tween.run(self._shown, self._ratio, DUR, self._set_shown)
        self._draw()

    def _set_shown(self, r: float) -> None:
        self._shown = r
        self._draw()

    def _draw(self) -> None:
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w < 20 or h < 20:
            return
        k = self.k
        r = R_CARD * k
        if getattr(self, "_card_key", None) != (w, h):
            self._card_key = (w, h)
            top = CARD_HI
            bot = mix(BG, "#ffffff", 0.04)
            self._card_img = aa_photo(self, w, h, [
                rr_layer(w, h, 0, 0, w, h, r, BORDER),
                rr_layer(w, h, 1, 1, w - 1, h - 1, r - 1,
                         lambda x, w=w: mix(top, bot, x / max(1, w - 1)),
                         gradient=True)])
        self.create_image(0, 0, anchor="nw", image=self._card_img)
        pad = 12 * k
        self.create_text(pad, pad - 2 * k, text=self._label, anchor="nw",
                         font=(FONT, 9), fill=CARD_LABEL)
        vf = (NUM_FONT, 15, "bold")
        self.create_text(pad, pad + 13 * k, text=self._value, anchor="nw",
                         font=vf, fill=INK)
        if self._unit:
            f = tkfont.Font(root=self, font=vf)
            vw = f.measure(self._value)
            self._minw = max(getattr(self, "_minw", 0), f.measure("000"))
            self.create_text(pad + max(vw, self._minw) + 5 * k, pad + 24 * k,
                             text=self._unit, anchor="nw",
                             font=(FONT, 8), fill=CARD_LABEL)
        bh = max(2, int(round(3 * k)))
        by = int(round(h - 24 * k))
        bw = w - 2 * int(pad)
        layers = [rr_layer(bw, bh, 0, 0, bw, bh, R_BAR * k,
                           mix(CARD, "#ffffff", 0.08))]
        if self._shown > 0:
            fw = max(bh, int(round(bw * self._shown)))
            layers.append(rr_layer(bw, bh, 0, 0, fw, bh, R_BAR * k, self._bar))
        bimg = aa_photo(self, bw, bh, layers)
        self._bar_img = bimg
        self.create_image(int(pad), by, anchor="nw", image=bimg)
        self.create_text(pad, h - 15 * k, text=self._sub, anchor="nw",
                         font=(FONT, 8), fill=CARD_SUB)


class Badge(tk.Canvas):
    """状态 chip：w08 底 + w12 描边 + 语义色点（预合成光晕环）+ 冷白文字。
    宽度只增不减，计数刷新不抖。"""

    def __init__(self, parent, text, dot=INK, *, k=1.0, outer=None, size=9):
        self.k = k
        self._font = (FONT, size)
        self._text = text
        self._dot = dot
        self._minw = 0
        super().__init__(parent, height=int(round(26 * k)),
                         bg=outer if outer is not None else parent.cget("bg"),
                         highlightthickness=0, bd=0)
        self._resize()
        self.bind("<Configure>", lambda _e: self._draw())

    def set(self, text, dot=None) -> None:
        self._text = text
        if dot:
            self._dot = dot
        self._resize()
        self._draw()

    def _resize(self) -> None:
        tw = tkfont.Font(root=self, font=self._font).measure(self._text)
        self._minw = max(self._minw, int(tw + 40 * self.k))
        super().configure(width=self._minw)

    def _draw(self) -> None:
        w, h = self.winfo_width(), self.winfo_height()
        if w < 8 or h < 8:
            return
        k = self.k
        if getattr(self, "_key", None) != (w, h, self._dot):
            self._key = (w, h, self._dot)
            dr = 3 * k
            cx, cy = 13 * k, h / 2
            self._img = aa_photo(self, w, h, [
                rr_layer(w, h, 0, 0, w, h, R_CHIP * k, BORDER_DIM),
                rr_layer(w, h, 1, 1, w - 1, h - 1, R_CHIP * k - 1, CHIP),
                circle_layer(w, h, cx, cy, dr * 2, mix(CHIP, self._dot, 0.28)),
                circle_layer(w, h, cx, cy, dr, self._dot)])
            if getattr(self, "_img_item", None) is None:
                self._img_item = self.create_image(0, 0, anchor="nw")
                self._txt_item = self.create_text(0, 0, anchor="w",
                                                  font=self._font)
            self.itemconfigure(self._img_item, image=self._img)
        self.itemconfigure(self._txt_item, text=self._text, fill=INK)
        self.coords(self._txt_item, 23 * k, h / 2 + 1)


class VScroll(tk.Canvas):
    """自绘 Win11 式竖向滚动条：无箭头无 grip，圆角胶囊滑块，
    hover 提亮、按住拖动、点轨道翻页、滚轮滚动。"""

    def __init__(self, parent, *, command, k=1.0, outer=INSET, **kw):
        self.k = k
        self._cmd = command
        self._outer = outer
        self._first, self._last = 0.0, 1.0
        self._grab = None
        self._hover = False
        super().__init__(parent, width=int(round(10 * k)),
                         height=int(round(24 * k)),
                         highlightthickness=0, bd=0, bg=outer, **kw)
        self.bind("<Configure>", lambda _e: self._draw())
        self.bind("<Enter>", lambda _e: self._set_hover(True))
        self.bind("<Leave>", lambda _e: self._set_hover(False))
        self.bind("<Button-1>", self._click)
        self.bind("<B1-Motion>", self._motion)
        self.bind("<ButtonRelease-1>", lambda _e: setattr(self, "_grab", None))
        self.bind("<MouseWheel>", self._wheel)

    def set(self, first, last) -> None:
        self._first, self._last = float(first), float(last)
        self._draw()

    def _set_hover(self, on: bool) -> None:
        self._hover = on
        self._draw()

    def _geom(self):
        h = self.winfo_height()
        span = max(self._last - self._first, 0.0)
        th = max(h * span, 24 * self.k)
        th = min(th, h)
        room = h - th
        y0 = self._first * room if span < 1.0 else 0.0
        return h, th, y0

    def _draw(self) -> None:
        w, h = self.winfo_width(), self.winfo_height()
        if w < 4 or h < 8:
            return
        if getattr(self, "_track_key", None) != (w, h):
            self._track_key = (w, h)
            self._track_img = aa_photo(self, w, h, [
                rr_layer(w, h, 0, 0, w, h, w / 2,
                         mix(self._outer, "#000000", 0.22))])
            if getattr(self, "_track_item", None) is None:
                self._track_item = self.create_image(0, 0, anchor="nw")
                self._thumb_item = self.create_image(0, 0, anchor="nw")
            self.itemconfigure(self._track_item, image=self._track_img)
        _, th, y0 = self._geom()
        thi = int(round(th))
        alpha = 0.30 if self._grab is not None else (0.24 if self._hover else 0.18)
        if getattr(self, "_thumb_key", None) != (w, thi, alpha):
            self._thumb_key = (w, thi, alpha)
            tw = w - 2
            self._thumb_img = aa_photo(self, tw, thi, [
                rr_layer(tw, thi, 0, 0, tw, thi, tw / 2,
                         mix(self._outer, "#ffffff", alpha))])
            self.itemconfigure(self._thumb_item, image=self._thumb_img)
        self.coords(self._thumb_item, 1, y0)

    def _click(self, e) -> None:
        _, th, y0 = self._geom()
        if y0 <= e.y <= y0 + th:
            self._grab = e.y - y0
        else:
            h = self.winfo_height()
            self._cmd("moveto", max(0.0, min(1.0, (e.y - th / 2) / max(h - th, 1))))
        self._draw()

    def _motion(self, e) -> None:
        if self._grab is None:
            return
        h, th, _ = self._geom()
        frac = (e.y - self._grab) / max(h - th, 1)
        self._cmd("moveto", max(0.0, min(1.0, frac)))

    def _wheel(self, e) -> None:
        self._cmd("scroll", -1 if e.delta > 0 else 1, "units")
