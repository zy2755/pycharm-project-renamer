"""批量改名：一次处理一堆项目。

设计上刻意走「轻预检 + 逐项执行」两条路：

* 预检只做便宜的事（名字合不合法、目标撞不撞、目录有没有嵌套），
  这样才能在用户点确认之前就把「有几个能改、几个要跳过」说清楚。
* 真正的 build_plan / execute 放在执行线程里，一项一项来 ——
  这样某个项目慢或者失败，都不会拖住/毁掉整批。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

from . import paths, project

Log = Callable[[str], None]

# 一个目录里有这些东西，基本就是"一个项目"而不是随手建的杂项目录
PROJECT_MARKERS = (
    ".idea", ".vscode", ".venv", "venv", ".git",
    "pyproject.toml", "requirements.txt", "setup.py", "setup.cfg",
    "manage.py", "Pipfile", "environment.yml",
)

# 找子项目时直接跳过的目录
SKIP_CHILDREN = {"node_modules", "__pycache__", ".git", "site-packages",
                 "dist", "build", ".venv", "venv"}


@dataclass
class Item:
    """一个待改名的项目。"""

    path: Path
    new_name: str = ""

    @property
    def current_name(self) -> str:
        return self.path.name


@dataclass
class Outcome:
    item: Item
    status: str = "pending"          # ok / partial / skipped / failed
    message: str = ""
    result: project.Result | None = None


@dataclass
class BatchReport:
    outcomes: list[Outcome] = field(default_factory=list)

    def count(self, *statuses: str) -> int:
        return sum(1 for o in self.outcomes if o.status in statuses)

    @property
    def ok(self) -> bool:
        return not self.count("failed", "partial")


# --------------------------------------------------------------------------- #
# 发现项目
# --------------------------------------------------------------------------- #

def looks_like_project(p: Path) -> bool:
    """粗判一个目录像不像 Python 项目 —— 只为了"帮我扫出来"，不要求精准。"""
    p = Path(p)
    if not p.is_dir():
        return False
    for marker in PROJECT_MARKERS:
        if (p / marker).exists():
            return True
    try:
        for child in p.iterdir():
            if child.is_file() and child.suffix.lower() in (".py", ".pyw"):
                return True
    except OSError:
        return False
    return False


def find_children(parent: str | os.PathLike) -> list[Path]:
    """列出 parent 下面看起来像项目的子目录（只看一层）。"""
    parent = Path(os.path.abspath(str(parent)))
    if not parent.is_dir():
        return []
    out: list[Path] = []
    try:
        children = sorted(parent.iterdir(), key=lambda x: x.name.lower())
    except OSError:
        return []
    for child in children:
        if not child.is_dir():
            continue
        if child.name.startswith(".") and child.name != ".venv":
            continue
        if child.name.lower() in SKIP_CHILDREN:
            continue
        if looks_like_project(child):
            out.append(child)
    return out


# --------------------------------------------------------------------------- #
# 命名规则
# --------------------------------------------------------------------------- #

def apply_rule(name: str, prefix: str = "", suffix: str = "",
               find: str = "", replace: str = "") -> str:
    """对原目录名做「替换 → 加前缀 → 加后缀」。

    故意基于 **原目录名** 而不是上一次的结果：这样连点两次「应用」不会变成
    A_A_项目，规则是幂等的。
    """
    out = name
    if find:
        out = out.replace(find, replace)
    if prefix:
        out = prefix + out
    if suffix:
        out = out + suffix
    return out.strip()


# --------------------------------------------------------------------------- #
# 预检（便宜、纯计算，不读文件内容）
# --------------------------------------------------------------------------- #

def check_items(items: Iterable[Item], require_name: bool = True) -> dict[int, str]:
    """返回 {下标: 问题描述}。空 dict 表示全都可改。

    require_name=False 时，"还没填新名称"不算问题（界面上边填边校验用）。
    """
    items = list(items)
    problems: dict[int, str] = {}
    valid: dict[int, Path] = {}

    tool_dir = Path(__file__).resolve().parent.parent
    take_name = {os.path.normcase(str(Path(os.path.abspath(str(it.path))))) for it in items}

    for i, it in enumerate(items):
        root = Path(os.path.abspath(str(it.path)))
        name = (it.new_name or "").strip()

        if not root.is_dir():
            problems[i] = f"目录不存在：{root}"
            continue
        if not name:
            if require_name:
                problems[i] = "还没填新名称"
            continue

        err = project.validate_name(name)
        if err:
            problems[i] = err
            continue
        if root.parent == root:
            problems[i] = "不能给盘符根目录改名"
            continue
        if name == root.name:
            problems[i] = "新名称和现在一样"
            continue

        new_root = root.with_name(name)
        case_only = paths.same_path(new_root, root) and new_root.name != root.name
        if new_root.exists() and not case_only:
            # 撞的是同批里另一个"待改名"的项目？那提示要更有用一点
            if os.path.normcase(str(new_root)) in take_name:
                problems[i] = f"目标名「{name}」正好是另一个待改名项目的现有名字"
            else:
                problems[i] = f"目标已存在：{name}"
            continue

        if paths.is_within(tool_dir, root):
            problems[i] = "工具本身放在这个目录里，改不了"
            continue

        valid[i] = new_root

    # 同一批里两个项目改成同一个名字（同一个父目录下才会撞）
    by_target: dict[str, list[int]] = {}
    for i, nr in valid.items():
        by_target.setdefault(os.path.normcase(str(nr)), []).append(i)
    for nr, idxs in by_target.items():
        if len(idxs) > 1:
            for i in idxs:
                problems.setdefault(i, "和同批里另一个项目改成了同一个名字")

    # 嵌套：里层会被外层的改名弄失效
    for i, it in enumerate(items):
        if i in problems:
            continue
        for j, other in enumerate(items):
            if i == j or j in problems:
                continue
            if paths.is_within(it.path, other.path) and not paths.same_path(it.path, other.path):
                problems[i] = (f"它在外层项目「{other.current_name}」里面，"
                               f"外层改名后它的路径就失效了，请分开处理")
                break

    return problems


# --------------------------------------------------------------------------- #
# 执行
# --------------------------------------------------------------------------- #

def run_batch(items: list[Item],
              make_opts: Callable[[str], project.Options],
              log: Log = lambda _m: None,
              on_row: Callable[[int, Outcome], None] | None = None,
              stop_on_error: bool = False) -> BatchReport:
    """一项一项地改。单项失败不会中断整批（除非 stop_on_error）。"""
    report = BatchReport()
    total = len(items)

    try:
        import tempfile
        os.chdir(tempfile.gettempdir())
    except OSError:
        pass

    for i, it in enumerate(items):
        out = Outcome(item=it)
        report.outcomes.append(out)
        log(f"== [{i + 1}/{total}] {it.current_name}  →  {it.new_name or '（空）'}")

        try:
            if not it.new_name.strip():
                out.status, out.message = "skipped", "没填新名称"
                log("  跳过：没填新名称")
            else:
                opts = make_opts(it.new_name)
                plan = project.build_plan(it.path, it.new_name, opts)
                if not plan.ok:
                    out.status = "skipped"
                    out.message = "；".join(plan.blockers)
                    log(f"  跳过：{out.message}")
                else:
                    res = project.execute(plan, opts, lambda m: log("  " + str(m)))
                    out.result = res
                    if res.fatal:
                        out.status, out.message = "failed", res.fatal
                    elif res.ok:
                        out.status, out.message = "ok", f"已改成 {plan.new_name}"
                    else:
                        bad = []
                        for v in res.venvs:
                            bad.extend(v.problems)
                        out.status = "partial"
                        out.message = "目录改了，但虚拟环境还有问题" + (
                            "：" + "；".join(bad[:3]) if bad else "")
        except Exception as exc:                       # noqa: BLE001
            out.status, out.message = "failed", f"出错了：{exc}"
            log(f"  出错：{exc}")

        if on_row:
            on_row(i, out)
        if out.status in ("failed", "partial") and stop_on_error:
            log("遇到失败，按设置停了下来。剩下的没有处理。")
            for rest in items[i + 1:]:
                skip = Outcome(item=rest, status="skipped", message="上一项失败，已停止")
                report.outcomes.append(skip)
                if on_row:
                    on_row(len(report.outcomes) - 1, skip)
            break

    ok, partial = report.count("ok"), report.count("partial")
    failed, skipped = report.count("failed"), report.count("skipped")
    log(f"== 批量结束：成功 {ok}，部分完成 {partial}，失败 {failed}，跳过 {skipped}")
    return report


def summarize(report: BatchReport, limit: int = 12) -> str:
    """给弹窗用的一句话总结。"""
    lines = [
        f"成功 {report.count('ok')} 个"
        f"，部分完成 {report.count('partial')} 个"
        f"，失败 {report.count('failed')} 个"
        f"，跳过 {report.count('skipped')} 个"
    ]
    bad = [o for o in report.outcomes if o.status in ("failed", "partial", "skipped")]
    if bad:
        lines.append("")
        for o in bad[:limit]:
            tag = {"failed": "失败", "partial": "部分", "skipped": "跳过"}[o.status]
            lines.append(f"· [{tag}] {o.item.current_name} — {o.message}")
        if len(bad) > limit:
            lines.append(f"…还有 {len(bad) - limit} 个，看下面的记录")
    return "\n".join(lines)
