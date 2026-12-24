"""Win11 原生云母（Mica）风格控件库（tkinter 落地，零第三方依赖）。

tkinter 画不出真云母（没有 backdrop 模糊），所以走降级条款：
- 底色取 WinUI 深色云母的近似冷灰，所有层次只用「白 alpha 阶梯」预合成；
- 圆角语言对齐 WinUI：容器 8 / 控件 4 / 开关全圆 / 进度条 2；
- 语义色一色一义：蓝 = 进行或信息，绿 = 成功，黄 = 提醒，红 = 出错；
- 抗锯齿引擎（aa_photo）保证圆角、旋钮、滑块没有锯齿。
"""

from __future__ import annotations

import math
import time
import tkinter as tk
import tkinter.font as tkfont

# 首选字体族；实际用哪个由 font() 按机器上装了什么挑。
# 半粗体只走带原生中文字形的族：GDI 在本进程里会把 Segoe 的半粗体中文
# 回落到宋体（衬线），只有自带 CJK 字形的族才稳。
_UI_FAMS = ("Segoe UI Variable Text", "Segoe UI", "Microsoft YaHei UI")
_SEMI_FAMS = ("Microsoft YaHei UI", "Segoe UI Variable Text", "Segoe UI")
_MONO_FAMS = ("Cascadia Mono", "Consolas")
_ICON_FAMS = ("Segoe Fluent Icons", "Segoe MDL2 Assets")
_FAM_CACHE: dict[str, str] = {}

# ------------------------------------------------------------------ 令牌
BASE = "#1b1e23"                      # 云母底（深色近似）
BG = BASE
LAYER = None                           # 下面按白 alpha 阶梯算
CARD = None
CTL = None
STROKE = None
STROKE_DIM = None
TRACK = None
CHIP = None
INSET = None


def mix(a: str, b: str, t: float) -> str:
    t = max(0.0, min(1.0, t))
    pa = tuple(int(a[i:i + 2], 16) for i in (1, 3, 5))
    pb = tuple(int(b[i:i + 2], 16) for i in (1, 3, 5))
    return "#%02x%02x%02x" % tuple(round(x + (y - x) * t) for x, y in zip(pa, pb))


LAYER = mix(BASE, "#ffffff", 0.035)     # 内容层（导航右侧那一大片）
CARD = mix(LAYER, "#ffffff", 0.05)      # 卡片
CTL = mix(CARD, "#ffffff", 0.05)        # 控件底（输入框 / 按钮 / 分段轨道）
CTL_HOVER = mix(CARD, "#ffffff", 0.085)
CTL_PRESS = mix(CARD, "#ffffff", 0.03)
STROKE = mix(CARD, "#ffffff", 0.09)     # 1px 描边
STROKE_DIM = mix(CARD, "#ffffff", 0.06)
TRACK = CTL
CHIP = CTL
INSET = CTL                             # 旧名兼容：输入 / 日志 / 表格底

INK = mix(BASE, "#ffffff", 0.96)        # 主文字
MAIN_CARD = mix(CARD, "#ffffff", 0.88)
MAIN_INSET = mix(CTL, "#ffffff", 0.88)
MUTED = mix(LAYER, "#ffffff", 0.60)     # 次要文字
CARD_LABEL = mix(CARD, "#ffffff", 0.62)
CARD_SUB = mix(CARD, "#ffffff", 0.55)
FAINT = mix(LAYER, "#ffffff", 0.40)     # 提示文字

ACCENT = "#60cdff"                      # Windows 强调色（深色主题）
ACCENT_HOVER = "#7ad6ff"
ACCENT_PRESS = "#4cc2ff"
ON_ACCENT = "#07131a"                   # 强调色上的文字
SUCCESS = "#6ccb5f"
CAUTION = "#fce100"
CRITICAL = "#ff99a4"

GREEN = SUCCESS
BLUE = ACCENT
PURPLE = ACCENT
MINT = ACCENT
AMBER = CAUTION
RED = CRITICAL
PINK = CRITICAL
DARK_ON_BRIGHT = ON_ACCENT

