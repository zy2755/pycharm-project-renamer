"""同步 PyCharm 留给每个项目的「工作区记忆」（workspace/<ProjectId>.xml）。

为什么需要：目录和 `.venv` 都修好之后，PyCharm 的终端仍可能不听话 ——

    PS D:\\Projects>          ← 开在了旧项目的父目录，而不是项目根

也没有 `(.venv)` 提示符。原因是 PyCharm 把每个终端标签上次停在哪记在了
用户级配置里：

    %APPDATA%\\JetBrains\\PyCharm<版本>\\workspace\\<ProjectId>.xml
        <TerminalSessionPersistedTab name="本地" workingDirectory="D:\\Projects" ...>

项目改名后旧目录没了，终端还原到旧目录时会被 Windows 退回到还能用的父目录；
而 PyCharm 给终端激活 venv 时是按「终端启动目录」找解释器的，父目录下没有
注册过 SDK（日志里那句 `Cannot find Python SDK for directory file://...`），
于是干脆不激活，提示符里也就没有 `(.venv)`。

这里做两件事：
* 把工作区记忆里指向旧项目根的路径（含正/反斜杠、转义写法）换成新路径；
* 终端标签的 `workingDirectory` 如果落在旧根之外、又是旧根的上级目录或者
  已经不存在，就归位到新项目根；用户自己 cd 到别的现存目录的不动。

安全约束（和 ideglobal 一致）：
* PyCharm 正在运行时不动手 —— 它退出时会把内存里的状态写回；
* 只改和该项目 ProjectId 对得上的工作区文件，别的项目不碰；
* 写之前先备份，备份失败就不写；
* 文本级精准替换，不重新序列化 XML。
"""

from __future__ import annotations

import os
import re
import shutil
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable
from xml.sax.saxutils import escape as _xml_escape
from xml.sax.saxutils import unescape as _xml_unescape

from . import paths
from .ideglobal import pycharm_running

_PROJECT_ID_RE = re.compile(r'<component\s+name="ProjectId"\s+id="([^"]+)"')
_TAB_TAG_RE = re.compile(r"<TerminalSessionPersistedTab\b[^>]*>")
_CWD_ATTR_RE = re.compile(r'(workingDirectory=")([^"]*)(")')
_DRIVE_RE = re.compile(r"^[A-Za-z]:[\\/]")
# 路径后面必须是这些字符之一（或结尾）才算一次完整命中，避免误伤 oldproj2 这类前缀相同的目录
_BOUNDARY = r"(?=[\\/\"'<\s]|$)"


@dataclass
class SyncReport:
    applied: bool = False
    skipped_running: bool = False
    tab_count: int = 0
    path_count: int = 0
    changed_tabs: list[str] = field(default_factory=list)
    files: list[str] = field(default_factory=list)
    backups: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)

    def merge(self, other: "SyncReport") -> None:
        self.applied = self.applied or other.applied
        self.skipped_running = self.skipped_running or other.skipped_running
        self.tab_count += other.tab_count
        self.path_count += other.path_count
        for attr in ("changed_tabs", "files", "backups", "notes", "problems"):
            getattr(self, attr).extend(getattr(other, attr))


# --------------------------------------------------------------------------- #
# 找工作区状态文件 / 项目的 ProjectId
# --------------------------------------------------------------------------- #

def find_workspaces(appdata: str | os.PathLike | None = None) -> list[Path]:
    """列出所有 PyCharm 的 workspace/*.xml（多个版本目录都会有）。"""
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
        ws_dir = d / "workspace"
        if not ws_dir.is_dir():
            continue
        try:
            files = sorted(ws_dir.glob("*.xml"))
        except OSError:
            continue
        out.extend(f for f in files if f.is_file())
    return out


def project_id(root: str | os.PathLike) -> str | None:
    """从项目的 .idea/workspace.xml 里取 ProjectId。"""
    ws = Path(root) / ".idea" / "workspace.xml"
    try:
        text = ws.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    m = _PROJECT_ID_RE.search(text)
    return m.group(1).strip() or None if m else None


def _mentions_root(raw: bytes, old_root: Path) -> bool:
    low = raw.lower()
    for form in (paths.normalize(old_root), old_root.as_posix()):
        b = form.encode("utf-8", "ignore").lower()
        if b and b in low:
            return True
    return False


def _discover(old_root: Path, new_root: Path, appdata: str | os.PathLike | None) -> list[Path]:
    files = find_workspaces(appdata)
    if not files:
        return []
    pid = project_id(new_root) or project_id(old_root)
    if pid:
        hits = [f for f in files if f.stem.lower() == pid.lower()]
        if hits:
            return hits
    # 没有 ProjectId（或对不上）时退一步：按内容找写着项目根的工作区文件
    out: list[Path] = []
    for f in files:
        try:
            raw = f.read_bytes()
        except OSError:
            continue
        if _mentions_root(raw, old_root):
            out.append(f)
    return out


def _backup_file(path: Path) -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    cand = path.with_name(f"{path.name}.bak-{stamp}")
    i = 2
    while cand.exists():
        cand = path.with_name(f"{path.name}.bak-{stamp}-{i}")
        i += 1
    shutil.copy2(path, cand)
    return cand


# --------------------------------------------------------------------------- #
# 文本替换
# --------------------------------------------------------------------------- #

