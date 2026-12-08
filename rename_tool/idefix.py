"""修复 .idea 里跟项目名、绝对路径相关的配置。

改完目录名后如果不管 .idea，PyCharm 打开会当成一个新项目：
模块文件丢了、运行配置全红、版本控制标记错乱。它并不会帮你自动修。
"""

from __future__ import annotations

import os
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from . import paths


@dataclass
class IdeaReport:
    applied: bool = False
    renamed_files: list[str] = field(default_factory=list)
    touched_files: list[str] = field(default_factory=list)
    module_renamed: str = ""
    notes: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)


def find_idea(root: str | os.PathLike) -> Path | None:
    d = Path(root) / ".idea"
    return d if d.is_dir() else None


def _rewrite_text(path: Path, pairs, report: IdeaReport) -> bool:
    try:
        raw = path.read_bytes()
    except OSError:
        return False
    if not raw:
        return False
    new_raw, n = paths.replace_bytes(raw, pairs)
    if n == 0:
        return False
    try:
        path.write_bytes(new_raw)
        report.touched_files.append(str(path))
        return True
    except OSError as exc:
        report.problems.append(f"{path.name} 写入失败：{exc}")
        return False


def _rename_module_files(idea: Path, root: Path, old_name: str, new_name: str,
                         report: IdeaReport) -> None:
    """把 {旧项目名}.iml 改成 {新项目名}.iml，并同步 modules.xml。"""
    if old_name == new_name:
        return

    targets = [idea / f"{old_name}.iml", root / f"{old_name}.iml"]
    moved = False
    for src in targets:
        if not src.is_file():
            continue
        dst = src.with_name(f"{new_name}.iml")
        if dst.exists():
            report.notes.append(f"{dst.name} 已存在，跳过重命名")
            continue
        try:
            src.rename(dst)
            report.renamed_files.append(f"{src.name} → {dst.name}")
            moved = True
        except OSError as exc:
            report.problems.append(f"重命名 {src.name} 失败：{exc}")

    if not moved:
        return

    # modules.xml 里写的是 $PROJECT_DIR$/xxx.iml，不带盘符，路径替换抓不到
    modules = idea / "modules.xml"
    if modules.is_file():
        try:
            text = modules.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return
        new_text = re.sub(
            re.escape(old_name + ".iml"),
            lambda _m: new_name + ".iml",
            text,
            flags=re.IGNORECASE,
        )
        if new_text != text:
            modules.write_text(new_text, encoding="utf-8")
            report.touched_files.append(str(modules))
    report.module_renamed = f"{old_name}.iml → {new_name}.iml"


def _write_dot_name(idea: Path, new_name: str, report: IdeaReport) -> None:
    dot_name = idea / ".name"
    try:
        current = dot_name.read_text(encoding="utf-8", errors="replace").strip() if dot_name.is_file() else None
        if current == new_name:
            return
        dot_name.write_text(new_name, encoding="utf-8")
        report.touched_files.append(str(dot_name))
    except OSError as exc:
        report.problems.append(f".name 写入失败：{exc}")


def fix_idea(root: str | os.PathLike, old_name: str, new_name: str,
             old_root: str | os.PathLike | None = None) -> IdeaReport:
    """root 应当是**改名之后**的新项目根目录。"""
    root = Path(root)
    report = IdeaReport()

    idea = find_idea(root)
    if not idea:
        report.notes.append("没有 .idea 目录（可能是还没用 PyCharm 打开过）")
        return report

    report.applied = True
    pairs = paths.build_pairs(old_root, root) if old_root else []

    if pairs:
        for item in sorted(idea.rglob("*")):
            if item.is_file() and item.suffix.lower() not in (".exe", ".dll", ".pyd"):
                _rewrite_text(item, pairs, report)

    _write_dot_name(idea, new_name, report)
    _rename_module_files(idea, root, old_name, new_name, report)

    # SDK 名字里通常带项目名，但它在 PyCharm 全局配置（jdk.table.xml）里注册过，
    # 单方面改名会让解释器变成"无效"。所以这里只提示，不动手。
    sdk_names: set[str] = set()
    for f in list(idea.rglob("*.xml")) + list(idea.rglob("*.iml")):
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for m in re.finditer(r'(?:jdkName|project-jdk-name)="([^"]+)"', text):
            sdk_names.add(m.group(1))
    stale = sorted(n for n in sdk_names if old_name and old_name in n)
    if stale:
        report.notes.append(
            f"解释器显示名还是「{stale[0]}」。它在 PyCharm 全局设置里注册过，"
            "工具不去动它；需要的话在 PyCharm 里打开 Settings → Python Interpreter 改个名即可。"
        )

    return report