R_PANEL = 8
R_CARD = 8
R_CTL = 4
R_CHIP = 4
R_BAR = 2
DUR = 140


def font(master, size: int, *, semi: bool = False, mono: bool = False,
         icon: bool = False) -> tuple:
    """挑一个机器上真有的字体族。"""
    if icon:
        cands, key = _ICON_FAMS, "icon"
    elif mono:
        cands, key = _MONO_FAMS, "mono"
    elif semi:
        cands, key = _SEMI_FAMS, "semi"
    else:
        cands, key = _UI_FAMS, "ui"
    if key not in _FAM_CACHE:
        try:
            root = master._root()
        except Exception:      # noqa: BLE001
            root = master
        try:
            have = set(tkfont.families(root))
        except Exception:      # noqa: BLE001
            have = set()
        _FAM_CACHE[key] = next((c for c in cands if c in have), cands[-1])
    if semi:
        return (_FAM_CACHE[key], size, "bold")
    return (_FAM_CACHE[key], size)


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
# 这里按像素解析覆盖率生成 photo：内部整段 put、边缘逐像素合成，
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
    """像素上下边界的连续区间；形状边界正好压在整数坐标上时
    取内侧极限，避免整行被误判为空。"""
    sa = sat(a)
    if sa is None:
        sa = sat(a + 1e-7)
    sb = sat(b)
    if sb is None:
        sb = sat(b - 1e-7)
    return sa, sb


def aa_photo(master, w, h, layers):
    """layers = [(span_at, color), ...] 自底向上叠。
    span_at(yc)->(xl,xr)|None 描述连续行区间；内部整段 put，
    边缘像素按 2D 覆盖率与「下层固色」解析合成（上下左右都抗锯齿）。"""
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
    for sat, color in layers:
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
            if ib > ia:
                img.put(color, to=(ia, y, ib, y + 1))
            for xe in range(int(math.floor(lo)), int(math.ceil(hi))):
                if ia <= xe < ib:
                    continue
                cov = _coverage(sat, xe, y)
                if cov <= 0:
                    continue
                if cov >= 1:
                    # 子像素全在内但角点在外：按实心补，否则留 1px 洞
                    img.put(color, to=(xe, y, xe + 1, y + 1))
                    continue
                under = None
                if prev is not None:
                    psat, pc = prev
                    pa, pb = _span_pair(psat, y, y + 1)
                    if (pa and pb and pa[0] <= xe and xe + 1 <= pa[1]
                            and pb[0] <= xe and xe + 1 <= pb[1]):
                        under = pc
                if under is None and not alpha_ok:
                    under = backdrop
                if under is not None:
                    img.put(_blend(color, under, cov), to=(xe, y, xe + 1, y + 1))
                else:
                    img.put(_rgba(color, cov), to=(xe, y, xe + 1, y + 1))
        prev = (sat, color)
    return img


def rr_layer(w, h, x0, y0, x1, y1, r, color):
    r = max(0.0, min(r, (x1 - x0) / 2, (y1 - y0) / 2))
    return (lambda yc: _rr_span_at(x0, y0, x1, y1, r, yc), color)


def circle_layer(w, h, cx, cy, rad, color):
    return (lambda yc: _cir_span_at(cx, cy, rad, yc), color)


def rect_layer(w, h, color):
    """整幅固色底：给运动件提供正确的边缘合成底色（不依赖 Tk 的 alpha 混合）。"""
    return (lambda yc: (0.0, float(w)) if 0 <= yc <= h else None, color)


class _Tween:
    """CubicEase 补间；新动画取消旧动画，控件销毁后自动停。"""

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


# ------------------------------------------------------------------ 容器

