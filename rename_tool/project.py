"""改名总流程：预检 → 改目录 → 修 .idea → 修 venv → 验证 → 报告。"""

from __future__ import annotations

import os
import re
import shutil
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import idefix, ideglobal, ideworkspace, paths, venvfix

Log = Callable[[str], None]

INVALID_CHARS = set('\\/:*?"<>|')
RESERVED_NAMES = {"CON", "PRN", "AUX", "NUL"} | {
    f"{p}{i}" for p in ("COM", "LPT") for i in range(1, 10)
}

# venv_mode
MODE_AUTO = "auto"
MODE_REPAIR = "repair"
MODE_REBUILD = "rebuild"

MAX_SCAN_SIZE = 2 * 1024 * 1024


# --------------------------------------------------------------------------- #
# 数据结构
# --------------------------------------------------------------------------- #

@dataclass
class Options:
    new_name: str
    fix_idea: bool = True
    fix_venv: bool = True
    venv_mode: str = MODE_AUTO
    clean_pyc: bool = True
    scan_others: bool = True
    fix_ide_sdk: bool = True          # 同步 PyCharm 全局解释器表（jdk.table.xml）
    fix_ide_ws: bool = True           # 同步 PyCharm 工作区记忆（终端标签目录等）


@dataclass
class Plan:
    old_root: Path
    new_root: Path
    old_name: str
    new_name: str
    venvs: list[venvfix.VenvInfo] = field(default_factory=list)
    idea: Path | None = None
    has_git: bool = False
    blockers: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.blockers


@dataclass
class VenvOutcome:
    venv: venvfix.VenvInfo
    action: str = ""                       # repaired / rebuilt / skipped / failed
    report: venvfix.RepairReport | None = None
    problems: list[str] = field(default_factory=list)
    message: str = ""


@dataclass
class Result:
    ok: bool = False
    renamed: bool = False
    plan: Plan | None = None
    idea: idefix.IdeaReport | None = None
    ide_sdk: ideglobal.SyncReport | None = None
    ide_ws: ideworkspace.SyncReport | None = None
    venvs: list[VenvOutcome] = field(default_factory=list)
    scan_hits: list[tuple[str, int]] = field(default_factory=list)
    messages: list[str] = field(default_factory=list)
    fatal: str = ""


# --------------------------------------------------------------------------- #
# 校验
# --------------------------------------------------------------------------- #

def validate_name(name: str) -> str | None:
    """返回错误描述；合法则返回 None。"""
    name = name.strip()
    if not name:
        return "新名称不能为空"
    if name in (".", ".."):
        return "新名称不能是 . 或 .."
    bad = sorted(INVALID_CHARS & set(name))
    if bad:
        return "名称里不能包含这些字符：" + " ".join(bad)
    if name.upper() in RESERVED_NAMES or name.split(".")[0].upper() in RESERVED_NAMES:
        return f"「{name}」是 Windows 保留名称，换一个吧"
    if name.endswith((" ", ".")):
        return "名称不能以空格或点结尾"
    return None


def build_plan(old_root: str | os.PathLike, new_name: str, opts: Options | None = None) -> Plan:
    old_root = Path(os.path.abspath(str(old_root)))
    new_name = new_name.strip()

    # 名字不合法时不能去拼路径（"a/b" 这类会让 pathlib 直接抛 ValueError）
    err = validate_name(new_name)
    if err:
        plan = Plan(old_root=old_root, new_root=old_root,
                    old_name=old_root.name, new_name=new_name)
        plan.blockers.append(err)
        return plan

    # 盘符根（D:\）没有 with_name，先挡掉
    if old_root.parent == old_root:
        plan = Plan(old_root=old_root, new_root=old_root,
                    old_name=old_root.name, new_name=new_name)
        plan.blockers.append("不能给盘符根目录改名")
        return plan

    plan = Plan(old_root=old_root, new_root=old_root.with_name(new_name),
                old_name=old_root.name, new_name=new_name)

    if not old_root.is_dir():
        plan.blockers.append(f"目录不存在：{old_root}")
        return plan

    if new_name == old_root.name:
        plan.blockers.append("新名称和现在一样，不用改")
        return plan

    # 只改大小写（demo → Demo）时，Windows 认为"目标已存在"，但这恰恰是要做的事
    case_only = (paths.same_path(plan.new_root, old_root)
                 and plan.new_root.name != old_root.name)
    if plan.new_root.exists() and not case_only:
        plan.blockers.append(f"目标已存在：{plan.new_root}")
        return plan

    # 工具自己如果躺在要被改名的目录里，改名会把自己连根拔起
    try:
        tool_dir = Path(__file__).resolve().parent.parent
        if paths.is_within(tool_dir, old_root):
            plan.blockers.append(
                "这个工具本身就放在要改名的目录里，改不了。"
                "请把工具挪到别处（比如 D:\\Tools）再运行。"
            )
    except OSError:
        pass

    plan.idea = idefix.find_idea(old_root)
    plan.has_git = (old_root / ".git").exists()
    plan.venvs = venvfix.detect(old_root)

    # 路径长度预警
    longest, sample = paths.longest_path_under(old_root)
    if longest:
        delta = len(str(plan.new_root)) - len(str(old_root))
        projected = longest + delta
        if projected > 258:
            plan.warnings.append(
                f"改名后最长路径会到 {projected} 个字符，超过 Windows 熟悉的 260 上限，"
                f"可能有个别文件操作失败（例如：{sample}）"
            )

    if not plan.venvs:
        plan.warnings.append("没找到虚拟环境，只改目录名")

    return plan


