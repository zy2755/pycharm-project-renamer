"""图形界面：一个窗口，两步操作。"""

from __future__ import annotations

import os
import queue
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from . import batch, project, venvfix

FONT = "Microsoft YaHei UI"
BG = "#f5f7fa"
CARD = "#ffffff"
ACCENT = "#2563eb"
ACCENT_DARK = "#1d4ed8"
TEXT = "#1f2937"
MUTED = "#6b7280"
OK_COLOR = "#15803d"
WARN_COLOR = "#b45309"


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

        self.title("PyCharm 项目改名小助手")

        # 屏幕可能又小又高缩放（比如 1280x800 + 150%），
        # 所以尺寸取"设计值"和"屏幕可用空间"的较小者，别让窗口跑到屏幕外。
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        w = min(self.s(960), int(sw * 0.96))
        h = min(self.s(780), int(sh * 0.92))
        self.geometry(f"{w}x{h}+{max(0, (sw - w) // 2)}+{max(0, (sh - h) // 3)}")
        self.minsize(min(self.s(760), int(sw * 0.7)), min(self.s(560), int(sh * 0.7)))

        self.configure(bg=BG)

        self._queue: queue.Queue = queue.Queue()
        self._busy = False
        self._plan: project.Plan | None = None
        self._detected: list[venvfix.VenvInfo] = []
        self.batch_items: list[batch.Item] = []

        self._init_style()
        self._build()
        self.after(80, self._poll)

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

        style.configure(".", font=(FONT, 10), background=BG, foreground=TEXT)
        style.configure("TFrame", background=BG)
        style.configure("Card.TFrame", background=CARD, relief="flat")
        style.configure("TLabel", background=BG, foreground=TEXT)
        style.configure("Card.TLabel", background=CARD, foreground=TEXT)
        style.configure("Muted.TLabel", background=BG, foreground=MUTED, font=(FONT, 9))
        style.configure("CardMuted.TLabel", background=CARD, foreground=MUTED, font=(FONT, 9))
        style.configure("Title.TLabel", background=CARD, foreground=TEXT, font=(FONT, 15, "bold"))
        style.configure("Sub.TLabel", background=CARD, foreground=MUTED, font=(FONT, 9))
        style.configure("Field.TLabel", background=BG, foreground=TEXT, font=(FONT, 10, "bold"))

        style.configure("TEntry", fieldbackground="white", bordercolor="#d1d5db",
                        lightcolor="#d1d5db", darkcolor="#d1d5db", padding=self.s(6))
        style.configure("TNotebook", background=BG, borderwidth=0)
        style.configure("TNotebook.Tab", padding=(self.s(18), self.s(8)),
                        font=(FONT, 10), background="#e7ebf2", foreground=MUTED,
                        borderwidth=0)
        style.map("TNotebook.Tab",
                  background=[("selected", CARD)],
                  foreground=[("selected", ACCENT)],
                  expand=[("selected", (0, 0, 0, self.s(2)))])

        style.configure("Primary.TButton", font=(FONT, 10, "bold"),
                        background=ACCENT, foreground="white", borderwidth=0,
                        focusthickness=0, padding=(self.s(20), self.s(10)))
        style.map("Primary.TButton",
                  background=[("active", ACCENT_DARK), ("disabled", "#9ca3af")],
                  foreground=[("disabled", "#f3f4f6")])

        style.configure("Ghost.TButton", font=(FONT, 10), background=CARD,
                        foreground=TEXT, borderwidth=1, padding=(self.s(14), self.s(8)))
        style.map("Ghost.TButton", background=[("active", "#eef2ff")])

        style.configure("TCheckbutton", background=BG, font=(FONT, 9))
        style.configure("TRadiobutton", background=BG, font=(FONT, 9))
        style.configure("TCombobox", padding=4)

    # ------------------------------------------------------------------ 布局

    def _build(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=4)      # 内容区
        self.grid_rowconfigure(2, weight=1)      # 日志区

        header = tk.Frame(self, bg=CARD, height=self.s(70))
        header.grid(row=0, column=0, sticky="ew")
        header.grid_propagate(False)
        tk.Label(header, text="PyCharm 项目改名小助手", bg=CARD, fg=TEXT,
                 font=(FONT, 15, "bold")).place(x=self.s(22), y=self.s(12))
        tk.Label(header, text="改目录名 · 修 .idea · 顺手把虚拟环境救活（不用重装依赖）",
                 bg=CARD, fg=MUTED, font=(FONT, 9)).place(x=self.s(22), y=self.s(43))

        self.nb = ttk.Notebook(self)
        self.nb.grid(row=1, column=0, sticky="nsew",
                     padx=self.s(18), pady=(self.s(12), 0))

        self._build_rename_tab()
        self._build_batch_tab()
        self._build_repair_tab()

        logwrap = self._build_log()
        logwrap.grid(row=2, column=0, sticky="nsew",
                     padx=self.s(18), pady=(self.s(10), self.s(12)))

    def _build_rename_tab(self) -> None:
        tab = ttk.Frame(self.nb, padding=self.s(16))
        self.nb.add(tab, text="  项目改名  ")
        tab.columnconfigure(0, weight=1)

        ttk.Label(tab, text="项目目录", style="Field.TLabel").grid(
            row=0, column=0, columnspan=2, sticky="w")
        self.var_path = tk.StringVar()
        e1 = ttk.Entry(tab, textvariable=self.var_path, font=(FONT, 10))
        e1.grid(row=1, column=0, sticky="ew", pady=(self.s(4), self.s(12)),
                padx=(0, self.s(8)))
        e1.bind("<Return>", lambda _e: self._detect())
        e1.bind("<FocusOut>", lambda _e: self._detect())
        ttk.Button(tab, text="浏览…", style="Ghost.TButton",
                   command=self._browse).grid(row=1, column=1, sticky="ew",
                                              pady=(self.s(4), self.s(12)))

        ttk.Label(tab, text="新名称", style="Field.TLabel").grid(row=2, column=0, sticky="w")
        self.var_name = tk.StringVar()
        e2 = ttk.Entry(tab, textvariable=self.var_name, font=(FONT, 10))
        e2.grid(row=3, column=0, sticky="ew", pady=(self.s(4), self.s(4)),
                padx=(0, self.s(8)))
        e2.bind("<Return>", lambda _e: self._preview())
        ttk.Button(tab, text="看看效果", style="Ghost.TButton",
                   command=self._preview).grid(row=3, column=1, sticky="ew",
                                               pady=(self.s(4), self.s(4)))

        self.lbl_target = ttk.Label(
            tab, style="Muted.TLabel",
            text="填好新名称后点「看看效果」，会先告诉你它打算做什么。")
        self.lbl_target.grid(row=4, column=0, columnspan=2, sticky="w",
                             pady=(0, self.s(10)))

        self.txt_detect = tk.Text(tab, height=3, bg=CARD, fg=TEXT, relief="flat",
                                  font=(FONT, 9), wrap="word",
                                  padx=self.s(14), pady=self.s(10),
                                  highlightthickness=1, highlightbackground="#e5e7eb")
        self.txt_detect.grid(row=5, column=0, columnspan=2, sticky="nsew")
        self.txt_detect.insert("1.0", "选一个项目目录，这里会显示检测结果。")
        self.txt_detect.configure(state="disabled")
        tab.rowconfigure(5, weight=1)

        opts = ttk.Frame(tab)
        opts.grid(row=6, column=0, columnspan=2, sticky="w",
                  pady=(self.s(12), self.s(8)))
        self.var_idea = tk.BooleanVar(value=True)
        self.var_venv = tk.BooleanVar(value=True)
        self.var_scan = tk.BooleanVar(value=True)
        for text, var, pad in (
            ("修复 .idea 配置", self.var_idea, 0),
            ("修复虚拟环境", self.var_venv, 18),
            ("扫描其它文件里的旧路径（只报告）", self.var_scan, 18),
        ):
            tk.Checkbutton(
                opts, text=text, variable=var, bg=BG, fg=TEXT, font=(FONT, 9),
                activebackground=BG, activeforeground=TEXT, bd=0,
                highlightthickness=0, anchor="w", cursor="hand2",
            ).pack(side="left", padx=(self.s(pad), 0))

        mode_row = ttk.Frame(tab)
        mode_row.grid(row=7, column=0, columnspan=2, sticky="w", pady=(0, self.s(10)))
        ttk.Label(mode_row, text="修复方式", style="Field.TLabel").pack(side="left")
        self.var_mode = tk.StringVar(value=project.MODE_AUTO)
        for text, val in (("能修就修，修不好再重建", project.MODE_AUTO),
                          ("只原位修补", project.MODE_REPAIR),
                          ("直接重建（要联网）", project.MODE_REBUILD)):
            tk.Radiobutton(
                mode_row, text=text, value=val, variable=self.var_mode,
                bg=BG, fg=TEXT, font=(FONT, 9), activebackground=BG,
                activeforeground=TEXT, bd=0, highlightthickness=0, cursor="hand2",
            ).pack(side="left", padx=(self.s(14), 0))

        self.btn_start = ttk.Button(tab, text="开始改名", style="Primary.TButton",
                                    command=self._start_rename)
        self.btn_start.grid(row=8, column=1, sticky="e")

        ttk.Label(tab, text="改名前建议先关掉 PyCharm，否则目录被占用会改不动。",
                  style="Muted.TLabel").grid(row=8, column=0, sticky="w")

    def _build_batch_tab(self) -> None:
        tab = ttk.Frame(self.nb, padding=self.s(14))
        self.nb.add(tab, text="  批量改名  ")
        tab.columnconfigure(0, weight=1)
        tab.rowconfigure(1, weight=1)

        bar = ttk.Frame(tab)
        bar.grid(row=0, column=0, sticky="ew", pady=(0, self.s(8)))
        ttk.Button(bar, text="添加项目…", style="Ghost.TButton",
                   command=self._batch_add_dir).pack(side="left")
        ttk.Button(bar, text="加整个文件夹…", style="Ghost.TButton",
                   command=self._batch_add_folder).pack(side="left", padx=(self.s(8), 0))
        ttk.Button(bar, text="移除选中", style="Ghost.TButton",
                   command=self._batch_remove).pack(side="left", padx=(self.s(8), 0))
        ttk.Button(bar, text="清空", style="Ghost.TButton",
                   command=self._batch_clear).pack(side="left", padx=(self.s(8), 0))
        self.lbl_bcount = ttk.Label(bar, text="还没有项目", style="Muted.TLabel")
        self.lbl_bcount.pack(side="right")

        wrap = ttk.Frame(tab)
        wrap.grid(row=1, column=0, sticky="nsew")
        wrap.columnconfigure(0, weight=1)
        wrap.rowconfigure(0, weight=1)

        style = ttk.Style(self)
        style.configure("Batch.Treeview", font=(FONT, 9), rowheight=self.s(24),
                        background=CARD, fieldbackground=CARD, borderwidth=0)
        style.configure("Batch.Treeview.Heading", font=(FONT, 9, "bold"),
                        background="#eef2f7", foreground=TEXT, relief="flat")
        style.map("Batch.Treeview",
                  background=[("selected", "#dbeafe")],
                  foreground=[("selected", TEXT)])

        self.tree = ttk.Treeview(wrap, columns=("dir", "cur", "new", "st"),
                                 show="headings", style="Batch.Treeview",
                                 selectmode="extended", height=6)
        for cid, text, width, anchor, stretch in (
            ("dir", "项目目录", 300, "w", True),
            ("cur", "当前名", 130, "w", False),
            ("new", "新名称（双击这格改）", 180, "w", False),
            ("st", "状态", 230, "w", True),
        ):
            self.tree.heading(cid, text=text, anchor=anchor)
            self.tree.column(cid, width=self.s(width), anchor=anchor, stretch=stretch)
        self.tree.grid(row=0, column=0, sticky="nsew")
        sb = ttk.Scrollbar(wrap, command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        sb.grid(row=0, column=1, sticky="ns")

        self.tree.tag_configure("todo", foreground=MUTED)
        self.tree.tag_configure("bad", foreground="#b91c1c")
        self.tree.tag_configure("ok", foreground=OK_COLOR)
        self.tree.tag_configure("warn", foreground=WARN_COLOR)
        self.tree.bind("<Double-1>", self._batch_edit_cell)
        self.tree.bind("<Delete>", lambda _e: self._batch_remove())

        rules = ttk.Frame(tab)
        rules.grid(row=2, column=0, sticky="ew", pady=(self.s(10), self.s(2)))
        ttk.Label(rules, text="命名规则", style="Field.TLabel").pack(side="left")

        def rule_entry(var: tk.StringVar, label: str, width: int = 6):
            ttk.Label(rules, text=label).pack(side="left", padx=(self.s(10), self.s(3)))
            ttk.Entry(rules, textvariable=var, width=width,
                      font=(FONT, 9)).pack(side="left")

        self.var_b_prefix = tk.StringVar()
        self.var_b_suffix = tk.StringVar()
        self.var_b_find = tk.StringVar()
        self.var_b_replace = tk.StringVar()
        rule_entry(self.var_b_prefix, "前缀")
        rule_entry(self.var_b_suffix, "后缀")
        rule_entry(self.var_b_find, "把")
        rule_entry(self.var_b_replace, "换成")

        ttk.Button(rules, text="应用到全部", style="Ghost.TButton",
                   command=lambda: self._batch_apply_rule(True)).pack(
            side="left", padx=(self.s(12), 0))
        ttk.Button(rules, text="只应用选中", style="Ghost.TButton",
                   command=lambda: self._batch_apply_rule(False)).pack(
            side="left", padx=(self.s(6), 0))

        optrow = ttk.Frame(tab)
        optrow.grid(row=3, column=0, sticky="ew", pady=(self.s(6), 0))
        self.var_b_idea = tk.BooleanVar(value=True)
        self.var_b_venv = tk.BooleanVar(value=True)
        self.var_b_scan = tk.BooleanVar(value=False)
        for text, var, pad in (
            ("修复 .idea 配置", self.var_b_idea, 0),
            ("修复虚拟环境", self.var_b_venv, 18),
            ("顺手扫旧路径（慢，只报告）", self.var_b_scan, 18),
        ):
            tk.Checkbutton(
                optrow, text=text, variable=var, bg=BG, fg=TEXT, font=(FONT, 9),
                activebackground=BG, activeforeground=TEXT, bd=0,
                highlightthickness=0, anchor="w", cursor="hand2",
            ).pack(side="left", padx=(self.s(pad), 0))

        modrow = ttk.Frame(tab)
        modrow.grid(row=4, column=0, sticky="ew", pady=(0, self.s(4)))
        ttk.Label(modrow, text="修复方式", style="Field.TLabel").pack(side="left")
        self.var_b_mode = tk.StringVar(value=project.MODE_AUTO)
        for text, val in (("能修就修，修不好再重建", project.MODE_AUTO),
                          ("只原位修补", project.MODE_REPAIR),
                          ("直接重建（要联网）", project.MODE_REBUILD)):
            tk.Radiobutton(
                modrow, text=text, value=val, variable=self.var_b_mode,
                bg=BG, fg=TEXT, font=(FONT, 9), activebackground=BG,
                activeforeground=TEXT, bd=0, highlightthickness=0, cursor="hand2",
            ).pack(side="left", padx=(self.s(14), 0))

        bot = ttk.Frame(tab)
        bot.grid(row=5, column=0, sticky="ew", pady=(self.s(8), 0))
        self.btn_batch = ttk.Button(bot, text="开始批量改名", style="Primary.TButton",
                                    command=self._start_batch)
        self.btn_batch.pack(side="right")

        self.var_b_stop = tk.BooleanVar(value=False)
        tk.Checkbutton(
            bot, text="某一项失败就停下", variable=self.var_b_stop,
            bg=BG, fg=TEXT, font=(FONT, 9), activebackground=BG,
            activeforeground=TEXT, bd=0, highlightthickness=0, cursor="hand2",
        ).pack(side="left")

        self.lbl_bhint = ttk.Label(
            bot, style="Muted.TLabel",
            text="规则基于原目录名计算，连点两次不会叠加。")
        self.lbl_bhint.pack(side="left", padx=(self.s(14), 0))

    def _build_repair_tab(self) -> None:
        tab = ttk.Frame(self.nb, padding=self.s(16))
        self.nb.add(tab, text="  只修虚拟环境  ")
        tab.columnconfigure(0, weight=1)

        ttk.Label(tab, text="项目目录", style="Field.TLabel").grid(
            row=0, column=0, columnspan=2, sticky="w")
        self.var_path2 = tk.StringVar()
        e = ttk.Entry(tab, textvariable=self.var_path2, font=(FONT, 10))
        e.grid(row=1, column=0, sticky="ew", pady=(self.s(4), self.s(12)),
               padx=(0, self.s(8)))
        e.bind("<Return>", lambda _e: self._detect_repair())
        e.bind("<FocusOut>", lambda _e: self._detect_repair())
        ttk.Button(tab, text="浏览…", style="Ghost.TButton",
                   command=lambda: self._browse(self.var_path2, self._detect_repair)
                   ).grid(row=1, column=1, sticky="ew", pady=(self.s(4), self.s(12)))

        ttk.Label(tab, text="给那些已经改过名、pip 命令报「Fatal error in launcher」的项目用。\n"
                            "工具会从 exe 里反推出它记住的旧路径，改回当前路径，不重装任何包。",
                  style="Muted.TLabel", justify="left").grid(
            row=2, column=0, columnspan=2, sticky="w", pady=(0, self.s(10)))

        self.txt_detect2 = tk.Text(tab, height=6, bg=CARD, fg=TEXT, relief="flat",
                                   font=(FONT, 9), wrap="word",
                                   padx=self.s(14), pady=self.s(10),
                                   highlightthickness=1, highlightbackground="#e5e7eb")
        self.txt_detect2.grid(row=3, column=0, columnspan=2, sticky="nsew")
        self.txt_detect2.configure(state="disabled")
        tab.rowconfigure(3, weight=1)

        self.btn_repair = ttk.Button(tab, text="开始修复", style="Primary.TButton",
                                     command=self._start_repair)
        self.btn_repair.grid(row=4, column=1, sticky="e", pady=(self.s(14), 0))

    def _build_log(self) -> ttk.Frame:
        wrap = ttk.Frame(self)
        wrap.grid_columnconfigure(0, weight=1)
        wrap.grid_rowconfigure(1, weight=1)

        head = ttk.Frame(wrap)
        head.grid(row=0, column=0, columnspan=2, sticky="ew")
        ttk.Label(head, text="执行记录", style="Field.TLabel").pack(side="left")
        ttk.Button(head, text="清空", style="Ghost.TButton",
                   command=self._clear_log).pack(side="right")

        self.log = tk.Text(wrap, height=3, bg="#0f172a", fg="#cbd5e1", relief="flat",
                           font=("Consolas", 9), wrap="word",
                           padx=self.s(12), pady=self.s(8),
                           insertbackground="#cbd5e1")
        self.log.grid(row=1, column=0, sticky="nsew", pady=(self.s(6), 0))
        sb = ttk.Scrollbar(wrap, command=self.log.yview)
        self.log.configure(yscrollcommand=sb.set)
        sb.grid(row=1, column=1, sticky="ns", pady=(self.s(6), 0))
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
                else:
                    self._append_log(item)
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
                        old = venvfix.guess_old_root(v, root)
                        if old:
                            lines.append(f"  ⚠ 它以为项目在：{old}（已经失效，需要修）")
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
                    old = venvfix.guess_old_root(v, root)
                    if old:
                        lines.append(f"  ⚠ 记录的旧路径：{old}")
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
        drop = {int(s.split("_")[1]) for s in sel}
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
            targets = [int(s.split("_")[1]) for s in self.tree.selection()]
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
            return
        filled = [i for i, it in enumerate(self.batch_items) if it.new_name.strip()]
        ready = len([i for i in filled if i not in problems])
        text = f"共 {total} 个 · 已填 {len(filled)} 个 · 可改 {ready} 个"
        if problems:
            text += f" · 有问题 {len(problems)} 个"
        self.lbl_bcount.configure(text=text)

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

        idx = int(iid.split("_")[1])
        entry = tk.Entry(self.tree, font=(FONT, 9), bd=1, relief="solid",
                         highlightthickness=0)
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
        )

    def _make_batch_opts(self, name: str) -> project.Options:
        return project.Options(
            new_name=name,
            fix_idea=self.var_b_idea.get(),
            fix_venv=self.var_b_venv.get(),
            venv_mode=self.var_b_mode.get(),
            scan_others=self.var_b_scan.get(),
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
            self.lbl_target.configure(text="✗ " + "；".join(plan.blockers), foreground=WARN_COLOR)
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

    def _finish_batch(self, rep, err: str = "") -> None:
        self._set_busy(False)
        if rep is None:
            self._append_log(f"失败：{err}")
            messagebox.showerror("没成功", err)
            return
        self._append_log("### 批量改名结束")
        self.lbl_bcount.configure(
            text=f"共 {len(rep.outcomes)} 个 · 成功 {rep.count('ok')}"
                 f" · 部分 {rep.count('partial')} · 失败 {rep.count('failed')}"
                 f" · 跳过 {rep.count('skipped')}")
        text = batch.summarize(rep)
        if rep.ok:
            messagebox.showinfo("批量改名完成", text)
        else:
            messagebox.showwarning("批量改名有情况", text)

    def _finish(self, ok: bool, fatal: str, res) -> None:
        self._set_busy(False)
        if fatal:
            self._append_log(f"失败：{fatal}")
            messagebox.showerror("没成功", fatal)
            return

        if not ok:
            lines = ["有地方没弄好，看下面的记录："]
            for v in getattr(res, "venvs", []):
                for p in v.problems:
                    lines.append(f"· {p}")
            self._append_log("— 未完全成功 —")
            messagebox.showwarning("部分完成", "\n".join(lines[:10]))
            return

        self._append_log("=== 完成 ===")
        extra = ""
        if getattr(res, "scan_hits", None):
            extra = (f"\n\n另外有 {len(res.scan_hits)} 个文件里还写着旧路径"
                     "（比如自己配置里写死的路径），工具没有擅自改，"
                     "需要的话在记录里看清单。")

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