class RoundedFrame(tk.Frame):
    """圆角卡片：矩形 Frame + 抗锯齿圆角 photo（含 1px 描边环）。
    corners 可以只留某几个角（内容层只圆左上角）。"""

    _SPECS = {
        "nw": (dict(x=0, y=0), "nw"),
        "ne": (dict(relx=1.0, x=0, y=0, anchor="ne"), "ne"),
        "sw": (dict(x=0, rely=1.0, y=0, anchor="sw"), "sw"),
        "se": (dict(relx=1.0, rely=1.0, x=0, y=0, anchor="se"), "se"),
    }
    _CENTERS = {"nw": (1, 1), "ne": (0, 1), "sw": (1, 0), "se": (0, 0)}

    def __init__(self, parent, *, fill=CARD, border=STROKE, radius=R_CARD,
                 outer=None, k=1.0, corners=("nw", "ne", "sw", "se"), **kw):
        outer = outer if outer is not None else parent.cget("bg")
        super().__init__(parent, bg=fill, highlightthickness=1,
                         highlightbackground=border, highlightcolor=border, **kw)
        self._outer = outer
        self._fill = fill
        self._border = border
        r = self._r = max(3, int(round(radius * k)))
        self._corners = []
        for name in corners:
            place_kw, _ = self._SPECS[name]
            c = tk.Canvas(self, width=r, height=r, bg=outer,
                          highlightthickness=0, bd=0)
            c.place(**place_kw)
            cx, cy = self._CENTERS[name]
            self._corners.append((c, cx * r, cy * r))
        self._paint_corners()

    def _paint_corners(self) -> None:
        r = self._r
        self._corner_imgs = []
        for c, cx, cy in self._corners:
            img = aa_photo(c, r, r, [
                circle_layer(r, r, cx, cy, r, self._border),
                circle_layer(r, r, cx, cy, r - 1, self._fill)])
            self._corner_imgs.append(img)
            c.delete("all")
            c.create_image(0, 0, anchor="nw", image=img)

    def set_border(self, color: str) -> None:
        if color == self._border:
            return
        self._border = color
        self.configure(highlightbackground=color, highlightcolor=color)
        self._paint_corners()


class Flow(tk.Frame):
    """左起横排、放不下就换行的容器。

    pack / grid 都不会自动换行，窄窗口下开关和规则按钮会被直接裁掉，
    所以自己按可用宽度排。子控件用 add() 交进来，高度由本容器报给父级。"""

    def __init__(self, parent, *, k=1.0, gap=0, vgap=0, **kw):
        super().__init__(parent, **kw)
        self._kids = []
        self._gap = int(round(gap * k))
        self._vgap = int(round(vgap * k))
        self._h = 0
        self.bind("<Configure>", lambda _e: self._relayout())

    def add(self, widget, padl=0, padr=0):
        self._kids.append((widget, int(round(padl)), int(round(padr))))
        return widget

    def _relayout(self) -> None:
        avail = self.winfo_width()
        if avail <= 1 or not self._kids:
            return
        x = y = rowh = 0
        for w, padl, padr in self._kids:
            ww = w.winfo_reqwidth() + padl + padr
            if x and x + ww > avail:
                x, y, rowh = 0, y + rowh + self._vgap, 0
            w.place(x=x + padl, y=y)
            x += ww + self._gap
            rowh = max(rowh, w.winfo_reqheight())
        h = y + rowh
        if h != self._h:
            self._h = h
            self.configure(height=h)


# ------------------------------------------------------------------ 导航