# --------------------------------------------------------------------------- #
# 执行
# --------------------------------------------------------------------------- #

def _human(exc: OSError) -> str:
    code = getattr(exc, "winerror", None)
    if code == 32:
        return "有程序正在占用这个目录（通常是 PyCharm、终端或正在跑的脚本），请先关掉再试"
    if code == 5:
        return "没有权限改这个目录，试试用管理员身份运行"
    if code == 183:
        return "目标已存在"
    if code == 17:
        return "不能跨盘移动"
    return f"{exc.strerror or exc}（错误码 {code}）"


def scan_others(root: Path, old_root: Path, venv_roots: list[Path],
                exclude: list[Path] | None = None) -> list[tuple[str, int]]:
    """只读扫描：项目里还有哪些文件写着旧路径（不修改，只报告）。"""
    old_norm = paths.normalize(old_root)
    # 边界 lookahead：新名字以旧名字开头时，新路径含旧路径前缀，不能算残留
    boundary = rb"(?=[\\/\"'\s]|$)"
    pattern = re.compile(re.escape(old_norm.encode("utf-8")) + boundary, re.IGNORECASE)
    pattern_gbk = re.compile(re.escape(old_norm.encode("gbk", errors="ignore")) + boundary,
                             re.IGNORECASE)
    skip = {os.path.normcase(str(p)) for p in venv_roots}
    skip.update(os.path.normcase(str(p)) for p in (exclude or []))
    skip.add(os.path.normcase(str(Path(root) / ".idea")))

    hits: list[tuple[str, int]] = []
    for path in paths.walk_files(root):
        try:
            if path.stat().st_size > MAX_SCAN_SIZE:
                continue
        except OSError:
            continue
        spath = os.path.normcase(str(path))
        if any(spath.startswith(s + os.sep) for s in skip):
            continue
        if path.suffix.lower() in (".exe", ".dll", ".pyd", ".pyc", ".zip", ".whl",
                                   ".png", ".jpg", ".jpeg", ".gif", ".ico", ".pdf"):
            continue
        try:
            raw = path.read_bytes()
        except OSError:
            continue
        if not raw:
            continue
        n = len(pattern.findall(raw)) + len(pattern_gbk.findall(raw))
        if n:
            hits.append((str(path.relative_to(root)), n))
    return hits


def _clean_project_caches(root: Path, venv_roots: list[Path]) -> int:
    """清项目自己的 __pycache__（venv 里的不动）。"""
    skip = tuple(os.path.normcase(str(v)) for v in venv_roots)
    n = 0
    for dirpath, dirnames, _ in os.walk(root):
        here = os.path.normcase(dirpath)
        if any(here == s or here.startswith(s + os.sep) for s in skip):
            dirnames[:] = []
            continue
        dirnames[:] = [d for d in dirnames if d.lower() not in paths.SKIP_DIRS]
        if "__pycache__" in dirnames:
            shutil.rmtree(Path(dirpath) / "__pycache__", ignore_errors=True)
            dirnames.remove("__pycache__")
            n += 1
    return n


