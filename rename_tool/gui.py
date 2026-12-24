"""图形界面：Win11 原生云母（Mica）风格，左侧导航 + 右侧内容层。"""

from __future__ import annotations

import os
import queue
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from . import batch, dnd, project, venvfix
from . import ui_widgets as uw

BASE = uw.BASE
BG = uw.BASE
LAYER = uw.LAYER
CARD = uw.CARD
CTL = uw.CTL
INSET = uw.CTL
ACCENT = uw.ACCENT
TEXT = uw.INK
INK = uw.INK
MUTED = uw.MUTED
OK_COLOR = uw.SUCCESS
WARN_COLOR = uw.CAUTION

# 字体族要等 Tk 建好才知道机器上装了哪个，App.__init__ 里补
FONT = "Segoe UI Variable Text"
FONT_SEMI = "Microsoft YaHei UI"
MONO_FONT = "Cascadia Mono"
ICON_FONT = "Segoe Fluent Icons"


def _enable_dpi() -> None:
    """高分屏别糊。"""
    if os.name != "nt":
        return
    try:
        from ctypes import windll
        windll.shcore.SetProcessDpiAwareness(1)
    except Exception:      # noqa: BLE001
        pass


class App(tk.Tk):
    """主窗口。

    尺寸全部按 DPI 比例换算 —— 在 150% 缩放的屏幕上，
    固定写死 960x780 会让窗口只占屏幕一角，内容被挤成一团。
    """

    def __init__(self) -> None:
        # 必须在创建 Tk 之前开关 DPI 感知，否则窗口会被系统缩放得糊掉
        _enable_dpi()
        super().__init__()
        # 96 DPI 是设计基准，其它缩放按比例放大
        self.k = max(1.0, self.winfo_fpixels("1i") / 96.0)

        global FONT, FONT_SEMI, MONO_FONT, ICON_FONT
        FONT = uw.font(self, 10)[0]
        FONT_SEMI = uw.font(self, 10, semi=True)[0]
        MONO_FONT = uw.font(self, 10, mono=True)[0]
        ICON_FONT = uw.font(self, 10, icon=True)[0]

        self.title("PyCharm 项目改名小助手")

        # 屏幕可能又小又高缩放（比如 1280x800 + 150%），
        # 所以尺寸取"设计值"和"屏幕可用空间"的较小者，别让窗口跑到屏幕外。
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        w = min(self.s(980), int(sw * 0.96))
        h = min(self.s(800), int(sh * 0.92))
        self.geometry(f"{w}x{h}+{max(0, (sw - w) // 2)}+{max(0, (sh - h) // 3)}")
        self.minsize(min(self.s(780), int(sw * 0.7)), min(self.s(700), int(sh * 0.75)))

        self.configure(bg=BG)

        # Win11 深色标题栏，和面板一个色系
        if os.name == "nt":
            try:
                import ctypes
                self.update_idletasks()
                hwnd = ctypes.windll.user32.GetParent(self.winfo_id())
                on = ctypes.c_int(1)
                ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    hwnd, 20, ctypes.byref(on), ctypes.sizeof(on))
            except Exception:      # noqa: BLE001
                pass

        self._queue: queue.Queue = queue.Queue()
        self._busy = False
        self._small = False
        self._resize_id = None
        self._plan: project.Plan | None = None
        self._detected: list[venvfix.VenvInfo] = []
        self.batch_items: list[batch.Item] = []
        self._cnt_ok = 0
        self._cnt_bad = 0
        self._status = ("待机", uw.FAINT)

        self._init_style()
        self._build()
        # 窗口建好后再挂拖放：回调只往队列里塞，不在窗口过程里碰 Tk
        self._dnd = dnd.enable_file_drop(
            self, lambda paths: self._queue.put(("drop", list(paths))))
        self.after(80, self._poll)
        # after(16) 想跑满 60fps 需要 1ms 定时器粒度，退出时归还
        uw.hires_timer(True)
        self.bind("<Destroy>", lambda e: uw.hires_timer(False)
                  if e.widget is self else None)

        if os.environ.get("RENAME_HELPER_DIAG"):
            import tempfile
            try:
                Path(tempfile.gettempdir(), "xm_rename_diag.txt").write_text(
                    f"screen={self.winfo_screenwidth()}x{self.winfo_screenheight()} "
                    f"fpixels={self.winfo_fpixels('1i'):.1f} k={self.k:.3f} "
                    f"tk_scaling={self.tk.call('tk', 'scaling')} "
                    f"geometry={self.geometry()}\n",
                    encoding="utf-8",
                )
            except OSError:
                pass

    def s(self, v: float) -> int:
        """按 DPI 缩放一个像素值。"""
        return max(1, int(round(v * self.k)))

    # ------------------------------------------------------------------ 样式

    def _init_style(self) -> None:
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        style.configure(".", font=(FONT, 10), background=BASE, foreground=TEXT)
        style.configure("TFrame", background=BASE)
        style.configure("TLabel", background=BASE, foreground=TEXT)

        # 表格直接坐在卡片上：没有井，行高 32，选中行只提亮不铺色
        style.configure("Batch.Treeview", font=(FONT, 9), rowheight=self.s(32),
                        background=CARD, fieldbackground=CARD,
                        foreground=TEXT, borderwidth=0, relief="flat",
                        bordercolor=CARD, lightcolor=CARD, darkcolor=CARD)
        style.configure("Batch.Treeview.Heading", font=(FONT, 9),
                        background=uw.mix(CARD, "#ffffff", 0.04),
                        foreground=MUTED, relief="flat",
                        borderwidth=0, padding=(self.s(8), self.s(7)))
        style.map("Batch.Treeview.Heading",
                  background=[("active", uw.mix(CARD, "#ffffff", 0.07))])
        style.map("Batch.Treeview",
                  background=[("selected", uw.mix(CARD, "#ffffff", 0.11))],
                  foreground=[("selected", "#ffffff")])

    # ------------------------------------------------------------------ 布局

    def _build(self) -> None:
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        # ------------------------------------------------ 左侧导航
        nav = tk.Frame(self, bg=BASE)
        nav.grid(row=0, column=0, sticky="nsew")

        brand = tk.Frame(nav, bg=BASE)
        brand.pack(fill="x", padx=self.s(18), pady=(self.s(20), self.s(14)))
        side = self.s(32)
        mark = tk.Canvas(brand, width=side, height=side, bg=BASE,
                         highlightthickness=0, bd=0)
        mark.pack(side="left")
        self._mark_img = uw.aa_photo(mark, side, side, [
            uw.rr_layer(side, side, 0, 0, side, side, 7 * self.k, uw.ACCENT)])
        mark.create_image(0, 0, anchor="nw", image=self._mark_img)
        mark.create_text(side / 2, side / 2, text="\ue8ac",
                         font=(ICON_FONT, 14), fill=uw.ON_ACCENT)
        names = tk.Frame(brand, bg=BASE)
        names.pack(side="left", padx=(self.s(10), 0))
        tk.Label(names, text="改名小助手", bg=BASE, fg=uw.INK,
                 font=(FONT_SEMI, 12, "bold"), anchor="w").pack(anchor="w")
        tk.Label(names, text="PyCharm 项目", bg=BASE, fg=uw.MUTED,
                 font=(FONT, 8), anchor="w").pack(anchor="w")

        self.var_tab = tk.StringVar(value="0")
        self.nb = uw.NavView(
            nav, [("项目改名", "0", "\ue8ac"),
                  ("批量改名", "1", "\ue8fd"),
                  ("只修虚拟环境", "2", "\ue90f")],
            self.var_tab, k=self.k, outer=BASE, width=200, item_h=38, size=10)
        self.nb.pack(fill="x", padx=(self.s(8), self.s(6)))
        self.var_tab.trace_add("write", lambda *_a: self._show_page())

        tk.Frame(nav, bg=BASE).pack(fill="both", expand=True)

        foot = tk.Frame(nav, bg=BASE)
        foot.pack(fill="x", padx=self.s(18), pady=(0, self.s(18)))
        self.badge_status = uw.Badge(foot, "待机", uw.FAINT, k=self.k,
                                     outer=BASE)
        self.badge_status.pack(anchor="w")
        self.badge_count = uw.Badge(foot, "还没有项目", uw.FAINT, k=self.k,
                                    outer=BASE)
        self.badge_count.pack(anchor="w", pady=(self.s(8), 0))
        tk.Label(foot, text="改名前请先关闭 PyCharm", bg=BASE, fg=uw.FAINT,
                 font=(FONT, 8), anchor="w").pack(anchor="w",
                                                  pady=(self.s(10), 0))

        # ------------------------------------------------ 右侧内容层
        content = uw.RoundedFrame(self, fill=LAYER, border=uw.STROKE_DIM,
                                  radius=8, outer=BASE, k=self.k,
                                  corners=("nw",))
        content.grid(row=0, column=1, sticky="nsew")
        content.grid_columnconfigure(0, weight=1)
        content.grid_rowconfigure(0, weight=1)

        pages = tk.Frame(content, bg=LAYER)
        pages.grid(row=0, column=0, sticky="nsew", padx=self.s(24),
                   pady=(self.s(18), self.s(10)))
        pages.grid_columnconfigure(0, weight=1)
        pages.grid_rowconfigure(0, weight=1)
        self._pages = []
        self._inners = []
        self._cur_page = None
        self._page_tween = uw._Tween(self)
        for builder in (self._build_rename_tab, self._build_batch_tab,
                        self._build_repair_tab):
            page = tk.Frame(pages, bg=LAYER)
            page.grid(row=0, column=0, sticky="nsew")
            # 内容放内层 place 帧：切页只平移 y，不触发整页重排
            inner = tk.Frame(page, bg=LAYER)
            inner.place(x=0, y=0, relwidth=1, relheight=1)
            builder(inner)
            self._pages.append(page)
            self._inners.append(inner)
        self._show_page()

        logwrap = self._build_log(content)
        logwrap.grid(row=1, column=0, sticky="nsew", padx=self.s(24),
                     pady=(0, self.s(16)))
        self.bind("<Configure>", self._on_resize)

    def _on_resize(self, _e=None) -> None:
        if self._resize_id is not None:
            self.after_cancel(self._resize_id)
        self._resize_id = self.after(60, self._apply_density)

    def _apply_density(self) -> None:
        self._resize_id = None
        small = self.winfo_height() < self.s(760)
        if small == self._small:
            return
        self._small = small
        if small:
            self._stats.grid_remove()
            self.log.configure(height=2)
        else:
            self._stats.grid(**self._stats_gridkw)
            self.log.configure(height=4)

    def _show_page(self) -> None:
        idx = int(self.var_tab.get())
        prev, self._cur_page = self._cur_page, idx
        self._pages[idx].tkraise()
        inner = self._inners[idx]
        if prev is None or prev == idx:
            inner.place_configure(x=0, y=0)
            return
        # 入场：内容从上方 14px 落到位（250ms CubicEase），不会盖住下面的记录区
        self._page_tween.run(-self.s(14), 0, 250,
                             lambda y: inner.place_configure(y=int(round(y))))

    def _set_status(self, text: str, dot: str) -> None:
        self._status = (text, dot)
        self.badge_status.set(text, dot)

    def _field_card(self, parent, row, label: str, var: tk.StringVar,
                    btn_text: str, btn_cmd, on_return=None,
                    on_focus=None) -> None:
        card = uw.RoundedFrame(parent, fill=CARD, border=uw.STROKE,
                               radius=8, outer=LAYER, k=self.k)
        card.grid(row=row, column=0, sticky="ew", pady=(0, self.s(10)))
        card.grid_columnconfigure(0, weight=1)
        tk.Label(card, text=label, bg=CARD, fg=uw.CARD_LABEL,
                 font=(FONT, 9)).grid(
            row=0, column=0, columnspan=2, sticky="w",
            padx=self.s(14), pady=(self.s(10), self.s(6)))
        wrap = uw.RoundedFrame(card, fill=CTL, border=uw.STROKE_DIM,
                               radius=uw.R_CTL, outer=CARD, k=self.k)
        wrap.grid(row=1, column=0, sticky="ew",
                  padx=(self.s(14), self.s(8)), pady=(0, self.s(12)))
        entry = tk.Entry(wrap, textvariable=var, bg=CTL, fg=uw.INK,
                         insertbackground=uw.INK, relief="flat",
                         font=(FONT, 10), highlightthickness=0,
                         disabledbackground=CTL, disabledforeground=MUTED)
        entry.pack(fill="x", padx=self.s(10), pady=self.s(7))
        # WinUI 输入框：聚焦时描边换成强调色
        entry.bind("<FocusIn>", lambda _e: wrap.set_border(uw.ACCENT))
        entry.bind("<FocusOut>", lambda _e: wrap.set_border(uw.STROKE_DIM))
        if on_return:
            entry.bind("<Return>", lambda _e: on_return())
        if on_focus:
            entry.bind("<FocusOut>", lambda _e: on_focus())
        uw.Button(card, btn_text, command=btn_cmd, kind="normal", k=self.k,
                  outer=CARD, size=9, height=32).grid(
            row=1, column=1, sticky="e", padx=(0, self.s(14)),
            pady=(0, self.s(12)))
        return card

    def _detect_card(self, parent, row, height: int) -> tk.Text:
        card = uw.RoundedFrame(parent, fill=CTL, border=uw.STROKE_DIM,
                               radius=8, outer=LAYER, k=self.k)
        card.grid(row=row, column=0, sticky="nsew", pady=(0, self.s(10)))
        card.grid_columnconfigure(0, weight=1)
        card.grid_rowconfigure(0, weight=1)
        txt = tk.Text(card, height=height, bg=CTL, fg=uw.MAIN_INSET,
                      relief="flat", font=(FONT, 9), wrap="word",
                      padx=self.s(10), pady=self.s(8), highlightthickness=0,
                      insertbackground=uw.INK,
                      selectbackground=uw.mix(CTL, "#ffffff", 0.16))
        txt.grid(row=0, column=0, sticky="nsew",
                 padx=self.s(12), pady=self.s(12))
        txt.configure(state="disabled")
        return txt

    def _mode_segmented(self, parent, var: tk.StringVar, outer: str) -> uw.Segmented:
        return uw.Segmented(
            parent, [("能修就修，修不好再重建", project.MODE_AUTO),
                     ("只原位修补", project.MODE_REPAIR),
                     ("直接重建（要联网）", project.MODE_REBUILD)],
            var, k=self.k, outer=outer, height=32, size=9)

    def _page_head(self, page: tk.Frame, title: str, caption: str) -> tk.Frame:
        """页头（标题 + 一句话说明）+ 放内容的 body 帧。"""
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(1, weight=1)
        head = tk.Frame(page, bg=LAYER)
        head.grid(row=0, column=0, sticky="ew", pady=(0, self.s(14)))
        tk.Label(head, text=title, bg=LAYER, fg=uw.INK,
                 font=(FONT_SEMI, 16, "bold"), anchor="w").pack(anchor="w")
        tk.Label(head, text=caption, bg=LAYER, fg=uw.MUTED,
                 font=(FONT, 9), anchor="w").pack(anchor="w",
                                                  pady=(self.s(3), 0))
        body = tk.Frame(page, bg=LAYER)
        body.grid(row=1, column=0, sticky="nsew")
        body.grid_columnconfigure(0, weight=1)
        return body

    def _build_rename_tab(self, page: tk.Frame) -> None:
        body = self._page_head(
            page, "项目改名",
            "改目录名，顺手把 .venv 和 .idea 一起修好 —— 不用重装依赖。")
        body.grid_rowconfigure(3, weight=1)

        self.var_path = tk.StringVar()
        self._field_card(body, 0, "项目目录", self.var_path, "浏览…",
                         self._browse, self._detect, self._detect)

        self.var_name = tk.StringVar()
        self._field_card(body, 1, "新名称", self.var_name, "看看效果",
                         self._preview, self._preview)

        self.lbl_target = tk.Label(
            body, bg=LAYER, fg=MUTED, font=(FONT, 9), anchor="w",
            text="填好新名称后点「看看效果」，会先告诉你它打算做什么。")
        self.lbl_target.grid(row=2, column=0, sticky="ew",
                             pady=(0, self.s(8)))

        self.txt_detect = self._detect_card(body, 3, 5)
        self._set_detect_text("选一个项目目录，这里会显示检测结果。")

        opts = uw.RoundedFrame(body, fill=CARD, border=uw.STROKE, radius=8,
                               outer=LAYER, k=self.k)
        opts.grid(row=4, column=0, sticky="ew", pady=(0, self.s(10)))
        self.var_idea = tk.BooleanVar(value=True)
        self.var_venv = tk.BooleanVar(value=True)
        self.var_ide_sdk = tk.BooleanVar(value=True)
        self.var_scan = tk.BooleanVar(value=True)
        row1 = uw.Flow(opts, bg=CARD, k=self.k, vgap=8)
        row1.pack(fill="x", padx=self.s(14), pady=(self.s(12), self.s(8)))
        for text, var, padl in (
            ("修复 .idea 配置", self.var_idea, 0),
            ("修复虚拟环境", self.var_venv, 20),
            ("同步 PyCharm 配置", self.var_ide_sdk, 20),
            ("扫描旧路径（只报告）", self.var_scan, 20),
        ):
            row1.add(uw.Toggle(row1, text, var, k=self.k, outer=CARD),
                     padl=self.s(padl))
        row2 = tk.Frame(opts, bg=CARD)
        row2.pack(fill="x", padx=self.s(14), pady=(0, self.s(12)))
        tk.Label(row2, text="修复方式", bg=CARD, fg=uw.CARD_LABEL,
                 font=(FONT, 9)).pack(side="left", padx=(0, self.s(10)))
        self.var_mode = tk.StringVar(value=project.MODE_AUTO)
        self._mode_segmented(row2, self.var_mode, CARD).pack(
            side="left", fill="x", expand=True)

        bot = tk.Frame(body, bg=LAYER)
        bot.grid(row=5, column=0, sticky="ew", pady=(0, self.s(2)))
        self.btn_start = uw.Button(bot, "开始改名", command=self._start_rename,
                                   kind="accent", k=self.k, outer=LAYER,
                                   size=11, height=36, padx=24)
        self.btn_start.pack(side="right")
        tk.Label(bot, text="改名前先关 PyCharm · 也可以把文件夹直接拖进窗口。",
                 bg=LAYER, fg=MUTED, font=(FONT, 9)).pack(side="left")

    # (列 id, 表头, 最小宽度, 富余宽度的分配权重)
    _TREE_COLS = (("dir", "项目目录", 150, 16),
                  ("cur", "当前名", 80, 3),
                  ("new", "新名称（双击改）", 110, 4),
                  ("st", "状态", 90, 3))

    def _fit_tree(self) -> None:
        """列宽自己算：ttk 只会把富余宽度分给可拉伸的列，窗口变窄时不会收，
        窄窗口下状态列会被直接裁掉。"""
        avail = self.tree.winfo_width()
        if avail < 50:
            return
        mins = [self.s(c[2]) for c in self._TREE_COLS]
        if avail <= sum(mins):
            widths = mins
        else:
            extra = avail - sum(mins)
            wsum = sum(c[3] for c in self._TREE_COLS)
            widths = [m + extra * c[3] // wsum
                      for m, c in zip(mins, self._TREE_COLS)]
        for (cid, *_rest), w in zip(self._TREE_COLS, widths):
            self.tree.column(cid, width=w)

    def _build_batch_tab(self, page: tk.Frame) -> None:
        body = self._page_head(
            page, "批量改名",
            "给一批项目统一加前缀或换词；逐项执行，一项失败不影响其它项。")
        body.grid_rowconfigure(2, weight=1)

        bar = tk.Frame(body, bg=LAYER)
        bar.grid(row=0, column=0, sticky="ew", pady=(0, self.s(10)))
        for text, cmd, padl in (
            ("添加项目…", self._batch_add_dir, 0),
            ("加整个文件夹…", self._batch_add_folder, 8),
            ("移除选中", self._batch_remove, 8),
            ("清空", self._batch_clear, 8),
        ):
            uw.Button(bar, text, command=cmd, kind="normal", k=self.k,
                      outer=LAYER, size=9, height=30).pack(
                side="left", padx=(self.s(padl), 0))
        self.lbl_bcount = tk.Label(bar, text="还没有项目", bg=LAYER, fg=MUTED,
                                   font=(FONT, 9))
        self.lbl_bcount.pack(side="right")

        stats = tk.Frame(body, bg=LAYER)
        stats.grid(row=1, column=0, sticky="ew", pady=(0, self.s(10)))
        self._stats = stats
        self._stats_gridkw = dict(row=1, column=0, sticky="ew",
                                  pady=(0, self.s(10)))
        for i in range(4):
            stats.grid_columnconfigure(i, weight=1, uniform="stat")
        self.stat_total = uw.StatCard(
            stats, "项目总数", k=self.k, height=92, unit="个",
            bar=uw.mix(CARD, "#ffffff", 0.45), outer=LAYER)
        self.stat_ready = uw.StatCard(stats, "就绪可改", k=self.k, height=92,
                                      unit="个", bar=uw.ACCENT, outer=LAYER)
        self.stat_ok = uw.StatCard(stats, "已成功", k=self.k, height=92,
                                   unit="个", bar=uw.SUCCESS, outer=LAYER)
        self.stat_bad = uw.StatCard(stats, "有问题", k=self.k, height=92,
                                    unit="个", bar=uw.CRITICAL, outer=LAYER)
        for i, card in enumerate((self.stat_total, self.stat_ready,
                                  self.stat_ok, self.stat_bad)):
            card.grid(row=0, column=i, sticky="ew",
                      padx=(0 if i == 0 else self.s(8), 0))
        self.stat_total.set(0, "等待添加项目")
        self.stat_ready.set(0, "填好新名称就就绪")
        self.stat_ok.set(0, "本次会话累计")
        self.stat_bad.set(0, "失败或部分完成")

        treecard = uw.RoundedFrame(body, fill=CARD, border=uw.STROKE,
                                   radius=8, outer=LAYER, k=self.k)
        treecard.grid(row=2, column=0, sticky="nsew", pady=(0, self.s(10)))
        treecard.grid_columnconfigure(0, weight=1)
        treecard.grid_rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(treecard, columns=("dir", "cur", "new", "st"),
                                 show="headings", style="Batch.Treeview",
                                 selectmode="extended", height=5)
        for cid, text, minw, _weight in self._TREE_COLS:
            self.tree.heading(cid, text=text, anchor="w")
            self.tree.column(cid, width=self.s(minw), minwidth=self.s(minw),
                             anchor="w", stretch=False)
        self.tree.grid(row=0, column=0, sticky="nsew",
                       padx=(self.s(12), 0), pady=self.s(12))
        self.tree.bind("<Configure>", lambda _e: self._fit_tree())
        sb = uw.VScroll(treecard, command=self.tree.yview, k=self.k, outer=CARD)
        self.tree.configure(yscrollcommand=sb.set)
        sb.grid(row=0, column=1, sticky="ns", pady=self.s(12),
                padx=(self.s(4), self.s(8)))
        self.tree.bind("<MouseWheel>",
                       lambda e: self.tree.yview_scroll(-1 if e.delta > 0 else 1, "units"))

        self.tree.tag_configure("todo", foreground=MUTED)
        self.tree.tag_configure("bad", foreground=uw.CRITICAL)
        self.tree.tag_configure("ok", foreground=uw.SUCCESS)
        self.tree.tag_configure("warn", foreground=uw.CAUTION)
        self.tree.bind("<Double-1>", self._batch_edit_cell)
        self.tree.bind("<Delete>", lambda _e: self._batch_remove())

        rules = uw.RoundedFrame(body, fill=CARD, border=uw.STROKE, radius=8,
                                outer=LAYER, k=self.k)
        rules.grid(row=3, column=0, sticky="ew", pady=(0, self.s(10)))
        inner = uw.Flow(rules, bg=CARD, k=self.k, vgap=8)
        inner.pack(fill="x", padx=self.s(14), pady=self.s(10))
        inner.add(tk.Label(inner, text="命名规则", bg=CARD, fg=uw.CARD_LABEL,
                           font=(FONT, 9)))

        def rule_entry(var: tk.StringVar, label: str, width: int = 6):
            inner.add(tk.Label(inner, text=label, bg=CARD, fg=MUTED,
                               font=(FONT, 9)), padl=self.s(10), padr=self.s(4))
            wrap = uw.RoundedFrame(inner, fill=CTL, border=uw.STROKE_DIM,
                                   radius=uw.R_CTL, outer=CARD, k=self.k)
            inner.add(wrap)
            ent = tk.Entry(wrap, textvariable=var, width=width, bg=CTL,
                           fg=uw.INK, insertbackground=uw.INK, relief="flat",
                           font=(FONT, 9), highlightthickness=0)
            ent.pack(padx=self.s(8), pady=self.s(4))
            ent.bind("<FocusIn>", lambda _e: wrap.set_border(uw.ACCENT))
            ent.bind("<FocusOut>", lambda _e: wrap.set_border(uw.STROKE_DIM))

        self.var_b_prefix = tk.StringVar()
        self.var_b_suffix = tk.StringVar()
        self.var_b_find = tk.StringVar()
        self.var_b_replace = tk.StringVar()
        rule_entry(self.var_b_prefix, "前缀")
        rule_entry(self.var_b_suffix, "后缀")
        rule_entry(self.var_b_find, "把")
        rule_entry(self.var_b_replace, "换成")

        inner.add(uw.Button(inner, "应用到全部",
                            command=lambda: self._batch_apply_rule(True),
                            kind="normal", k=self.k, outer=CARD, size=9,
                            height=28), padl=self.s(12))
        inner.add(uw.Button(inner, "只应用选中",
                            command=lambda: self._batch_apply_rule(False),
                            kind="normal", k=self.k, outer=CARD, size=9,
                            height=28), padl=self.s(6))

        optrow = uw.Flow(body, bg=LAYER, k=self.k, vgap=8)
        optrow.grid(row=4, column=0, sticky="ew", pady=(0, self.s(8)))
        self.var_b_idea = tk.BooleanVar(value=True)
        self.var_b_venv = tk.BooleanVar(value=True)
        self.var_b_scan = tk.BooleanVar(value=False)
        self.var_b_stop = tk.BooleanVar(value=False)
        for text, var, padl in (
            ("修复 .idea 配置", self.var_b_idea, 0),
            ("修复虚拟环境", self.var_b_venv, 20),
            ("顺手扫旧路径（慢，只报告）", self.var_b_scan, 20),
            ("某一项失败就停下", self.var_b_stop, 20),
        ):
            optrow.add(uw.Toggle(optrow, text, var, k=self.k, outer=LAYER),
                       padl=self.s(padl))

        modrow = tk.Frame(body, bg=LAYER)
        modrow.grid(row=5, column=0, sticky="ew", pady=(0, self.s(10)))
        tk.Label(modrow, text="修复方式", bg=LAYER, fg=uw.CARD_LABEL,
                 font=(FONT, 9)).pack(side="left", padx=(0, self.s(10)))
        self.var_b_mode = tk.StringVar(value=project.MODE_AUTO)
        self._mode_segmented(modrow, self.var_b_mode, LAYER).pack(
            side="left", fill="x", expand=True)

        bot = tk.Frame(body, bg=LAYER)
        bot.grid(row=6, column=0, sticky="ew", pady=(0, self.s(2)))
        self.btn_batch = uw.Button(bot, "开始批量改名", command=self._start_batch,
                                   kind="accent", k=self.k, outer=LAYER,
                                   size=11, height=36, padx=24)
        self.btn_batch.pack(side="right")
        self.lbl_bhint = tk.Label(
            bot, bg=LAYER, fg=MUTED, font=(FONT, 9),
            text="规则基于原目录名计算，连点两次不会叠加 · 也可直接拖入项目或文件夹。")
        self.lbl_bhint.pack(side="left")

    def _build_repair_tab(self, page: tk.Frame) -> None:
        body = self._page_head(
            page, "救回已经改坏的项目",
            "给那些已经改过名、pip 报「Fatal error in launcher」的项目用。")
        body.grid_rowconfigure(2, weight=1)

        self.var_path2 = tk.StringVar()
        self._field_card(body, 0, "项目目录", self.var_path2, "浏览…",
                         lambda: self._browse(self.var_path2, self._detect_repair),
                         self._detect_repair, self._detect_repair)

        tk.Label(body, bg=LAYER, fg=MUTED, font=(FONT, 9), justify="left",
                 anchor="w",
                 text="工具会从 exe 里反推出它记住的旧路径，改回当前路径，不重装任何包。\n"
                      "旧路径不用你告诉它；PyCharm 全局配置里指向旧路径的条目也会一并同步。"
                 ).grid(row=1, column=0, sticky="ew", pady=(0, self.s(8)))

        self.txt_detect2 = self._detect_card(body, 2, 8)

        bot = tk.Frame(body, bg=LAYER)
        bot.grid(row=3, column=0, sticky="ew", pady=(0, self.s(2)))
        self.btn_repair = uw.Button(bot, "开始修复", command=self._start_repair,
                                    kind="accent", k=self.k, outer=LAYER,
                                    size=11, height=36, padx=24)
        self.btn_repair.pack(side="right")
        tk.Label(bot, text="只修虚拟环境，不动目录名 · 也可以把文件夹拖进来。",
                 bg=LAYER, fg=MUTED, font=(FONT, 9)).pack(side="left")

    def _build_log(self, parent: tk.Widget) -> tk.Frame:
        wrap = uw.RoundedFrame(parent, fill=CARD, border=uw.STROKE, radius=8,
                               outer=LAYER, k=self.k)
        wrap.grid_columnconfigure(0, weight=1)
        wrap.grid_rowconfigure(1, weight=1)

        head = tk.Frame(wrap, bg=CARD)
        head.grid(row=0, column=0, columnspan=2, sticky="ew",
                  padx=self.s(14), pady=(self.s(10), 0))
        tk.Label(head, text="执行记录", bg=CARD, fg=uw.CARD_LABEL,
                 font=(FONT, 9)).pack(side="left")
        uw.Button(head, "清空", command=self._clear_log, kind="normal",
                  k=self.k, outer=CARD, size=9, height=24,
                  padx=12).pack(side="right")

        self.log = tk.Text(wrap, height=4, bg=CARD, fg=uw.MAIN_CARD, relief="flat",
                           font=(MONO_FONT, 9), wrap="word",
                           padx=self.s(14), pady=self.s(8),
                           insertbackground=uw.MAIN_CARD, highlightthickness=0,
                           selectbackground=uw.mix(CARD, "#ffffff", 0.16))
        self.log.grid(row=1, column=0, sticky="nsew",
                      padx=(self.s(12), 0), pady=(self.s(4), self.s(12)))
        sb = uw.VScroll(wrap, command=self.log.yview, k=self.k, outer=CARD)
        self.log.configure(yscrollcommand=sb.set)
        sb.grid(row=1, column=1, sticky="ns", pady=(self.s(4), self.s(12)),
                padx=(self.s(4), self.s(8)))
        return wrap

    # ------------------------------------------------------------------ 动作

    def _browse(self, var: tk.StringVar | None = None, after=None) -> None:
        var = var or self.var_path
        init = var.get().strip() or str(Path.home() / "Projects")
        picked = filedialog.askdirectory(title="选一个项目目录", initialdir=init)
        if not picked:
            return
        var.set(os.path.normpath(picked))
        if after:
            after()

    def _log(self, msg: str) -> None:
        self._queue.put(str(msg))

    def _append_log(self, msg: str) -> None:
        self.log.insert("end", msg + "\n")
        self.log.see("end")

    def _clear_log(self) -> None:
        self.log.delete("1.0", "end")

    def _poll(self) -> None:
        try:
            while True:
                item = self._queue.get_nowait()
                # 单条事件出错不能停掉整个轮询，否则界面会从此全冻住
                try:
                    if isinstance(item, tuple):
                        kind = item[0]
                        if kind == "log":
                            self._append_log(item[1])
                        elif kind == "done":
                            self._finish(*item[1:])
                        elif kind == "detect":
                            self._show_detect(*item[1:])
                        elif kind == "row":
                            self._mark_row(item[1], item[2])
                        elif kind == "batchdone":
                            self._finish_batch(*item[1:])
                        elif kind == "drop":
                            self._on_drop(item[1])
                    else:
                        self._append_log(item)
                except Exception:      # noqa: BLE001
                    import traceback
                    self._append_log("界面处理出错：\n"
                                     + traceback.format_exc(limit=3))
        except queue.Empty:
            pass
        self.after(80, self._poll)

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        state = "disabled" if busy else "normal"
        self.btn_start.configure(state=state)
        self.btn_batch.configure(state=state)
        self.btn_repair.configure(state=state)
        self.configure(cursor="watch" if busy else "")
        if busy:
            self._set_status("执行中", uw.PURPLE)

    # ------------------------------------------------------------------ 拖入

    def _on_drop(self, raw_paths: list[str]) -> None:
        """处理从资源管理器拖进来的路径。

        单个文件夹：直接填进当前页并开始检测。
        多个文件夹：自动切到批量页，像「加整个文件夹」那样识别项目。
        """
        if self._busy:
            self._append_log("正在执行，拖进来的先不处理。")
            return

        dirs: list[Path] = []
        seen: set[str] = set()
        for raw in raw_paths:
            try:
                p = Path(os.path.abspath(raw))
            except (OSError, ValueError):
                continue
            if p.is_file():
                p = p.parent                 # 拖的是文件就按它所在的目录算
            if not p.is_dir() or p.parent == p:
                continue                     # 盘符根目录不要
            key = os.path.normcase(str(p))
            if key in seen:
                continue
            seen.add(key)
            dirs.append(p)

        if not dirs:
            self._append_log("拖进来的东西里没有可用的文件夹。")
            return

        tab = int(self.var_tab.get())
        if len(dirs) > 1 and tab != 1:
            self._set_status("已拖入多个目录", uw.BLUE)
            self.nb.select(1)                # 会自动切页
            tab = 1

        if tab == 1:
            self._drop_into_batch(dirs)
            return

        target = dirs[0]
        var = self.var_path2 if tab == 2 else self.var_path
        old_name = Path(var.get().strip()).name if var.get().strip() else ""
        var.set(str(target))
        self._append_log(f"拖入：{target}")

        if tab == 0:
            cur = self.var_name.get().strip()
            if not cur or cur == old_name:
                self.var_name.set(target.name)
            self.lbl_target.configure(text="已拖入，正在看这个项目…",
                                      foreground=MUTED)
            self._detect()
        else:
            self._detect_repair()

    def _drop_into_batch(self, dirs: list[Path]) -> None:
        to_add: list[Path] = []
        skipped = 0
        for p in dirs:
            if batch.looks_like_project(p):
                to_add.append(p)
                continue
            kids = batch.find_children(p)
            if kids:
                to_add.extend(kids)          # 拖的是装着多个项目的文件夹
            else:
                skipped += 1
        added = self._batch_add_paths(to_add)
        msg = f"拖入 {len(dirs)} 项 → 加入 {added} 个项目"
        if skipped:
            msg += f"（{skipped} 个不像项目，跳过）"
        elif not added:
            msg += "（都已在列表里）"
        self._append_log(msg)

    # ------------------------------------------------------------------ 检测

    def _detect(self) -> None:
        path = self.var_path.get().strip()
        if not path:
            return
        root = Path(os.path.abspath(path))
        if not root.is_dir():
            self._set_detect_text("目录不存在。")
            return
        self._set_detect_text("检测中…")
        self._set_status("检测中", uw.BLUE)
        if not self.var_name.get().strip():
            self.var_name.set(root.name)

        def work() -> None:
            try:
                venvs = venvfix.detect(root)
                lines = []
                lines.append(f"项目名：{root.name}")
                lines.append(f"位置：{root}")
                if (root / ".idea").is_dir():
                    lines.append(".idea 配置：有（会一并修复模块名和里面的绝对路径）")
                else:
                    lines.append(".idea 配置：没有")
                lines.append(f"Git 仓库：{'有' if (root / '.git').exists() else '没有'}")
                lines.append("")
                if venvs:
                    for v in venvs:
                        eps = venvfix.entry_points(v)
                        lines.append(f"虚拟环境：{v.root.name}   （Python {v.version or '?'}）")
                        lines.append(f"  入口程序：{len(eps)} 个"
                                     + ("  →  " + "、".join(Path(e.split(' → ')[0]).name
                                                            for e in eps[:6]) if eps else ""))
                        olds = venvfix.guess_old_roots(v, root)
                        if olds:
                            lines.append(f"  ⚠ 它以为项目在：{olds[0]}（已经失效，需要修）")
                            if len(olds) > 1:
                                lines.append(f"     共 {len(olds)} 段历史路径，都会修")
                        else:
                            lines.append("  ✓ 路径指向正确")
                else:
                    lines.append("虚拟环境：没找到（只改目录名）")
                self._queue.put(("detect", "\n".join(lines), None))
            except Exception as exc:      # noqa: BLE001
                self._queue.put(("detect", f"检测出错：{exc}", None))

        threading.Thread(target=work, daemon=True).start()

    def _detect_repair(self) -> None:
        path = self.var_path2.get().strip()
        if not path:
            return
        root = Path(os.path.abspath(path))
        if not root.is_dir():
            self._set_detect2("目录不存在。")
            return
        self._set_detect2("检测中…")
        self._set_status("检测中", uw.BLUE)

        def work() -> None:
            try:
                venvs = venvfix.detect(root)
                if not venvs:
                    self._queue.put(("detect", "没找到虚拟环境。", 2))
                    return
                lines = []
                for v in venvs:
                    lines.append(f"虚拟环境：{v.root}")
                    eps = venvfix.entry_points(v)
                    olds = venvfix.guess_old_roots(v, root)
                    if olds:
                        lines.append(f"  ⚠ 记录的旧路径：{olds[0]}")
                        for other in olds[1:]:
                            lines.append(f"                  {other}")
                        if len(olds) > 1:
                            lines.append(f"     （共 {len(olds)} 段历史路径，都会修好）")
                        lines.append(f"  → 将改成：{root}")
                    else:
                        lines.append("  ✓ 路径已经是对的，不用修")
                    lines.append(f"  入口程序 {len(eps)} 个：")
                    for e in eps[:10]:
                        lines.append(f"    {e}")
                    if len(eps) > 10:
                        lines.append(f"    …还有 {len(eps) - 10} 个")
                    lines.append("")
                self._queue.put(("detect", "\n".join(lines), 2))
            except Exception as exc:      # noqa: BLE001
                self._queue.put(("detect", f"检测出错：{exc}", 2))

        threading.Thread(target=work, daemon=True).start()

    def _show_detect(self, text: str, tab: int | None) -> None:
        if tab == 2:
            self._set_detect2(text)
        else:
            self._set_detect_text(text)
        if "⚠" in text or "出错" in text:
            self._set_status("需注意", uw.AMBER)
        else:
            self._set_status("待机", uw.FAINT)

    def _set_detect_text(self, text: str) -> None:
        self.txt_detect.configure(state="normal")
        self.txt_detect.delete("1.0", "end")
        self.txt_detect.insert("1.0", text)
        self.txt_detect.configure(state="disabled")

    def _set_detect2(self, text: str) -> None:
        self.txt_detect2.configure(state="normal")
        self.txt_detect2.delete("1.0", "end")
        self.txt_detect2.insert("1.0", text)
        self.txt_detect2.configure(state="disabled")

    # ------------------------------------------------------------------ 批量

    def batch_paths(self) -> list[Path]:
        return [it.path for it in self.batch_items]

    def _batch_add_paths(self, paths_: list[Path]) -> int:
        existing = {os.path.normcase(str(p)) for p in self.batch_paths()}
        added = 0
        for p in paths_:
            p = Path(os.path.abspath(str(p)))
            key = os.path.normcase(str(p))
            if key in existing or not p.is_dir():
                continue
            existing.add(key)
            self.batch_items.append(batch.Item(path=p, new_name=""))
            added += 1
        if added:
            self._rebuild_tree()
        return added

    def _batch_add_dir(self) -> None:
        if self._busy:
            return
        init = self.var_path.get().strip() or str(Path.home() / "Projects")
        picked = filedialog.askdirectory(title="选一个项目目录", initialdir=init)
        if not picked:
            return
        root = Path(os.path.normpath(picked))
        if batch.looks_like_project(root):
            self._batch_add_paths([root])
            return

        kids = batch.find_children(root)
        if kids:
            preview = "\n".join("· " + k.name for k in kids[:8])
            if len(kids) > 8:
                preview += f"\n…还有 {len(kids) - 8} 个"
            if messagebox.askyesno(
                "这本身不是一个项目",
                f"「{root.name}」本身不像项目，但它下面有 {len(kids)} 个：\n\n"
                f"{preview}\n\n要把它们都加进来吗？",
            ):
                self._batch_add_paths(kids)
            return
        messagebox.showinfo("不像项目",
                            "这个目录里没找到项目特征（.idea、.venv、*.py 之类）。")

    def _batch_add_folder(self) -> None:
        if self._busy:
            return
        init = self.var_path.get().strip() or str(Path.home() / "Projects")
        picked = filedialog.askdirectory(title="选一个装着多个项目的文件夹",
                                        initialdir=init)
        if not picked:
            return
        kids = batch.find_children(picked)
        if not kids:
            messagebox.showinfo("没找到项目",
                                "这个文件夹下面没有看起来像项目的子目录。")
            return
        n = self._batch_add_paths(kids)
        self._append_log(f"从 {picked} 里加了 {n} 个项目")

    def _batch_remove(self) -> None:
        if self._busy:
            return
        sel = self.tree.selection()
        if not sel:
            return
        drop = {int(s[1:]) for s in sel}
        self.batch_items = [it for i, it in enumerate(self.batch_items)
                            if i not in drop]
        self._rebuild_tree()

    def _batch_clear(self) -> None:
        if self._busy or not self.batch_items:
            return
        if messagebox.askyesno(
            "清空列表",
            f"把 {len(self.batch_items)} 个项目从列表里去掉？\n"
            "（只是清空列表，硬盘上的项目一个都不动）",
        ):
            self.batch_items.clear()
            self._rebuild_tree()

    def _batch_apply_rule(self, all_rows: bool) -> None:
        if self._busy:
            return
        if all_rows:
            targets = list(range(len(self.batch_items)))
        else:
            targets = [int(s[1:]) for s in self.tree.selection()]
        if not targets:
            messagebox.showinfo("先选一行", "在列表里选中要应用规则的项目。")
            return

        prefix = self.var_b_prefix.get().strip()
        suffix = self.var_b_suffix.get().strip()
        find, replace = self.var_b_find.get(), self.var_b_replace.get()
        if not any((prefix, suffix, find)):
            messagebox.showinfo("规则是空的",
                                "至少填一个「前缀」「后缀」或「把…换成」。")
            return

        for i in targets:
            it = self.batch_items[i]
            it.new_name = batch.apply_rule(it.current_name, prefix, suffix,
                                           find, replace)
        self._refresh_batch()

    def _rebuild_tree(self) -> None:
        self.tree.delete(*self.tree.get_children())
        for i in range(len(self.batch_items)):
            self.tree.insert("", "end", iid=f"b{i}", values=("", "", "", ""))
        self._refresh_batch()

    def _refresh_batch(self) -> None:
        problems = batch.check_items(self.batch_items, require_name=False)
        for i, it in enumerate(self.batch_items):
            iid = f"b{i}"
            if not self.tree.exists(iid):
                continue
            name = it.new_name.strip()
            if i in problems:
                status, tag = problems[i], "bad"
            elif not name:
                status, tag = "待填新名称", "todo"
            elif name == it.current_name:
                status, tag = "和原名一样", "todo"
            else:
                status, tag = "就绪", ""
            self.tree.item(iid, values=(str(it.path), it.current_name, name, status),
                           tags=(tag,) if tag else ())

        total = len(self.batch_items)
        if not total:
            self.lbl_bcount.configure(text="还没有项目")
            self.stat_total.set(0, "等待添加项目", 0)
            self.stat_ready.set(0, "填好新名称就就绪", 0)
            self.badge_count.set("还没有项目", uw.FAINT)
            return
        filled = [i for i, it in enumerate(self.batch_items) if it.new_name.strip()]
        ready = len([i for i in filled if i not in problems])
        text = f"共 {total} 个 · 已填 {len(filled)} 个 · 可改 {ready} 个"
        if problems:
            text += f" · 有问题 {len(problems)} 个"
        self.lbl_bcount.configure(text=text)
        self.stat_total.set(total, "已加入列表", 1.0 if total else 0)
        self.stat_ready.set(ready, f"已填 {len(filled)} 个",
                            ready / total if total else 0)
        self.stat_bad.set(len(problems), "重名或非法字符" if problems else "一切正常",
                          len(problems) / total if total else 0,
                          uw.PINK if problems else uw.GREEN)
        self.badge_count.set(f"项目 {total} · 可改 {ready}",
                             uw.GREEN if ready else uw.INK)

    def _batch_edit_cell(self, event) -> None:
        if self._busy:
            return
        if self.tree.identify("region", event.x, event.y) != "cell":
            return
        col = self.tree.identify_column(event.x)
        if col != "#3":                      # 只让「新名称」那一列可编辑
            return
        iid = self.tree.identify_row(event.y)
        if not iid:
            return
        bbox = self.tree.bbox(iid, col)
        if not bbox:
            return
        x, y, w, h = bbox

        idx = int(iid[1:])
        entry = tk.Entry(self.tree, font=(FONT, 9), bg=CTL, fg=uw.INK,
                         insertbackground=uw.INK, relief="flat",
                         highlightthickness=1, highlightbackground=uw.ACCENT)
        entry.place(x=x, y=y, width=w, height=h)
        entry.insert(0, self.batch_items[idx].new_name)
        entry.select_range(0, "end")
        entry.focus_set()

        state = {"closed": False}

        def commit(_e=None) -> None:
            if state["closed"]:
                return
            state["closed"] = True
            self.batch_items[idx].new_name = entry.get().strip()
            entry.destroy()
            self._refresh_batch()

        def cancel(_e=None) -> None:
            if state["closed"]:
                return
            state["closed"] = True
            entry.destroy()

        entry.bind("<Return>", commit)
        entry.bind("<FocusOut>", commit)
        entry.bind("<Escape>", cancel)

    # ------------------------------------------------------------------ 预览

    def _make_opts(self, name: str) -> project.Options:
        return project.Options(
            new_name=name,
            fix_idea=self.var_idea.get(),
            fix_venv=self.var_venv.get(),
            venv_mode=self.var_mode.get(),
            scan_others=self.var_scan.get(),
            fix_ide_sdk=self.var_ide_sdk.get(),
            fix_ide_ws=self.var_ide_sdk.get(),
        )

    def _make_batch_opts(self, name: str) -> project.Options:
        return project.Options(
            new_name=name,
            fix_idea=self.var_b_idea.get(),
            fix_venv=self.var_b_venv.get(),
            venv_mode=self.var_b_mode.get(),
            scan_others=self.var_b_scan.get(),
            fix_ide_sdk=self.var_b_idea.get(),      # 批量页不另设开关，跟「修复 .idea」联动
            fix_ide_ws=self.var_b_idea.get(),
        )

    def _preview(self, quiet: bool = False) -> project.Plan | None:
        path = self.var_path.get().strip()
        name = self.var_name.get().strip()
        if not path:
            if not quiet:
                messagebox.showinfo("还差一步", "先选一个项目目录。")
            return None
        if not name:
            if not quiet:
                messagebox.showinfo("还差一步", "填一下新名称。")
            return None

        opts = self._make_opts(name)
        plan = project.build_plan(path, name, opts)

        if plan.blockers:
            self.lbl_target.configure(text="✗ " + "；".join(plan.blockers),
                                      foreground=uw.RED)
            if not quiet:
                messagebox.showwarning("改不了", "\n".join(plan.blockers))
            return None

        self.lbl_target.configure(text=f"→ 将改到：{plan.new_root}", foreground=MUTED)
        if not quiet:
            lines = [f"目录：{plan.old_root.name}  →  {plan.new_name}"]
            if plan.venvs:
                lines.append(f"虚拟环境：{len(plan.venvs)} 个，会被修好")
            if plan.idea:
                lines.append(".idea：会修模块名和绝对路径")
                if self.var_ide_sdk.get():
                    lines.append("PyCharm 配置：会同步全局解释器表和终端记忆目录（终端标签停在旧目录的问题）")
            for w in plan.warnings:
                lines.append(f"提醒：{w}")
            self._append_log("— 预演 —")
            for ln in lines:
                self._append_log("  " + ln)
        return plan

    # ------------------------------------------------------------------ 执行

    def _start_rename(self) -> None:
        if self._busy:
            return
        plan = self._preview(quiet=True)
        if not plan:
            return

        detail = f"「{plan.old_root.name}」将改名为「{plan.new_name}」\n\n"
        if plan.venvs:
            detail += "虚拟环境会一并修好（不重装依赖）。\n"
        detail += "\n改名前请确认 PyCharm 已经关掉。要继续吗？"
        if not messagebox.askyesno("确认改名", detail):
            return

        opts = self._make_opts(plan.new_name)
        self._set_busy(True)
        self._append_log(f"=== 开始改名：{plan.old_root.name} → {plan.new_name} ===")

        def work() -> None:
            try:
                fresh = project.build_plan(plan.old_root, plan.new_name, opts)
                if not fresh.ok:
                    self._queue.put(("done", False, "；".join(fresh.blockers), None))
                    return
                res = project.execute(fresh, opts, self._log)
                self._queue.put(("done", res.ok, res.fatal or "", res))
            except Exception as exc:      # noqa: BLE001
                self._queue.put(("done", False, f"出错了：{exc}", None))

        threading.Thread(target=work, daemon=True).start()

    def _start_repair(self) -> None:
        if self._busy:
            return
        path = self.var_path2.get().strip()
        if not path:
            messagebox.showinfo("还差一步", "先选一个项目目录。")
            return
        root = Path(os.path.abspath(path))
        if not root.is_dir():
            messagebox.showwarning("目录不存在", str(root))
            return
        if not venvfix.detect(root):
            messagebox.showinfo("没找到虚拟环境", "这个目录下没有可修的虚拟环境。")
            return

        self._set_busy(True)
        self._append_log(f"=== 开始修复：{root} ===")
        opts = project.Options(new_name="")

        def work() -> None:
            try:
                res = project.repair_only(root, opts, self._log)
                self._queue.put(("done", res.ok, res.fatal or "", res))
            except Exception as exc:      # noqa: BLE001
                self._queue.put(("done", False, f"出错了：{exc}", None))

        threading.Thread(target=work, daemon=True).start()

    def _start_batch(self) -> None:
        if self._busy:
            return
        if not self.batch_items:
            messagebox.showinfo("还是空的", "先把要改名的项目加进来。")
            return

        problems = batch.check_items(self.batch_items)      # 这次要求必须填名字
        total = len(self.batch_items)
        ready = total - len(problems)
        if not ready:
            lines = [f"· {self.batch_items[i].current_name} — {msg}"
                     for i, msg in list(problems.items())[:10]]
            messagebox.showwarning("没有可以改的", "\n".join(lines))
            return

        detail = f"共 {total} 个项目，其中 {ready} 个会改"
        if problems:
            detail += f"，{len(problems)} 个会跳过"
        detail += "\n\n改之前请确认 PyCharm 都关掉了。要继续吗？"
        if not messagebox.askyesno("确认批量改名", detail):
            return

        items = list(self.batch_items)
        stop = self.var_b_stop.get()
        self._cnt_ok = 0
        self._cnt_bad = 0
        self.stat_ok.set(0, "进行中…", 0)
        self.stat_bad.set(0, "进行中…", 0)
        self._set_busy(True)
        self._append_log(f"### 批量改名开始，共 {len(items)} 个")

        def work() -> None:
            try:
                rep = batch.run_batch(
                    items, self._make_batch_opts, self._log,
                    on_row=lambda i, o: self._queue.put(("row", i, o)),
                    stop_on_error=stop,
                )
                self._queue.put(("batchdone", rep, ""))
            except Exception as exc:      # noqa: BLE001
                self._queue.put(("batchdone", None, f"出错了：{exc}"))

        threading.Thread(target=work, daemon=True).start()

    def _mark_row(self, idx: int, out) -> None:
        iid = f"b{idx}"
        if not self.tree.exists(iid):
            return
        label, tag = {
            "ok": ("✓ 已改名", "ok"),
            "partial": ("⚠ 目录改了，环境有问题", "warn"),
            "failed": ("✗ " + (out.message or "失败")[:30], "bad"),
            "skipped": ("— " + (out.message or "跳过")[:30], "todo"),
        }.get(out.status, (out.message, ""))
        self.tree.item(iid, tags=(tag,) if tag else ())

        values = list(self.tree.item(iid, "values"))
        if len(values) >= 4:
            plan = out.result.plan if out.result else None
            if out.status in ("ok", "partial") and plan is not None:
                # 目录真的搬走了，表格得跟着现实走，否则再点一次会全是"目录不存在"
                out.item.path = plan.new_root
                values[0] = str(plan.new_root)
                values[1] = plan.new_name
            values[2] = out.item.new_name
            values[3] = label
            self.tree.item(iid, values=values)
        self.tree.see(iid)

        total = max(1, len(self.batch_items))
        if out.status == "ok":
            self._cnt_ok += 1
            self.stat_ok.set(self._cnt_ok, "目录与环境都修好",
                             self._cnt_ok / total)
        elif out.status in ("partial", "failed"):
            self._cnt_bad += 1
            self.stat_bad.set(self._cnt_bad, "失败或部分完成",
                              self._cnt_bad / total, uw.PINK)

    def _finish_batch(self, rep, err: str = "") -> None:
        self._set_busy(False)
        if rep is None:
            self._append_log(f"失败：{err}")
            self._set_status("失败", uw.RED)
            messagebox.showerror("没成功", err)
            return
        self._append_log("### 批量改名结束")
        self.lbl_bcount.configure(
            text=f"共 {len(rep.outcomes)} 个 · 成功 {rep.count('ok')}"
                 f" · 部分 {rep.count('partial')} · 失败 {rep.count('failed')}"
                 f" · 跳过 {rep.count('skipped')}")
        total = max(1, len(rep.outcomes))
        self.stat_ok.set(rep.count("ok"), "目录与环境都修好",
                         rep.count("ok") / total)
        bad = rep.count("partial") + rep.count("failed")
        self.stat_bad.set(bad, "失败或部分完成", bad / total,
                          uw.PINK if bad else uw.GREEN)
        self._set_status("完成" if rep.ok else "需注意",
                         uw.GREEN if rep.ok else uw.AMBER)
        text = batch.summarize(rep)
        if rep.ok:
            messagebox.showinfo("批量改名完成", text)
        else:
            messagebox.showwarning("批量改名有情况", text)

    def _finish(self, ok: bool, fatal: str, res) -> None:
        self._set_busy(False)
        if fatal:
            self._append_log(f"失败：{fatal}")
            self._set_status("失败", uw.RED)
            messagebox.showerror("没成功", fatal)
            return

        if not ok:
            lines = ["有地方没弄好，看下面的记录："]
            for v in getattr(res, "venvs", []):
                for p in v.problems:
                    lines.append(f"· {p}")
            self._append_log("— 未完全成功 —")
            self._set_status("需注意", uw.AMBER)
            messagebox.showwarning("部分完成", "\n".join(lines[:10]))
            return

        self._append_log("=== 完成 ===")
        self._set_status("完成", uw.GREEN)
        extra = ""
        if getattr(res, "scan_hits", None):
            extra = (f"\n\n另外有 {len(res.scan_hits)} 个文件里还写着旧路径"
                     "（比如自己配置里写死的路径），工具没有擅自改，"
                     "需要的话在记录里看清单。")
        sdk = getattr(res, "ide_sdk", None)
        if sdk is not None:
            if sdk.skipped_running:
                extra += ("\n\nPyCharm 刚才在运行，全局解释器表没有同步；"
                          "关掉 PyCharm 后用「只修虚拟环境」再点一次就能补上。")
            elif sdk.sdk_count:
                extra += (f"\n\nPyCharm 全局解释器表已同步 {sdk.sdk_count} 个条目"
                          "（原配置已备份），重启 PyCharm 后生效。")
        ws = getattr(res, "ide_ws", None)
        if ws is not None:
            if ws.skipped_running:
                extra += ("\n\nPyCharm 刚才在运行，终端记忆目录没有同步；"
                          "关掉 PyCharm 后用「只修虚拟环境」再点一次就能补上。")
            elif ws.tab_count or ws.path_count:
                extra += ("\n\nPyCharm 终端记忆已同步"
                          f"（{ws.tab_count} 个终端标签目录、{ws.path_count} 处旧路径，"
                          "原状态已备份），重启 PyCharm 后终端会回到项目根并自动激活 (.venv)。")

        target = ""
        if res and res.plan:
            target = str(res.plan.new_root)

        if target and messagebox.askyesno(
            "搞定", f"一切正常。\n\n{target}{extra}\n\n要打开这个目录看看吗？"
        ):
            try:
                os.startfile(target)     # noqa: S606
            except Exception:            # noqa: BLE001
                pass


def main() -> None:
    _enable_dpi()
    app = App()

    # 支持命令行带一个目录直接打开；带多个就自动进批量页
    dirs = [p for p in sys.argv[1:] if Path(p).is_dir()]
    if dirs:
        first = os.path.normpath(dirs[0])
        app.var_path.set(first)
        app.var_path2.set(first)
        app.var_name.set(Path(first).name)
        app.after(300, app._detect)
        if len(dirs) > 1:
            app._batch_add_paths([Path(d) for d in dirs])
            app.nb.select(1)

    app.mainloop()


if __name__ == "__main__":
    main()