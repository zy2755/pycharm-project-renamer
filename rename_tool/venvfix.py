"""虚拟环境探测、原位修复、重建、验证。

关键认知（实测得出，别凭直觉）：

1. 目录改名后 venv 并不是"整个坏掉"。`pyvenv.cfg` 里的 `home` 指向的是
   **基础解释器**（在 Python 安装目录，不在项目里），所以它不受影响；
   `Scripts/python.exe` 也是个聪明的转发器，靠 pyvenv.cfg 找家。所以
   `python -m pip` 改名后照样能跑。

2. 真正坏的是 `Scripts` 下由 pip 生成的入口点 exe（pip.exe、pytest.exe、
   django-admin.exe…）。它们是「PE 启动器 + 尾部附加数据」的结构：

       [PE 启动器本体][#!D:\\旧路径\\.venv\\Scripts\\python.exe\n][zip(__main__.py)]

   那行 shebang 是硬编码的绝对路径，目录一改名就指向虚空。

3. 所以修复 = 把这行 shebang 换成新路径。不用重装依赖，秒级完成。
   实测：即使新旧路径长度差很多、路径含中文，替换后立刻可用。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from . import paths

IS_WINDOWS = os.name == "nt"
CREATE_NO_WINDOW = 0x08000000 if IS_WINDOWS else 0

# venv 目录的常见叫法
VENV_NAMES = (".venv", "venv", "env", ".env", "virtualenv", ".virtualenv")


@dataclass
class VenvInfo:
    """一个虚拟环境的静态信息。"""

    root: Path
    scripts: Path
    python: Path
    base_python: Path | None = None
    version: str = ""
    system_site: bool = False
    created_by: str = ""

    @property
    def name(self) -> str:
        return self.root.name

    @property
    def label(self) -> str:
        ver = f"Python {self.version}" if self.version else "Python ?"
        return f"{self.name}  ({ver})"


@dataclass
class RepairReport:
    exe_fixed: int = 0
    text_fixed: int = 0
    files_touched: list[str] = field(default_factory=list)
    pyc_removed: int = 0
    problems: list[str] = field(default_factory=list)

    @property
    def changed(self) -> bool:
        return bool(self.files_touched)


# --------------------------------------------------------------------------- #
# 探测
# --------------------------------------------------------------------------- #

def _read_cfg(cfg_path: Path) -> dict[str, str]:
    data: dict[str, str] = {}
    try:
        text = cfg_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return data
    for line in text.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            data[k.strip().lower()] = v.strip()
    return data


def inspect_venv(root: Path) -> VenvInfo | None:
    """把一个目录当成 venv 检查，不是就返回 None。"""
    root = Path(root)
    cfg = root / "pyvenv.cfg"
    if not cfg.is_file():
        return None

    info = _read_cfg(cfg)
    scripts = root / ("Scripts" if IS_WINDOWS else "bin")
    py = scripts / ("python.exe" if IS_WINDOWS else "python")

    base: Path | None = None
    for key in ("executable", "home"):
        raw = info.get(key)
        if not raw:
            continue
        cand = Path(raw)
        if cand.is_file():
            base = cand
            break
        exe = cand / ("python.exe" if IS_WINDOWS else "python")
        if exe.is_file():
            base = exe
            break

    return VenvInfo(
        root=root,
        scripts=scripts,
        python=py,
        base_python=base,
        version=info.get("version", ""),
        system_site=info.get("include-system-site-packages", "false").lower() == "true",
        created_by=info.get("command", ""),
    )


def detect(root: str | os.PathLike, max_depth: int = 2) -> list[VenvInfo]:
    """在项目里找虚拟环境：先看常见名字，再有限深度地找 pyvenv.cfg。"""
    root = Path(root)
    found: list[VenvInfo] = []
    seen: set[str] = set()

    def add(p: Path) -> None:
        key = os.path.normcase(str(p.resolve()))
        if key in seen:
            return
        info = inspect_venv(p)
        if info:
            seen.add(key)
            found.append(info)

    for name in VENV_NAMES:
        cand = root / name
        if cand.is_dir():
            add(cand)

    # 兜底：有些项目把 venv 放在后端子目录里（server/.venv）
    base_depth = len(root.parts)
    for dirpath, dirnames, filenames in os.walk(root):
        depth = len(Path(dirpath).parts) - base_depth
        if depth >= max_depth:
            dirnames[:] = []
            continue
        dirnames[:] = [d for d in dirnames if d.lower() not in paths.SKIP_DIRS]
        if "pyvenv.cfg" in filenames:
            add(Path(dirpath))

    return found


# --------------------------------------------------------------------------- #
# exe 里的 shebang
# --------------------------------------------------------------------------- #

_SHEBANG_SCAN = 4096


def read_exe_shebang(path: Path) -> tuple[int, int, bytes] | None:
    """定位 pip 生成的入口点 exe 里的 shebang。

    返回 (内容起点, 内容终点, 原始字节)，区间不含 `#!` 前缀和结尾换行。
    不是这种结构的 exe（例如 python.exe 本体）返回 None。
    """
    try:
        data = path.read_bytes()
    except OSError:
        return None

    eocd = data.rfind(b"PK\x05\x06")
    if eocd < 22:
        return None
    comment_len = int.from_bytes(data[eocd + 20:eocd + 22], "little")
    if eocd + 22 + comment_len != len(data):
        return None                                  # EOCD 必须在文件最末尾

    cd_size = int.from_bytes(data[eocd + 12:eocd + 16], "little")
    cd_off = int.from_bytes(data[eocd + 16:eocd + 20], "little")
    zip_start = eocd - cd_size - cd_off
    if zip_start <= 0 or data[zip_start:zip_start + 4] != b"PK\x03\x04":
        return None

    low = max(0, zip_start - _SHEBANG_SCAN)
    idx = data.rfind(b"#!", low, zip_start)
    if idx < 0:
        return None

    body = data[idx + 2:zip_start]
    if not body:
        return None

    # 行尾风格有两种，都要认：
    #   distlib 0.3.7+（Python 3.11 起）：  "#!D:\...\python.exe\n"
    #   distlib 老版本（Python 3.10 及以前）："#!D:\...\python.exe\n\r\n"
    # 老版本的 shebang 后还跟一个空行，所以不能只剥一个 \n。
    stripped = body.rstrip(b"\r\n")
    trailing = len(body) - len(stripped)
    if trailing == 0:
        return None                                  # shebang 必须紧贴 zip
    if b"\n" in stripped or b"\r" in stripped or not stripped:
        return None

    # end 指向 shebang 内容的末尾，行尾原样留在原地，替换后风格不变
    return idx + 2, idx + 2 + len(stripped), stripped


def decode_shebang(raw: bytes) -> tuple[str, str]:
    """shebang 内容解码，返回 (文本, 使用的编码)。"""
    for enc in ("utf-8", "gbk", "mbcs", "latin-1"):
        try:
            return raw.decode(enc), enc
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("latin-1"), "latin-1"


def write_exe_shebang(path: Path, start: int, end: int, new_text: str, enc: str = "utf-8") -> bool:
    """把新的解释器路径写回 exe。

    长度可以变 —— 因为 zip 内部的偏移量都是相对 zip 起点算的，
    shebang 变长只会整体平移 zip，不影响它的可解析性（实测有效）。
    """
    try:
        data = path.read_bytes()
        new_raw = new_text.encode(enc, errors="replace")
        out = data[:start] + new_raw + data[end:]
        path.write_bytes(out)
        return True
    except OSError:
        return False


# --------------------------------------------------------------------------- #
# 修复
# --------------------------------------------------------------------------- #

def _shebang_target(venv: VenvInfo, text: str) -> str | None:
    """这条 shebang 应该指向哪个解释器。

    只认解释器本身（python.exe / pythonw.exe）。指向别的东西的一律不动，
    免得把某些自定义入口点的参数行改坏。
    """
    name = Path(text.strip().strip('"')).name.lower()
    if name in ("python.exe", "python"):
        return str(venv.python)
    if name in ("pythonw.exe", "pythonw"):
        pw = venv.scripts / ("pythonw.exe" if IS_WINDOWS else "pythonw")
        return str(pw) if pw.is_file() else str(venv.python)
    return None


def _fix_exe_shebangs(venv: VenvInfo, report: RepairReport) -> None:
    """把每个入口点的 shebang 归位到**当前** venv 的解释器。

    不依赖「旧路径」推断 —— 一个 venv 可能经历过多次搬家/改名，不同时期装的包
    会记录不同的历史路径（pip 装的记一条、后来 PyInstaller 装的又记另一条）。
    只要 exe 指的还不是当前 venv 的 python.exe，就改过来。
    """
    if not venv.scripts.is_dir():
        return
    for exe in sorted(venv.scripts.glob("*.exe")):
        hit = read_exe_shebang(exe)
        if not hit:
            continue
        start, end, raw = hit
        text, enc = decode_shebang(raw)
        target = _shebang_target(venv, text)
        if target is None or paths.same_path(text.strip().strip('"'), target):
            continue
        # 编码优先沿用原来的（多为 utf-8）；编不了再退回 utf-8，启动器都认
        try:
            new_raw = target.encode(enc)
        except (UnicodeEncodeError, LookupError):
            new_raw = target.encode("utf-8")
        try:
            data = exe.read_bytes()
            exe.write_bytes(data[:start] + new_raw + data[end:])
            report.exe_fixed += 1
            report.files_touched.append(str(exe))
        except OSError as exc:
            report.problems.append(f"{exe.name} 写入失败：{exc}")


def _fix_text_file(path: Path, pairs, report: RepairReport) -> None:
    try:
        raw = path.read_bytes()
    except OSError:
        return
    if not raw or not paths.is_text(raw):
        return
    new_raw, n = paths.replace_bytes(raw, pairs)
    if n == 0:
        return
    try:
        path.write_bytes(new_raw)
        report.text_fixed += n
        report.files_touched.append(str(path))
    except OSError as exc:
        report.problems.append(f"{path.name} 写入失败：{exc}")


def _fix_scripts(venv: VenvInfo, pairs, report: RepairReport) -> None:
    """activate / activate.bat / Activate.ps1 / deactivate.bat 等。"""
    if not venv.scripts.is_dir():
        return
    for item in sorted(venv.scripts.iterdir()):
        if not item.is_file():
            continue
        if item.suffix.lower() in (".exe", ".dll", ".pyd"):
            continue
        _fix_text_file(item, pairs, report)


def _fix_site_packages(venv: VenvInfo, pairs, report: RepairReport) -> None:
    """可编辑安装（pip install -e）会把项目路径写进这些文件。"""
    sp = venv.root / "Lib" / "site-packages"
    if not sp.is_dir():
        # POSIX 布局：lib/python3.13/site-packages
        lib = venv.root / "lib"
        cands = sorted(lib.glob("python*/site-packages")) if lib.is_dir() else []
        if not cands:
            return
        sp = cands[0]

    patterns = ("*.pth", "*.egg-link", "__editable__*", "*.dist-info/direct_url.json",
                "_virtualenv*.py", "*.egg-info/SOURCES.txt")
    for pattern in patterns:
        for f in sp.glob(pattern):
            if f.is_file():
                _fix_text_file(f, pairs, report)


def _fix_pyvenv_cfg(venv: VenvInfo, pairs, report: RepairReport) -> None:
    cfg = venv.root / "pyvenv.cfg"
    if cfg.is_file():
        _fix_text_file(cfg, pairs, report)


def _clean_pycache(root: Path) -> int:
    """清掉 __pycache__：.pyc 里存了旧绝对路径，留着 traceback 会显示老路径。

    只清 venv 自己的脚本目录 —— site-packages 里几万个第三方 .pyc 清了纯属浪费，
    它们就算带着旧路径也不影响运行。
    """
    n = 0
    for target in (root / "__pycache__", root / "Scripts" / "__pycache__",
                   root / "bin" / "__pycache__"):
        if target.is_dir():
            shutil.rmtree(target, ignore_errors=True)
            n += 1
    return n


def _merge_pairs(olds: list[str], new_root: str) -> list[tuple[bytes, bytes]]:
    """把多个旧根 → 新根的替换对合并去重。"""
    pairs: list[tuple[bytes, bytes]] = []
    seen: set[bytes] = set()
    for old in olds:
        for a, b in paths.build_pairs(old, new_root):
            key = a.lower()
            if key not in seen:
                seen.add(key)
                pairs.append((a, b))
    return pairs


def repair(venv: VenvInfo, old_root: str | os.PathLike | None, new_root: str | os.PathLike,
           clean_pyc: bool = True) -> RepairReport:
    """原位修复：把所有历史旧路径改成新路径，入口点逐个归位。

    old_root 只是"已知的那个旧根"；venv 自己从 exe 里读出来的历史根也会一并处理 ——
    一个 venv 可能改过几次名/挪过几次家，不同时期装的包记的路径不一样。
    """
    new_root = str(new_root)
    olds: list[str] = []
    if old_root:
        olds.append(str(old_root))
    for r in guess_old_roots(venv, new_root):
        if not any(paths.same_path(str(r), o) for o in olds):
            olds.append(str(r))

    pairs = _merge_pairs(olds, new_root)
    report = RepairReport()

    _fix_exe_shebangs(venv, report)
    _fix_scripts(venv, pairs, report)
    _fix_pyvenv_cfg(venv, pairs, report)
    _fix_site_packages(venv, pairs, report)

    if clean_pyc:
        report.pyc_removed = _clean_pycache(venv.root)

    return report


# --------------------------------------------------------------------------- #
# 验证
# --------------------------------------------------------------------------- #

def _run(cmd: list[str], timeout: int = 60) -> tuple[int, str]:
    try:
        # 子进程管道 stdout 默认跟系统 locale（中文 Windows 是 GBK），
        # 不强制 UTF-8 的话中文路径会被解码成乱码，自检误报「部分完成」
        env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
        proc = subprocess.run(
            [str(c) for c in cmd],
            capture_output=True,
            timeout=timeout,
            creationflags=CREATE_NO_WINDOW,
            env=env,
        )
        out = (proc.stdout or b"") + (proc.stderr or b"")
        return proc.returncode, out.decode("utf-8", errors="replace").strip()
    except (OSError, subprocess.SubprocessError) as exc:
        return -1, str(exc)


def _has_old_path(text: str, old_norm: str) -> bool:
    """旧路径必须是完整路径段：新名字以旧名字开头时（爬虫工具 → 爬虫工具Pro）
    新路径包含旧路径前缀，裸子串匹配会误报残留。"""
    tn = os.path.normcase(paths.normalize(text))
    start = 0
    while (i := tn.find(old_norm, start)) != -1:
        j = i + len(old_norm)
        if j == len(tn) or tn[j] in "\\/":
            return True
        start = i + 1
    return False


def verify(venv: VenvInfo, old_root: str | os.PathLike | None = None) -> list[str]:
    """检查 venv 是否真的能用，返回问题清单（空 = 健康）。"""
    problems: list[str] = []

    if not venv.python.is_file():
        problems.append(f"找不到解释器 {venv.python}")
        return problems

    # 1) 解释器能启动，且 sys.prefix 指向自己
    code, out = _run([venv.python, "-c", "import sys;print(sys.prefix)"], timeout=60)
    if code != 0:
        problems.append(f"解释器无法运行：{out[:300]}")
    else:
        tail = out.splitlines()[-1].strip() if out.strip() else ""
        if not tail:
            problems.append("解释器没有输出 sys.prefix")
        elif not paths.same_path(tail, venv.root):
            problems.append(f"解释器认错了家：sys.prefix={tail}")

    # 2) pip 模块可用
    code, out = _run([venv.python, "-m", "pip", "--version"], timeout=120)
    if code != 0:
        problems.append(f"pip 模块不可用：{out[:300]}")

    # 3) 入口点 exe 的 shebang 是否都指向真实存在的解释器
    old_norm = os.path.normcase(paths.normalize(old_root)) if old_root else None
    for exe in sorted(venv.scripts.glob("*.exe")):
        hit = read_exe_shebang(exe)
        if not hit:
            continue
        text, _enc = decode_shebang(hit[2])
        if not Path(text).is_file():
            problems.append(f"{exe.name} 里的 shebang 指向不存在的文件：{text}")
        elif old_norm and _has_old_path(text, old_norm):
            problems.append(f"{exe.name} 仍残留旧路径：{text}")

    # 4) 真正跑一次 pip.exe（最能说明问题）
    pip_exe = venv.scripts / "pip.exe"
    if pip_exe.is_file():
        code, out = _run([pip_exe, "--version"], timeout=120)
        if code != 0:
            detail = out[:200] if out else "无输出（启动器找不到解释器）"
            problems.append(f"pip.exe 无法启动：{detail}")

    return problems


# --------------------------------------------------------------------------- #
# 重建（兜底方案）
# --------------------------------------------------------------------------- #

def freeze(venv: VenvInfo) -> str:
    """导出依赖清单。改名后也能做 —— 因为 python.exe 本身没坏。"""
    code, out = _run([venv.python, "-m", "pip", "freeze", "--all"], timeout=180)
    return out if code == 0 else ""


def rebuild(root: Path, base_python: Path, packages: str,
            system_site: bool = False) -> tuple[bool, str]:
    """删掉并重建 venv，再按清单装回依赖（需要联网）。"""
    root = Path(root)
    if not base_python.is_file():
        return False, f"基础解释器不存在：{base_python}"

    if root.exists():
        shutil.rmtree(root, ignore_errors=True)

    cmd = [str(base_python), "-m", "venv", str(root)]
    if system_site:
        cmd.append("--system-site-packages")
    code, out = _run(cmd, timeout=300)
    if code != 0:
        return False, f"创建虚拟环境失败：{out[:400]}"

    info = inspect_venv(root)
    if not info:
        return False, "创建后没找到 pyvenv.cfg"

    pkgs = "\n".join(
        ln for ln in packages.splitlines()
        if ln.strip() and not ln.startswith("#")
    )
    if not pkgs.strip():
        return True, "已重建（原环境没有第三方依赖）"

    req = root.parent / f".{root.name}-requirements.tmp"
    try:
        req.write_text(pkgs, encoding="utf-8")
        code, out = _run([info.python, "-m", "pip", "install", "-r", str(req)], timeout=1800)
        if code != 0:
            return False, f"依赖安装失败（可能是没联网）：{out[-500:]}"
        return True, f"已重建并装回 {len(pkgs.splitlines())} 条依赖"
    finally:
        req.unlink(missing_ok=True)


def entry_points(venv: VenvInfo) -> list[str]:
    """列出 venv 里所有带 shebang 的入口点，界面上给用户看。"""
    out = []
    for exe in sorted(venv.scripts.glob("*.exe")):
        hit = read_exe_shebang(exe)
        if hit:
            text, _ = decode_shebang(hit[2])
            out.append(f"{exe.name} → {text}")
    return out


def _project_depth(venv: VenvInfo, current_root: Path) -> int:
    """venv 相对项目根的层数（通常是 1：<root>/.venv）。"""
    try:
        return len(venv.root.resolve().relative_to(current_root.resolve()).parts)
    except (ValueError, OSError):
        return 1


def _root_from_python(python_path: Path, depth: int) -> Path | None:
    """<root>/.venv/Scripts/python.exe → <root>。结构不像 venv 就返回 None。"""
    if python_path.parent.name.lower() != "scripts":
        return None
    old_root = python_path.parent.parent          # venv 根
    for _ in range(depth):
        old_root = old_root.parent
    if old_root == old_root.parent:               # 不会认到盘符根
        return None
    return old_root


def guess_old_roots(venv: VenvInfo, current_root: str | os.PathLike) -> list[Path]:
    """列出 exe 里记着的**所有**历史项目根（排除当前根），按出现次数从多到少。

    为什么要"所有"：一个 venv 可能被改过好几次名 / 挪过几次家 ——
    早期装的包记早期路径，后来装的包记后来的路径（比如 PyInstaller 的入口点
    和 pip 的入口点就可能不是同一批）。只认一个旧根，另一批就修不到。
    """
    current_root = Path(current_root)
    depth = _project_depth(venv, current_root)
    if not venv.scripts.is_dir():
        return []

    counts: dict[str, int] = {}
    first_seen: dict[str, Path] = {}
    for exe in sorted(venv.scripts.glob("*.exe")):
        hit = read_exe_shebang(exe)
        if not hit:
            continue
        text, _ = decode_shebang(hit[2])
        p = Path(text.strip().strip('"'))
        if p.name.lower() not in ("python.exe", "python", "pythonw.exe", "pythonw"):
            continue
        old_root = _root_from_python(p, depth)
        if old_root is None or paths.same_path(old_root, current_root):
            continue
        key = os.path.normcase(paths.normalize(str(old_root)))
        counts[key] = counts.get(key, 0) + 1
        first_seen.setdefault(key, old_root)

    return [first_seen[k] for k in sorted(counts, key=lambda k: -counts[k])]


def guess_old_root(venv: VenvInfo, current_root: str | os.PathLike) -> Path | None:
    """最可能的那个旧根（出现次数最多）。给界面提示和兼容旧调用用。"""
    roots = guess_old_roots(venv, current_root)
    return roots[0] if roots else None