def _sync_ide_sdks(old_root: Path, new_root: Path, res: Result, log: Log,
                   title: str = "同步 PyCharm 全局解释器表…") -> ideglobal.SyncReport | None:
    """同步 PyCharm 全局解释器表里指向旧路径的 SDK 条目（失败只记日志，不中断）。"""
    log(title)
    try:
        srep = ideglobal.sync_sdks(old_root, new_root)
    except Exception as exc:                      # noqa: BLE001
        log(f"  同步解释器表时出错：{exc}")
        return None
    if res.ide_sdk is None:
        res.ide_sdk = srep
    else:
        res.ide_sdk.merge(srep)
    if srep.skipped_running:
        log("  PyCharm 正在运行，先跳过（关掉 PyCharm 后再运行一次即可）")
    elif srep.sdk_count:
        log(f"  更新了 {srep.sdk_count} 个 SDK 条目，原配置已备份")
    elif srep.problems:
        for prob in srep.problems:
            log(f"  问题：{prob}")
    else:
        log("  没有指向旧路径的条目，无需改动")
    return srep


def _sync_ide_ws(old_root: Path, new_root: Path, res: Result, log: Log,
                 title: str = "同步 PyCharm 终端记忆目录…") -> ideworkspace.SyncReport | None:
    """同步 PyCharm 工作区记忆里跑偏的终端目录和旧路径（失败只记日志，不中断）。"""
    log(title)
    try:
        wrep = ideworkspace.sync_workspace(old_root, new_root)
    except Exception as exc:                      # noqa: BLE001
        log(f"  同步终端记忆时出错：{exc}")
        return None
    if res.ide_ws is None:
        res.ide_ws = wrep
    else:
        res.ide_ws.merge(wrep)
    if wrep.skipped_running:
        log("  PyCharm 正在运行，先跳过（关掉 PyCharm 后再运行一次即可）")
    elif wrep.tab_count or wrep.path_count:
        bits: list[str] = []
        if wrep.tab_count:
            bits.append(f"{wrep.tab_count} 个终端标签目录")
        if wrep.path_count:
            bits.append(f"{wrep.path_count} 处旧路径")
        log("  更新了 " + "、".join(bits) + "，原状态已备份")
        for line in wrep.changed_tabs:
            log(f"    {line}")
    elif wrep.problems:
        for prob in wrep.problems:
            log(f"  问题：{prob}")
    else:
        log("  终端记忆没有跑偏，无需改动")
    return wrep


def _handle_venv(plan: Plan, old_v: venvfix.VenvInfo, new_root: Path, opts: Options,
                 frozen: dict[str, str], res: Result, log: Log) -> None:
    """处理单个虚拟环境：修 / 重建 / 验证。"""
    old_root = plan.old_root
    new_venv_root = new_root / old_v.root.relative_to(old_root)
    new_v = venvfix.inspect_venv(new_venv_root) or old_v
    base = old_v.base_python or (new_v.python.parent / ("python.exe" if os.name == "nt" else "python"))

    outcome = VenvOutcome(venv=new_v)
    res.venvs.append(outcome)
    log(f"处理虚拟环境 {new_v.name} …")

    if opts.venv_mode == MODE_REBUILD:
        ok, msg = venvfix.rebuild(new_venv_root, base,
                                  frozen.get(str(old_v.root), ""), old_v.system_site)
        outcome.action = "rebuilt" if ok else "failed"
        outcome.message = msg
        log(f"  {msg}")
        outcome.problems = venvfix.verify(new_v, old_root)
        return

    rep = venvfix.repair(new_v, old_root, new_root, clean_pyc=opts.clean_pyc)
    outcome.report = rep
    outcome.action = "repaired"
    detail = f"修好 {rep.exe_fixed} 个入口程序"
    if rep.text_fixed:
        detail += f"、{rep.text_fixed} 处路径"
    outcome.message = detail
    log(f"  {detail}")

    outcome.problems = venvfix.verify(new_v, old_root)

    if outcome.problems and opts.venv_mode == MODE_AUTO:
        log(f"  自检没过（{len(outcome.problems)} 项），改用重建…")
        packages = frozen.get(str(old_v.root)) or venvfix.freeze(old_v)
        ok, msg = venvfix.rebuild(new_venv_root, base, packages, old_v.system_site)
        outcome.action = "rebuilt" if ok else "failed"
        outcome.message += "；" + msg
        log(f"  {msg}")
        outcome.problems = venvfix.verify(new_v, old_root)

    for prob in outcome.problems:
        log(f"  仍未通过：{prob}")