class NavView(tk.Canvas):
    """左侧导航栏（WinUI NavigationView）：图标 + 文字 + 左侧强调色指示条。
    选中态用白 alpha 底，指示条在项之间滑动。"""

    def __init__(self, parent, items, variable, *, k=1.0, outer=None,
                 width=196, item_h=38, gap=4, size=10):
        self.k = k
        self._items = list(items)               # (label, value, glyph)
        self._var = variable
        self._outer = outer if outer is not None else parent.cget("bg")
        self._ih = int(round(item_h * k))
        self._gap = int(round(gap * k))
        self._font = font(parent, size)
        self._icon_font = font(parent, int(round(size * 1.3)), icon=True)
        self._pos = float(self._index())
        self._hover = None
        self._tween = _Tween(self)
        self._key = None
        self._ids = []
        self._ind_item = None
        n = len(self._items)
        super().__init__(parent, width=int(round(width * k)),
                         height=n * self._ih + (n - 1) * self._gap,
                         bg=self._outer, highlightthickness=0, bd=0,
                         cursor="hand2")
        variable.trace_add("write", lambda *_a: self._slide())
        self.bind("<Configure>", lambda _e: self._draw())
        self.bind("<Button-1>", self._click)
        self.bind("<Motion>", self._motion)
        self.bind("<Leave>", lambda _e: self._set_hover(None))

    def _index(self) -> int:
        cur = self._var.get()
        for i, (_label, value, _g) in enumerate(self._items):
            if value == cur:
                return i
        return 0

    def select(self, index: int) -> None:
        self._var.set(self._items[index][1])

    def _slide(self) -> None:
        self._tween.run(self._pos, float(self._index()), DUR * 1.6,
                        self._set_pos)

    def _set_pos(self, p: float) -> None:
        self._pos = p
        self._place()

    def _set_hover(self, i) -> None:
        self._hover = i
        self._place()

    def _at(self, y: int):
        step = self._ih + self._gap
        i = int(y // step)
        if 0 <= i < len(self._items) and y - i * step < self._ih:
            return i
        return None

    def _motion(self, event) -> None:
        i = self._at(event.y)
        if i != self._hover:
            self._set_hover(i)

    def _click(self, event) -> None:
        i = self._at(event.y)
        if i is not None:
            self._var.set(self._items[i][1])

    def _draw(self) -> None:
        w, h = self.winfo_width(), self.winfo_height()
        if w < 20 or h < 10:
            return
        k = self.k
        ih, gap = self._ih, self._gap
        if self._key != (w, ih):
            self._key = (w, ih)
            bx = int(round(4 * k))
            bw = w - 2 * bx
            self._hover_img = aa_photo(self, bw, ih, [
                rr_layer(bw, ih, 0, 0, bw, ih, R_CTL * k,
                         mix(self._outer, "#ffffff", 0.05))])
            self._sel_img = aa_photo(self, bw, ih, [
                rr_layer(bw, ih, 0, 0, bw, ih, R_CTL * k,
                         mix(self._outer, "#ffffff", 0.08))])
            iw = max(2, int(round(3 * k)))
            ihh = int(round(16 * k))
            self._ind_img = aa_photo(self, iw, ihh, [
                rr_layer(iw, ihh, 0, 0, iw, ihh, iw / 2, ACCENT)])
            if self._ind_item is None:
                self._ind_item = self.create_image(0, 0, anchor="nw",
                                                   image=self._ind_img)
            else:
                self.itemconfigure(self._ind_item, image=self._ind_img)
            if not self._ids:
                for i, (label, _v, glyph) in enumerate(self._items):
                    y = i * (ih + gap)
                    hov = self.create_image(bx, y, anchor="nw",
                                            image=self._hover_img,
                                            state="hidden")
                    sel = self.create_image(bx, y, anchor="nw",
                                            image=self._sel_img,
                                            state="hidden")
                    ico = self.create_text(
                        int(round(22 * k)), y + ih / 2, text=glyph,
                        font=self._icon_font)
                    txt = self.create_text(
                        int(round(42 * k)), y + ih / 2 + 1, text=label,
                        anchor="w", font=self._font)
                    self._ids.append((hov, sel, ico, txt))
            else:
                for i, (hov, sel, _ico, _txt) in enumerate(self._ids):
                    y = i * (ih + gap)
                    self.coords(hov, bx, y)
                    self.coords(sel, bx, y)
        self._place()

    def _place(self) -> None:
        if not self._ids:
            return
        k = self.k
        ih, gap = self._ih, self._gap
        sel = self._index()
        ihh = self._ind_img.height()
        self.coords(self._ind_item, 0,
                    int(round(self._pos * (ih + gap) + (ih - ihh) / 2)))
        for i, (hov, sitem, ico, txt) in enumerate(self._ids):
            self.itemconfigure(sitem, state="normal" if i == sel else "hidden")
            self.itemconfigure(
                hov, state="normal" if (i == self._hover and i != sel)
                else "hidden")
            fg = INK if i == sel else mix(self._outer, "#ffffff", 0.76)
            self.itemconfigure(ico, fill=fg)
            self.itemconfigure(txt, fill=fg)


# ------------------------------------------------------------------ 控件

class Button(tk.Canvas):
    """WinUI 按钮：accent = 强调色实底 + 深色字；normal = 控件底 + 1px 描边。
    hover / press 只换填充色，不位移。"""

    def __init__(self, parent, text, *, command=None, kind="normal", k=1.0,
                 outer=None, size=10, height=32, padx=14):
        self.k = k
        self.kind = "accent" if kind in ("accent", "primary") else "normal"
        self._text = text
        self._command = command
        self._state = "normal"
        self._hover = False
        self._pressed = False
        self._font = font(parent, size, semi=self.kind == "accent")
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
        disabled = self._state != "normal"
        key = (w, h, self._hover, self._pressed, disabled)
        if getattr(self, "_bg_key", None) != key:
            self._bg_key = key
            r = R_CTL * self.k
            if self.kind == "accent":
                if disabled:
                    fill = mix(CARD, "#ffffff", 0.04)
                elif self._pressed:
                    fill = ACCENT_PRESS
                elif self._hover:
                    fill = ACCENT_HOVER
                else:
                    fill = ACCENT
                layers = [rr_layer(w, h, 0, 0, w, h, r, fill)]
            else:
                if disabled:
                    fill, edge = mix(CARD, "#ffffff", 0.03), STROKE_DIM
                elif self._pressed:
                    fill, edge = CTL_PRESS, STROKE_DIM
                elif self._hover:
                    fill, edge = CTL_HOVER, STROKE
                else:
                    fill, edge = CTL, STROKE
                layers = [rr_layer(w, h, 0, 0, w, h, r, edge),
                          rr_layer(w, h, 1, 1, w - 1, h - 1, r - 1, fill)]
            self._bg_img = aa_photo(self, w, h, layers)
            if getattr(self, "_bg_item", None) is None:
                self._bg_item = self.create_image(0, 0, anchor="nw")
                self._txt_item = self.create_text(0, 0, font=self._font)
            self.itemconfigure(self._bg_item, image=self._bg_img)
        if self.kind == "accent":
            fg = ON_ACCENT if not disabled else FAINT
        else:
            fg = INK if not disabled else FAINT
        self.itemconfigure(self._txt_item, text=self._text, fill=fg)
        self.coords(self._bg_item, 0, 0)
        self.coords(self._txt_item, w / 2, h / 2)


class Segmented(tk.Canvas):
    """WinUI 分段控件：控件底轨道 + 滑动的白 alpha 选中块 + 1px 描边。
    选中文字主色、未选中次要色；滑块 224ms CubicEase 平移。"""

    def __init__(self, parent, items, variable, *, k=1.0, outer=None,
                 height=32, size=10):
        self.k = k
        self._items = list(items)
        self._var = variable
        self._font = font(parent, size)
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
        self._tween.run(self._pos, float(self._index()), DUR * 1.6,
                        self._set_pos)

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
        pad = 2 * k
        sw = max(4, int(round(seg - 2 * pad)))
        sh = max(4, int(round(h - 2 * pad)))
        key = (w, h, sw, sh)
        if key != self._photo_key:
            self._photo_key = key
            r = R_CTL * k
            self._track_img = aa_photo(self, w, h, [
                rr_layer(w, h, 0, 0, w, h, r, STROKE_DIM),
                rr_layer(w, h, 1, 1, w - 1, h - 1, r - 1, CTL)])
            self._slider_img = aa_photo(self, sw, sh, [
                rect_layer(sw, sh, CTL),
                rr_layer(sw, sh, 0, 0, sw, sh, r, STROKE),
                rr_layer(sw, sh, 1, 1, sw - 1, sh - 1, r - 1,
                         mix(CARD, "#ffffff", 0.11))])
            hw = max(4, int(round(seg - 2 * pad)))
            hh = max(4, int(round(h - 2 * pad)))
            self._hover_img = aa_photo(self, hw, hh, [
                rect_layer(hw, hh, CTL),
                rr_layer(hw, hh, 0, 0, hw, hh, r,
                         mix(CTL, "#ffffff", 0.045))])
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
            self.coords(self._hover_item, self._hover_i * seg + pad, pad)
        else:
            self.itemconfigure(self._hover_item, state="hidden")
        self.coords(self._slider_item, self._pos * seg + pad, pad)
        near = int(round(self._pos))
        for i, item in enumerate(self._text_items):
            self.coords(item, (i + 0.5) * seg, h / 2)
            self.itemconfigure(item, fill=INK if i == near else MUTED)


class Toggle(tk.Canvas):
    """WinUI ToggleSwitch：文字在左、开关在右。
    关 = 透明底 + 1px 描边 + 灰旋钮；开 = 强调色底 + 白旋钮，140ms 滑动。"""

    def __init__(self, parent, text, variable, *, k=1.0, outer=None, size=10):
        self.k = k
        self._var = variable
        self._text = text
        self._font = font(parent, size)
        self._tw = int(round(40 * k))
        self._th = int(round(20 * k))
        self._p = 1.0 if variable.get() else 0.0
        self._tween = _Tween(self)
        self._gap = int(round(8 * k))
        self._tw_txt = tkfont.Font(root=parent, font=self._font).measure(text)
        super().__init__(parent, width=self._tw_txt + self._gap + self._tw,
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
        x0 = self._tw_txt + self._gap
        p = self._p
        outer = self.cget("bg")
        track = mix(mix(outer, "#ffffff", 0.04), ACCENT, p)
        edge = mix(mix(outer, "#ffffff", 0.42), ACCENT, p)
        knob = mix(mix(outer, "#ffffff", 0.70), "#ffffff", p)
        kr = th / 2 - 4 * k
        kx = th / 2 + (tw - th) * p
        # 抗锯齿 photo：轨道每帧重生成（颜色补间），行数少、put 次数 O(h)
        timg = aa_photo(self, tw, th, [
            rr_layer(tw, th, 0, 0, tw, th, th / 2, edge),
            rr_layer(tw, th, 1, 1, tw - 1, th - 1, th / 2 - 1, track)])
        kd = int(math.ceil(kr * 2))
        kimg = aa_photo(self, kd, kd, [
            rect_layer(kd, kd, track),
            circle_layer(kd, kd, kd / 2, kd / 2, kr, knob)])
        if getattr(self, "_track_item", None) is None:
            self._track_item = self.create_image(0, 0, anchor="nw")
            self._knob_item = self.create_image(0, 0, anchor="nw")
            self._txt_item = self.create_text(
                0, h / 2, anchor="w", text=self._text,
                font=self._font, fill=INK)
        self.itemconfigure(self._track_item, image=timg)
        self.coords(self._track_item, x0, y0)
        self.itemconfigure(self._knob_item, image=kimg)
        self.coords(self._knob_item, x0 + kx - kr, y0 + th / 2 - kr)
        self._imgs = (timg, kimg)


class StatCard(tk.Canvas):
    """指标卡：卡片底 + 1px 描边 + 标签 + 大号数字 + 4px 进度条 + 副行。
    进度条宽度 140ms 展开，数字最小宽度固定不抖。"""

    def __init__(self, parent, label, *, k=1.0, height=92, unit="",
                 bar=ACCENT, outer=None):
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
        self._font_label = font(parent, 9)
        self._font_sub = font(parent, 8)
        self._font_value = font(parent, 19, semi=True)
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
            self._card_img = aa_photo(self, w, h, [
                rr_layer(w, h, 0, 0, w, h, r, STROKE),
                rr_layer(w, h, 1, 1, w - 1, h - 1, r - 1, CARD)])
        self.create_image(0, 0, anchor="nw", image=self._card_img)
        pad = 14 * k
        self.create_text(pad, pad - 2 * k, text=self._label, anchor="nw",
                         font=self._font_label, fill=CARD_LABEL)
        self.create_text(pad, pad + 14 * k, text=self._value, anchor="nw",
                         font=self._font_value, fill=INK)
        if self._unit:
            f = tkfont.Font(root=self, font=self._font_value)
            vw = f.measure(self._value)
            self._minw = max(getattr(self, "_minw", 0), f.measure("000"))
            self.create_text(pad + max(vw, self._minw) + 5 * k, pad + 27 * k,
                             text=self._unit, anchor="nw",
                             font=self._font_sub, fill=CARD_LABEL)
        bh = max(2, int(round(4 * k)))
        by = int(round(h - 26 * k))
        bw = w - 2 * int(pad)
        layers = [rr_layer(bw, bh, 0, 0, bw, bh, R_BAR * k,
                           mix(CARD, "#ffffff", 0.10))]
        if self._shown > 0:
            fw = max(bh, int(round(bw * self._shown)))
            layers.append(rr_layer(bw, bh, 0, 0, fw, bh, R_BAR * k, self._bar))
        bimg = aa_photo(self, bw, bh, layers)
        self._bar_img = bimg
        self.create_image(int(pad), by, anchor="nw", image=bimg)
        self.create_text(pad, h - 17 * k, text=self._sub, anchor="nw",
                         font=self._font_sub, fill=CARD_SUB)


class Badge(tk.Canvas):
    """状态 chip：控件底 + 1px 描边 + 语义色点 + 文字。
    宽度只增不减，计数刷新不抖。"""

    def __init__(self, parent, text, dot=INK, *, k=1.0, outer=None, size=9):
        self.k = k
        self._font = font(parent, size)
        self._text = text
        self._dot = dot
        self._minw = 0
        super().__init__(parent, height=int(round(24 * k)),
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
        self._minw = max(self._minw, int(tw + 36 * self.k))
        super().configure(width=self._minw)

    def _draw(self) -> None:
        w, h = self.winfo_width(), self.winfo_height()
        if w < 8 or h < 8:
            return
        k = self.k
        if getattr(self, "_key", None) != (w, h, self._dot):
            self._key = (w, h, self._dot)
            dr = 3 * k
            cx, cy = 12 * k, h / 2
            self._img = aa_photo(self, w, h, [
                rr_layer(w, h, 0, 0, w, h, R_CHIP * k, STROKE_DIM),
                rr_layer(w, h, 1, 1, w - 1, h - 1, R_CHIP * k - 1, CTL),
                circle_layer(w, h, cx, cy, dr, self._dot)])
            if getattr(self, "_img_item", None) is None:
                self._img_item = self.create_image(0, 0, anchor="nw")
                self._txt_item = self.create_text(0, 0, anchor="w",
                                                  font=self._font)
            self.itemconfigure(self._img_item, image=self._img)
        self.itemconfigure(self._txt_item, text=self._text, fill=INK)
        self.coords(self._txt_item, 21 * k, h / 2)


class VScroll(tk.Canvas):
    """Win11 式细滚动条：没有轨道和箭头，只有圆角细滑块，
    hover / 拖动时变宽变亮；点轨道翻页、滚轮滚动。"""

    def __init__(self, parent, *, command, k=1.0, outer=CARD, **kw):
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
        _, th, y0 = self._geom()
        active = self._grab is not None or self._hover
        tw = max(3, int(round((6 if active else 3) * self.k)))
        thi = int(round(th))
        alpha = 0.62 if self._grab is not None else (0.50 if self._hover else 0.34)
        if getattr(self, "_thumb_key", None) != (tw, thi, alpha):
            self._thumb_key = (tw, thi, alpha)
            self._thumb_img = aa_photo(self, tw, thi, [
                rr_layer(tw, thi, 0, 0, tw, thi, tw / 2,
                         mix(self._outer, "#ffffff", alpha))])
            if getattr(self, "_thumb_item", None) is None:
                self._thumb_item = self.create_image(0, 0, anchor="nw")
            self.itemconfigure(self._thumb_item, image=self._thumb_img)
        self.coords(self._thumb_item, (w - tw) / 2, y0)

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
