"""路径变体生成 + 字节级替换。

为什么要这么麻烦：同一个目录在 Windows 上会被不同工具写成完全不同的样子 ——

    D:\\Projects\\demo         原生形式（.bat / activate.bat）
    D:/Projects/demo          正斜杠（pyvenv.cfg 的 command 行、.json）
    D:\\\\Projects\\\\demo        转义双反斜杠（JSON 里的字符串）
    /d/Projects/demo          MSYS/Git-Bash 形式（Scripts/activate）
    file:///D:/Projects/demo  URL 形式（.idea 配置）
    file:///D%3A/Projects/demo URL 编码形式

而且文本文件本身可能存成 UTF-8 / GBK / UTF-16 三种编码。
只要漏掉一种，就会留下一个"半新半旧"的环境，比不改还难查。
"""

from __future__ import annotations

import os
import re
import urllib.parse
from pathlib import Path

# 整棵跳过的目录：既不该改，也能省时间
SKIP_DIRS = frozenset({
    ".git", ".hg", ".svn", "node_modules", "__pycache__",
    ".mypy_cache", ".pytest_cache", ".ruff_cache", ".tox",
    ".eggs", ".ipynb_checkpoints", "dist", "build",
})

# 判定"值得读一读"的文本扩展名
TEXT_EXTS = frozenset({
    ".cfg", ".ini", ".txt", ".json", ".pth", ".bat", ".ps1", ".cmd",
    ".py", ".toml", ".yml", ".yaml", ".xml", ".iml", ".env", ".sh",
    ".md", ".rst", ".conf", ".properties", ".spec", ".in", ".cnf",
})

# 路径可能被写进这些编码里
ENCODINGS = ("utf-8", "gbk", "utf-16-le")


def normalize(p: str | os.PathLike) -> str:
    """统一成反斜杠、无尾部斜杠的 Windows 原生写法。"""
    s = os.fspath(p)
    if not isinstance(s, str):
        s = os.fsdecode(s)
    s = s.replace("/", "\\")
    # 保留盘符根的 "D:\" 三个字符
    if len(s) > 3:
        s = s.rstrip("\\")
    return s


def form_map(p: str | os.PathLike) -> dict[str, str]:
    """把一条路径展开成它在各种工具里可能的写法（按 key 一一对应）。"""
    native = normalize(p)
    slash = native.replace("\\", "/")
    forms: dict[str, str] = {
        "native": native,
        "slash": slash,
        "escaped": native.replace("\\", "\\\\"),          # JSON 字符串里的样子
        "double_slash": slash.replace("/", "//"),
    }

    drive, tail = os.path.splitdrive(slash)               # ("D:", "/Projects/demo")
    if drive:
        letter = drive[0]
        forms["msys_lower"] = f"/{letter.lower()}{tail}"   # Git-Bash: /d/Projects/demo
        forms["msys_upper"] = f"/{letter.upper()}{tail}"
        forms["fileurl"] = "file:///" + slash
        forms["fileurl_quoted"] = "file:///" + urllib.parse.quote(slash)

    return forms


def build_pairs(old: str | os.PathLike, new: str | os.PathLike) -> list[tuple[bytes, bytes]]:
    """生成 (旧字节, 新字节) 替换对，覆盖「所有写法 × 所有编码」。

    返回顺序按长度从长到短 —— 否则短写法会先命中长写法的前缀，把长写法改坏。
    """
    om, nm = form_map(old), form_map(new)
    pairs: list[tuple[bytes, bytes]] = []

    for key, old_text in om.items():
        new_text = nm.get(key)
        if not new_text or old_text == new_text:
            continue
        for enc in ENCODINGS:
            try:
                ob = old_text.encode(enc)
                nb = new_text.encode(enc)
            except UnicodeEncodeError:      # 例如 gbk 编不出的字符
                continue
            if ob != nb:
                pairs.append((ob, nb))

    pairs.sort(key=lambda x: len(x[0]), reverse=True)

    seen: set[bytes] = set()
    unique: list[tuple[bytes, bytes]] = []
    for ob, nb in pairs:
        if ob in seen:
            continue
        seen.add(ob)
        unique.append((ob, nb))
    return unique


def replace_bytes(data: bytes, pairs: list[tuple[bytes, bytes]]) -> tuple[bytes, int]:
    """在字节流里做大小写不敏感的多对替换，返回 (新数据, 命中次数)。

    用字节级而不是文本级，是因为要同时照顾 .bat(GBK)、.ps1(UTF-8)、.cfg(ASCII)
    以及 PE 可执行文件里的 shebang —— 统一当二进制处理最省心。
    """
    total = 0
    for old_b, new_b in pairs:
        pattern = re.compile(re.escape(old_b), re.IGNORECASE)
        data, n = pattern.subn(lambda _m, nb=new_b: nb, data)
        total += n
    return data, total


def contains_any(data: bytes, pairs: list[tuple[bytes, bytes]]) -> bool:
    """只判断有没有命中，不改数据（用于"扫描报告"模式）。"""
    for old_b, _ in pairs:
        if re.search(re.escape(old_b), data, re.IGNORECASE):
            return True
    return False


def is_text(data: bytes) -> bool:
    """粗判是不是文本文件（够用即可，不做严格解码）。"""
    if not data:
        return True
    sample = data[:8192]
    # UTF-16：大量 0x00 且隔字节出现
    if sample.count(b"\x00") > len(sample) // 4:
        return True
    for enc in ("utf-8", "gbk"):
        try:
            sample.decode(enc)
            return True
        except UnicodeDecodeError:
            continue
    return False


def same_path(a: str | os.PathLike, b: str | os.PathLike) -> bool:
    """Windows 风格的大小写/分隔符不敏感比较。"""
    return os.path.normcase(normalize(a)) == os.path.normcase(normalize(b))


def is_within(child: str | os.PathLike, parent: str | os.PathLike) -> bool:
    """child 是否在 parent 之内（含自身）。"""
    c = os.path.normcase(os.path.abspath(normalize(child)))
    p = os.path.normcase(os.path.abspath(normalize(parent)))
    if c == p:
        return True
    return c.startswith(p + os.sep)


def walk_files(root: str | os.PathLike, *, skip_dirs=SKIP_DIRS):
    """遍历文件，跳过噪音目录（不跟随符号链接，避免死循环）。"""
    root = Path(root)
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = [d for d in dirnames if d.lower() not in skip_dirs]
        for name in filenames:
            yield Path(dirpath) / name


def longest_path_under(root: str | os.PathLike, limit: int = 20000) -> tuple[int, str]:
    """找出目录树里最长的绝对路径 —— 用来预警 Windows 的 260 字符限制。

    大项目（尤其带 venv）文件可能上万，超过 limit 就收手，避免预检卡住。
    """
    longest, sample, seen = 0, "", 0
    for path in walk_files(root):
        seen += 1
        if seen > limit:
            break
        n = len(os.path.abspath(path))
        if n > longest:
            longest, sample = n, str(path)
    return longest, sample