def execute(plan: Plan, opts: Options, log: Log = lambda _m: None) -> Result:
    res = Result(plan=plan)
    if not plan.ok:
        res.fatal = "；".join(plan.blockers)
        return res

    old_root, new_root = plan.old_root, plan.new_root
    t0 = time.time()

    # 先把当前工作目录挪开，免得自己锁住要改名的目录
    try:
        os.chdir(tempfile.gettempdir())
    except OSError:
        pass

    # 重建模式必须先导出依赖清单（此时 python.exe 还能用）
    frozen: dict[str, str] = {}
    if opts.fix_venv and plan.venvs:
        for v in plan.venvs:
            if opts.venv_mode == MODE_REBUILD:
                log(f"导出 {v.name} 的依赖清单…")
                frozen[str(v.root)] = venvfix.freeze(v)

    # ---- 1. 改目录名 ----
    log(f"改目录名：{old_root.name}  →  {plan.new_name}")
    try:
        os.rename(old_root, new_root)
        res.renamed = True
        log("  目录名已改好")
    except OSError as exc:
        res.fatal = _human(exc)
        log(f"  失败：{res.fatal}")
        return res

    # ---- 2. 修 .idea ----
    if opts.fix_idea and plan.idea:
        log("修复 .idea 配置…")
        try:
            rep = idefix.fix_idea(new_root, plan.old_name, plan.new_name, old_root)
            res.idea = rep
            log(f"  改了 {len(set(rep.touched_files))} 个配置文件"
                + (f"，{rep.module_renamed}" if rep.module_renamed else ""))
            for note in rep.notes:
                log(f"  提示：{note}")
            for prob in rep.problems:
                log(f"  问题：{prob}")
        except Exception as exc:                      # noqa: BLE001 —— 不能让单个配置文件毁掉整个流程
            log(f"  .idea 修复时出错：{exc}")

        # ---- 2b. 同步 PyCharm 全局解释器表（jdk.table.xml）----
        # 它按 .iml 里的 jdkName 查 SDK 的 homePath；不改的话，PyCharm 会报
        # Cannot run program "旧路径\.venv\Scripts\python.exe"
        if opts.fix_ide_sdk:
            _sync_ide_sdks(old_root, new_root, res, log)

        # ---- 2c. 同步 PyCharm 工作区记忆（终端标签目录等）----
        # 终端标签上次停在哪是 PyCharm 记在用户目录里的；旧目录没了会被退回到
        # 父目录，PyCharm 找不到对应解释器就不给终端激活 venv（没有 (.venv) 提示符）
        if opts.fix_ide_ws:
            _sync_ide_ws(old_root, new_root, res, log)

    # ---- 3. 修虚拟环境 ----
    if opts.fix_venv:
        for old_v in plan.venvs:
            try:
                _handle_venv(plan, old_v, new_root, opts, frozen, res, log)
            except Exception as exc:                  # noqa: BLE001
                log(f"  处理 {old_v.name} 时出错：{exc}")

    # ---- 4. 清项目自己的编译缓存（.pyc 里存着旧路径） ----
    if opts.clean_pyc:
        n = _clean_project_caches(
            new_root,
            [new_root / v.root.relative_to(old_root) for v in plan.venvs],
        )
        if n:
            log(f"清理了 {n} 个 __pycache__（里面的 .pyc 记着旧路径）")

    # ---- 5. 扫一遍项目里其它地方的旧路径（只报告） ----
    if opts.scan_others:
        log("扫描项目内其它文件里的旧路径…")
        try:
            res.scan_hits = scan_others(
                new_root, old_root,
                [new_root / v.root.relative_to(old_root) for v in plan.venvs],
                exclude=[Path(__file__).resolve().parent.parent],
            )
        except OSError as exc:
            log(f"  扫描中断：{exc}")
        log(f"  发现 {len(res.scan_hits)} 个文件提到旧路径" if res.scan_hits else "  没有其它文件残留旧路径")

    elapsed = time.time() - t0
    res.ok = all(o.action != "failed" and not o.problems for o in res.venvs) if res.venvs else True
    res.messages.append(f"用时 {elapsed:.1f} 秒")
    log(f"完成（{elapsed:.1f} 秒）")
    return res