def _root_pairs(old_root: Path, new_root: Path) -> list[tuple[str, str]]:
    """旧根 → 新根的各种写法（原生、正斜杠、转义双反斜杠……），长的在前。"""
    if paths.same_path(old_root, new_root) and old_root.name == new_root.name:
        return []
    om = paths.form_map(old_root)
    nm = paths.form_map(new_root)
    pairs: list[tuple[str, str]] = []
    seen: set[str] = set()
    for key, old_text in om.items():
        new_text = nm.get(key)
        if not new_text or old_text == new_text or old_text in seen:
            continue
        seen.add(old_text)
        pairs.append((old_text, new_text))
    pairs.sort(key=lambda x: len(x[0]), reverse=True)
    return pairs


def _replace_root(text: str, pairs: list[tuple[str, str]]) -> tuple[str, int]:
    total = 0
    for old_text, new_text in pairs:
        pat = re.compile(re.escape(old_text) + _BOUNDARY, re.IGNORECASE)
        text, n = pat.subn(lambda _m, nt=new_text: nt, text)
        total += n
    return text, total


def _new_cwd(cwd: str, old_root: Path, new_root: Path) -> str | None:
    """算一个终端标签应该归位到哪；不用改就返回 None。"""
    raw = _xml_unescape(cwd).strip()
    if not raw or raw.startswith(("$", "%", "~")) or not _DRIVE_RE.match(raw):
        return None
    try:
        p = Path(os.path.normpath(raw))
    except (OSError, ValueError):
        return None
    if paths.is_within(p, new_root):
        return None                                  # 已经在项目里（或被上面的替换修好了）
    if paths.is_within(old_root, p) and not paths.same_path(old_root, p):
        # p 是旧根的上级目录（例如旧项目在 D:\Projects\旧名，终端回退停在 D:\Projects）
        return str(new_root)
    if not p.exists():
        return str(new_root)
    return None                                      # 用户自己 cd 去的别的现成目录，不动


def _fix_tabs(text: str, old_root: Path, new_root: Path,
              changed: list[str]) -> tuple[str, int]:
    count = 0

    def repl(m: re.Match[str]) -> str:
        nonlocal count
        tag = m.group(0)
        cm = _CWD_ATTR_RE.search(tag)
        if not cm:
            return tag
        old_cwd = cm.group(2)
        new_cwd = _new_cwd(old_cwd, old_root, new_root)
        if new_cwd is None:
            return tag
        new_attr = _xml_escape(new_cwd, {'"': "&quot;"})
        changed.append(f"{_xml_unescape(old_cwd)}  →  {new_cwd}")
        count += 1
        return tag[:cm.start(2)] + new_attr + tag[cm.end(2):]

    return _TAB_TAG_RE.sub(repl, text), count


# --------------------------------------------------------------------------- #
# 核心同步
# --------------------------------------------------------------------------- #

def _sync_file(ws: Path, old_root: Path, new_root: Path,
               pairs: list[tuple[str, str]], rep: SyncReport) -> None:
    try:
        raw = ws.read_bytes()
    except OSError as exc:
        rep.problems.append(f"读取 {ws} 失败：{exc}")
        return
    if not raw:
        return
    text = raw.decode("utf-8", errors="surrogateescape")

    changed_tabs: list[str] = []
    text2, path_hits = (_replace_root(text, pairs) if pairs else (text, 0))
    text2, tab_count = _fix_tabs(text2, old_root, new_root, changed_tabs)
    if text2 == text:
        return

    new_raw = text2.encode("utf-8", errors="surrogateescape")
    try:
        backup = _backup_file(ws)
    except OSError as exc:
        rep.problems.append(f"备份 {ws.name} 失败，未修改：{exc}")
        return
    try:
        ws.write_bytes(new_raw)
    except OSError as exc:
        rep.problems.append(f"写入 {ws.name} 失败：{exc}")
        return

    rep.applied = True
    rep.files.append(str(ws))
    rep.backups.append(str(backup))
    rep.path_count += path_hits
    rep.tab_count += tab_count
    rep.changed_tabs.extend(changed_tabs)


def sync_workspace(old_root: str | os.PathLike, new_root: str | os.PathLike, *,
                   workspaces: Iterable[str | os.PathLike] | None = None,
                   appdata: str | os.PathLike | None = None,
                   running_check: Callable[[], bool] | None = None) -> SyncReport:
    """把 PyCharm 工作区记忆里指向 old_root 的路径和跑偏的终端目录改到 new_root。

    * ``workspaces`` / ``appdata`` / ``running_check`` 主要给测试注入用。
    """
    old_root = Path(os.path.abspath(str(old_root)))
    new_root = Path(os.path.abspath(str(new_root)))
    rep = SyncReport()

    check = running_check if running_check is not None else pycharm_running
    if check():
        rep.skipped_running = True
        rep.notes.append(
            "PyCharm 正在运行，先跳过同步终端记忆目录；关掉 PyCharm 后再运行一次工具即可。")
        return rep

    targets = ([Path(w) for w in workspaces] if workspaces is not None
               else _discover(old_root, new_root, appdata))
    if not targets:
        return rep

    pairs = _root_pairs(old_root, new_root)
    for ws in targets:
        _sync_file(ws, old_root, new_root, pairs, rep)
    return rep
