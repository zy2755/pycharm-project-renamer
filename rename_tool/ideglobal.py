"""同步 PyCharm 全局「解释器表」（jdk.table.xml）里指向旧项目路径的 SDK 条目。

为什么需要：`.venv` 里的路径都修好之后，PyCharm 仍可能报

    Cannot run program "D:\\旧目录\\.venv\\Scripts\\python.exe"

因为它是按「项目 .iml 里的 jdkName」去全局配置 `jdk.table.xml` 里查这个 SDK
的 homePath，而那条记录还写着旧路径。这是用户级配置（%APPDATA%\\JetBrains\\...），
在项目目录之外，改目录名时不会跟着变，PyCharm 也不会自己猜。

安全约束：
* PyCharm 正在运行时不动手 —— 它退出时会把内存里的配置写回，改了也白改；
* 只改 homePath 落在旧项目根目录之下的 SDK 块，别的项目一个字都不碰；
* 写之前先备份，备份失败就不写；
* 文本级精准替换，不重新序列化 XML（保留 PyCharm 的原始格式）。
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable

from . import paths

_JDK_BLOCK_RE = re.compile(rb"<jdk\b[^>]*>.*?</jdk>", re.DOTALL | re.IGNORECASE)
_HOME_RE = re.compile(rb'<homePath\s+value="([^"]*)"')
_NAME_RE = re.compile(rb'<name\s+value="([^"]*)"')
_JDKNAME_RE = re.compile(r'(?:jdkName|project-jdk-name)="([^"]+)"')
_ABS_PATH_RE = re.compile(r"^[A-Za-z]:[\\/]")


@dataclass
class SyncReport:
    applied: bool = False
    skipped_running: bool = False
    sdk_count: int = 0
    sdks: list[str] = field(default_factory=list)
    files: list[str] = field(default_factory=list)
    backups: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)

    def merge(self, other: "SyncReport") -> None:
        self.applied = self.applied or other.applied
        self.skipped_running = self.skipped_running or other.skipped_running
        self.sdk_count += other.sdk_count
        for attr in ("sdks", "files", "backups", "notes", "problems"):
            getattr(self, attr).extend(getattr(other, attr))


# --------------------------------------------------------------------------- #
# 找配置文件 / 判断 PyCharm 是否在运行
# --------------------------------------------------------------------------- #

def find_tables(appdata: str | os.PathLike | None = None) -> list[Path]:
    """列出所有 PyCharm 的 jdk.table.xml（可能有多个版本目录）。"""
    if os.name != "nt":
        return []
    base = Path(appdata) if appdata is not None else Path(os.environ.get("APPDATA", ""))
    jb = base / "JetBrains"
    if not jb.is_dir():
        return []
    out: list[Path] = []
    try:
        dirs = sorted(jb.iterdir(), key=lambda p: p.name.lower())
    except OSError:
        return []
    for d in dirs:
        if not d.is_dir() or not d.name.lower().startswith("pycharm"):
            continue
        table = d / "options" / "jdk.table.xml"
        if table.is_file():
            out.append(table)
    return out


def pycharm_running() -> bool:
    """有没有 PyCharm 进程在跑（开着的时候不能改它的配置）。"""
    if os.name != "nt":
        return False
    try:
        proc = subprocess.run(["tasklist", "/FO", "CSV", "/NH"],
                              capture_output=True, timeout=6)
    except (OSError, subprocess.SubprocessError):
        return False
    return re.search(rb'"pycharm[^"]*\.exe"', proc.stdout, re.IGNORECASE) is not None


# --------------------------------------------------------------------------- #
# 核心同步
# --------------------------------------------------------------------------- #

def _home_in_root(home: str, old_root: Path) -> bool:
    h = home.strip()
    if not h or h.startswith(("$", "~", "%")):
        return False          # 这些是占位符写法，跟绝对路径无关
    try:
        return paths.is_within(h, old_root)
    except (OSError, ValueError):
        return False


def _sdk_name(block: bytes) -> str:
    m = _NAME_RE.search(block)
    return m.group(1).decode("utf-8", "replace") if m else "（未命名）"


def _backup_file(table: Path) -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    cand = table.with_name(f"{table.name}.bak-{stamp}")
    i = 2
    while cand.exists():
        cand = table.with_name(f"{table.name}.bak-{stamp}-{i}")
        i += 1
    shutil.copy2(table, cand)
    return cand


def _sync_table(table: Path, old_root: Path,
                pairs: list[tuple[bytes, bytes]], rep: SyncReport) -> None:
    try:
        raw = table.read_bytes()
    except OSError as exc:
        rep.problems.append(f"读取 {table} 失败：{exc}")
        return
    if not raw:
        return

    chunks: list[bytes] = []
    names: list[str] = []
    cursor = 0
    for m in _JDK_BLOCK_RE.finditer(raw):
        block = m.group(0)
        hm = _HOME_RE.search(block)
        if not hm:
            continue
        home = hm.group(1).decode("utf-8", "replace")
        if not _home_in_root(home, old_root):
            continue          # 别的项目的 SDK，不碰
        new_block, hits = paths.replace_bytes(block, pairs)
        if hits == 0:
            continue
        chunks.append(raw[cursor:m.start()])
        chunks.append(new_block)
        cursor = m.end()
        names.append(_sdk_name(block))

    if not chunks:
        return

    chunks.append(raw[cursor:])
    new_raw = b"".join(chunks)

    try:
        backup = _backup_file(table)
    except OSError as exc:
        rep.problems.append(f"备份 {table.name} 失败，未修改：{exc}")
        return
    try:
        table.write_bytes(new_raw)
    except OSError as exc:
        rep.problems.append(f"写入 {table.name} 失败：{exc}")
        return

    rep.applied = True
    rep.files.append(str(table))
    rep.backups.append(str(backup))
    rep.sdks.extend(names)
    rep.sdk_count += len(names)


def sync_sdks(old_root: str | os.PathLike, new_root: str | os.PathLike, *,
              tables: Iterable[str | os.PathLike] | None = None,
              running_check: Callable[[], bool] | None = None) -> SyncReport:
    """把全局解释器表里 homePath 落在 old_root 下的 SDK 条目改到 new_root。

    * ``tables`` / ``running_check`` 主要给测试注入用，正常调用不用传。
    """
    old_root = Path(os.path.abspath(str(old_root)))
    new_root = Path(os.path.abspath(str(new_root)))
    rep = SyncReport()

    if paths.same_path(old_root, new_root) and old_root.name == new_root.name:
        return rep

    check = running_check if running_check is not None else pycharm_running
    if check():
        rep.skipped_running = True
        rep.notes.append(
            "PyCharm 正在运行，先跳过同步全局解释器表；关掉 PyCharm 后再运行一次工具即可。")
        return rep

    targets = [Path(t) for t in tables] if tables is not None else find_tables()
    if not targets:
        return rep

    pairs = paths.build_pairs(old_root, new_root)
    if not pairs:
        return rep

    for table in targets:
        _sync_table(table, old_root, pairs, rep)
    return rep


# --------------------------------------------------------------------------- #
# 从 .idea 里反推旧项目根（给「只修虚拟环境」用）
# --------------------------------------------------------------------------- #

def _root_from_sdk_name(value: str, rels: list[str]) -> Path | None:
    """jdkName 一般是 ``<旧项目根>\\<venv 相对路径>``，如 D:\\旧项目\\.venv。"""
    v = paths.normalize(value)
    if not _ABS_PATH_RE.match(v):
        return None
    if not rels:
        p = Path(v)
        if p.name.lower() in (".venv", "venv", "env", ".env"):
            return p.parent
        return None
    low = os.path.normcase(v)
    for rel in rels:
        suffix = os.sep + rel
        if low.endswith(suffix):
            base = v[: -len(suffix)]
            if base:
                return Path(base)
    return None


def guess_old_roots(root: str | os.PathLike,
                    venv_roots: Iterable[str | os.PathLike] | None = None) -> list[Path]:
    """从 .idea 里残留的解释器名字反推旧项目根。

    场景：venv 已经修好了（exe 里都是新路径），但项目配置里还写着旧 SDK 名，
    比如 jdkName="D:\\Projects\\旧项目\\.venv"。这时只有 .idea 还记得旧根。
    """
    root = Path(os.path.abspath(str(root)))
    idea = root / ".idea"
    if not idea.is_dir():
        return []

    rels: list[str] = []
    for vr in (venv_roots or []):
        try:
            rel = Path(vr).resolve().relative_to(root.resolve())
            rels.append(os.path.normcase(str(rel)))
        except (ValueError, OSError):
            continue

    found: dict[str, Path] = {}
    for f in sorted(idea.rglob("*")):
        if not f.is_file() or f.suffix.lower() not in (".xml", ".iml"):
            continue
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for m in _JDKNAME_RE.finditer(text):
            val = m.group(1).strip()
            if not _ABS_PATH_RE.match(val):
                continue
            cand = _root_from_sdk_name(val, rels)
            if cand is None or paths.same_path(cand, root):
                continue
            found.setdefault(os.path.normcase(paths.normalize(str(cand))), cand)
    return list(found.values())