def repair_only(root: str | os.PathLike, opts: Options, log: Log = lambda _m: None) -> Result:
    """不改名，只把已经坏掉的虚拟环境救回来。

    旧路径不用问用户 —— 直接问 exe 里的 shebang，它自己记得。
    """
    root = Path(os.path.abspath(str(root)))
    res = Result(plan=Plan(old_root=root, new_root=root, old_name=root.name, new_name=root.name))

    if not root.is_dir():
        res.fatal = f"目录不存在：{root}"
        return res

    venvs = venvfix.detect(root)
    if not venvs:
        res.fatal = "没找到虚拟环境"
        return res

    candidates: list[Path] = []
    seen_old: set[str] = set()

    def _remember(p: Path) -> None:
        key = os.path.normcase(paths.normalize(str(p)))
        if key in seen_old or paths.same_path(p, root):
            return
        seen_old.add(key)
        candidates.append(p)

    for v in venvs:
        outcome = VenvOutcome(venv=v)
        res.venvs.append(outcome)
        log(f"检查 {v.name} …")

        old_roots = venvfix.guess_old_roots(v, root)
        for old in old_roots:
            _remember(old)
        if not old_roots:
            outcome.action = "skipped"
            outcome.message = "里面的路径都是对的，不用修"
            outcome.problems = venvfix.verify(v)
            log(f"  {outcome.message}")
            continue

        old_root = old_roots[0]
        log(f"  它以为自己在：{old_root}"
            + (f"（另有 {len(old_roots) - 1} 段历史路径）" if len(old_roots) > 1 else ""))
        for other in old_roots[1:]:
            log(f"    历史路径：{other}")
        rep = venvfix.repair(v, old_root, root, clean_pyc=opts.clean_pyc)
        outcome.report = rep
        outcome.action = "repaired"
        outcome.message = f"修好 {rep.exe_fixed} 个入口程序"
        if rep.text_fixed:
            outcome.message += f"、{rep.text_fixed} 处路径"
        log(f"  {outcome.message}")

        outcome.problems = venvfix.verify(v, old_root)
        for prob in outcome.problems:
            log(f"  仍未通过：{prob}")

    # .idea 里残留的旧引用能反推出旧项目根（venv 已经修好时，只剩它还记着旧路径）
    for old in ideglobal.guess_old_roots(root, [v.root for v in venvs]):
        _remember(old)

    # PyCharm 全局解释器表 + .idea 里残留的旧引用：
    # 就算 venv 已经修好（exe 里是新路径），这一层也可能是旧的。
    if opts.fix_ide_sdk:
        for old in candidates:
            srep = _sync_ide_sdks(old, root, res, log,
                                  title=f"同步 PyCharm 解释器表（{old.name} → {root.name}）…")
            if srep is not None and srep.sdk_count:
                try:
                    irep = idefix.fix_idea(root, root.name, root.name, old)
                    if irep.touched_files:
                        log(f"  同步了 .idea 里的 {len(set(irep.touched_files))} 个配置文件")
                except Exception as exc:              # noqa: BLE001
                    log(f"  .idea 同步时出错：{exc}")

    # PyCharm 工作区记忆里的终端标签目录：就算旧根未知（venv 早已修好），
    # 也按「不在项目里且是项目上级目录或已不存在」归位到项目根
    if opts.fix_ide_ws:
        olds = candidates or [root]
        for old in olds:
            title = (f"同步 PyCharm 终端记忆（{old.name} → {root.name}）…"
                     if not paths.same_path(old, root) else "检查 PyCharm 终端记忆…")
            _sync_ide_ws(old, root, res, log, title=title)

    res.ok = all(o.action != "failed" and not o.problems for o in res.venvs)
    return res


def rollback(plan: Plan, log: Log = lambda _m: None) -> bool:
    """把目录名改回去（仅在还没做其它破坏性操作时可靠）。"""
    if not plan.new_root.exists() or plan.old_root.exists():
        return False
    try:
        os.chdir(tempfile.gettempdir())
        os.rename(plan.new_root, plan.old_root)
        log(f"已回滚成 {plan.old_root.name}")
        return True
    except OSError as exc:
        log(f"回滚失败：{_human(exc)}")
        return False
