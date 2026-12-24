"""端到端测试：跑真实目录、真实 venv，验证改名后功能是否真的恢复。

    python tests/e2e.py

不依赖 pytest，直接 python 运行，失败即抛异常。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

from rename_tool import idefix, ideglobal, ideworkspace, paths, project, venvfix  # noqa: E402

# 测试不碰真实的 PyCharm 全局配置（jdk.table.xml / workspace/*.xml）
ideglobal.find_tables = lambda *_a, **_k: []
ideglobal.pycharm_running = lambda: False
ideworkspace.find_workspaces = lambda *_a, **_k: []
ideworkspace.pycharm_running = lambda: False

BASE_PY = Path(sys.executable)
LAB = Path("D:/Projects/_e2e") if os.name == "nt" else Path(tempfile.gettempdir()) / "_e2e"

PASSED: list[str] = []
FAILED: list[str] = []


def check(cond: bool, label: str, detail: str = "") -> None:
    if cond:
        PASSED.append(label)
        print(f"  [OK] {label}")
    else:
        FAILED.append(label)
        print(f"  [FAIL] {label} {detail}")


def make_project(path: Path) -> None:
    subprocess.run(
        [str(BASE_PY), str(HERE / "make_lab.py"), str(path)],
        check=True, capture_output=True,
    )
    subprocess.run([str(BASE_PY), "-m", "venv", str(path / ".venv")],
                   check=True, capture_output=True)


def run_pip(venv: Path) -> tuple[int, str]:
    exe = venv / ("Scripts/pip.exe" if os.name == "nt" else "bin/pip")
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    p = subprocess.run([str(exe), "--version"], capture_output=True, env=env)
    return p.returncode, (p.stdout + p.stderr).decode("utf-8", "replace")


# --------------------------------------------------------------------------- #

def test_basic_rename() -> None:
    print("\n[1] 普通改名（中文名 → 更长的中文名）")
    old = LAB / "老项目"
    new = LAB / "新项目名字长一点"
    shutil.rmtree(old, ignore_errors=True)
    shutil.rmtree(new, ignore_errors=True)
    make_project(old)

    code, out = run_pip(old / ".venv")
    check(code == 0, "改名前 pip.exe 正常", out[:120])

    opts = project.Options(new_name=new.name)
    plan = project.build_plan(old, new.name, opts)
    check(plan.ok, "预检通过", "; ".join(plan.blockers))

    logs: list[str] = []
    res = project.execute(plan, opts, logs.append)
    check(res.renamed and new.is_dir(), "目录已改名")
    check(not old.exists(), "旧目录已消失")

    code, out = run_pip(new / ".venv")
    check(code == 0, "改名后 pip.exe 能跑", out[:200])
    check("新项目名字长一点" in out, "pip 报告的路径是新的", out[:200])

    # 逐字节确认没有旧路径残留
    stale = []
    for exe in (new / ".venv/Scripts").glob("*.exe"):
        hit = venvfix.read_exe_shebang(exe)
        if hit:
            text, _ = venvfix.decode_shebang(hit[2])
            if str(old).lower() in text.lower():
                stale.append(exe.name)
    check(not stale, "所有 exe 的 shebang 都指向新路径", str(stale))

    problems = venvfix.verify(venvfix.inspect_venv(new / ".venv"), old)
    check(not problems, "自检全部通过", "; ".join(problems))

    # .idea
    idea = new / ".idea"
    check((idea / ".name").read_text(encoding="utf-8").strip() == new.name, ".name 已更新")
    check((idea / f"{new.name}.iml").is_file(), "iml 已重命名")
    mod = (idea / "modules.xml").read_text(encoding="utf-8")
    check(f"{new.name}.iml" in mod and "老项目.iml" not in mod, "modules.xml 引用已更新")
    ws = (idea / "workspace.xml").read_text(encoding="utf-8")
    check(str(new) in ws and str(old) not in ws, "workspace.xml 里的绝对路径已更新")

    # 项目源码
    check((new / "main.py").is_file(), "源码文件还在")
    check(any("config.ini" in h[0] for h in res.scan_hits), "扫描报告里列出了 config.ini")


def test_case_only() -> None:
    print("\n[2] 只改大小写（demo → Demo）")
    old = LAB / "caseproj"
    new = LAB / "CaseProj"
    shutil.rmtree(old, ignore_errors=True)
    shutil.rmtree(new, ignore_errors=True)
    old.mkdir(parents=True)
    (old / "a.py").write_text("x=1\n", encoding="utf-8")

    opts = project.Options(new_name=new.name, fix_venv=False)
    plan = project.build_plan(old, new.name, opts)
    check(plan.ok, "预检通过（没有误报目标已存在）", "; ".join(plan.blockers))
    if plan.ok:
        project.execute(plan, opts)
        # Windows 大小写不敏感，old/new 两个路径会同时"存在"，
        # 所以只能靠目录里的真实名字来验证
        names = [p.name for p in LAB.iterdir()]
        check("CaseProj" in names, "目录名确实变成了大写形式", str(names))
        check("caseproj" not in names, "旧的小写名字已不在列表中", str(names))


def test_invalid_names() -> None:
    print("\n[3] 非法名称 / 冲突目标")
    src = LAB / "conflict_src"
    dst = LAB / "conflict_dst"
    shutil.rmtree(src, ignore_errors=True)
    shutil.rmtree(dst, ignore_errors=True)
    src.mkdir(parents=True)
    dst.mkdir(parents=True)

    opts = project.Options(new_name="x")
    p1 = project.build_plan(src, "conflict_dst", opts)
    check(not p1.ok and "已存在" in p1.blockers[0], "目标已存在会被拦下", str(p1.blockers))

    p2 = project.build_plan(src, "a/b", opts)
    check(not p2.ok, "名称含斜杠会被拦下", str(p2.blockers))

    p3 = project.build_plan(src, "CON", opts)
    check(not p3.ok, "Windows 保留名会被拦下", str(p3.blockers))

    p4 = project.build_plan(src, "  ", opts)
    check(not p4.ok, "空名称会被拦下", str(p4.blockers))


def test_repair_broken() -> None:
    print("\n[4] 救回已被改坏的项目")
    old = LAB / "被改坏的项目"
    other = LAB / "原本的名字"
    shutil.rmtree(old, ignore_errors=True)
    shutil.rmtree(other, ignore_errors=True)
    make_project(other)

    # 手动改名，模拟"用户自己在资源管理器里改了名"
    other.rename(old)
    code, _ = run_pip(old / ".venv")
    check(code != 0, "确认此时 pip.exe 已坏")

    v = venvfix.detect(old)[0]
    guessed = venvfix.guess_old_root(v, old)
    check(guessed is not None and paths.same_path(guessed, other),
          "能从 exe 反推出旧路径", str(guessed))

    res = project.repair_only(old, project.Options(new_name=""), lambda m: None)
    check(res.ok, "修复报告为成功")
    code, out = run_pip(old / ".venv")
    check(code == 0, "修复后 pip.exe 能跑", out[:200])


def test_no_venv() -> None:
    print("\n[5] 没有虚拟环境的项目")
    old = LAB / "纯代码项目"
    new = LAB / "纯代码项目改名后"
    shutil.rmtree(old, ignore_errors=True)
    shutil.rmtree(new, ignore_errors=True)
    old.mkdir(parents=True)
    (old / "readme.md").write_text("hello\n", encoding="utf-8")

    opts = project.Options(new_name=new.name)
    plan = project.build_plan(old, new.name, opts)
    check(plan.ok, "预检通过")
    res = project.execute(plan, opts)
    check(res.renamed and new.is_dir(), "目录改名成功")
    check((new / "readme.md").is_file(), "文件还在")


def test_multi_history() -> None:
    """一个 venv 里混着多段历史路径：改过好几次名 / 挪过几次家留下的。

    真实案例：pip 装的一批记着 A 路径，后来 PyInstaller 装的那批记着 B 路径。
    只认一个旧根的话，只能修好其中一批。
    """
    print("\n[6] 多段历史路径")
    root = LAB / "多段历史项目"
    shutil.rmtree(root, ignore_errors=True)
    make_project(root)

    v = venvfix.detect(root)[0]
    scripts = root / ".venv" / "Scripts"
    fake_a = r"D:\OldPlace\多段历史项目\.venv\Scripts\python.exe"
    fake_b = r"D:\Projects\多段历史项目\.venv\Scripts\python.exe"

    exes = [e for e in sorted(scripts.glob("*.exe")) if venvfix.read_exe_shebang(e)]
    check(len(exes) >= 3, "至少 3 个入口程序", str(len(exes)))
    for i, exe in enumerate(exes):
        start, end, raw = venvfix.read_exe_shebang(exe)
        _text, enc = venvfix.decode_shebang(raw)
        venvfix.write_exe_shebang(exe, start, end, fake_a if i % 2 == 0 else fake_b, enc)

    # 文本文件里也写一段历史路径（activate.bat 的 VIRTUAL_ENV）
    act = scripts / "activate.bat"
    raw_act = act.read_bytes()
    wrote_text = False
    for enc in ("utf-8", "gbk"):
        old_b = str(root).encode(enc)
        if old_b in raw_act:
            act.write_bytes(raw_act.replace(old_b, r"D:\OldPlace\多段历史项目".encode(enc)))
            wrote_text = True
            break
    check(wrote_text, "已把 activate.bat 改成历史路径")

    guessed = venvfix.guess_old_roots(v, root)
    check(len(guessed) >= 2, "能识别出多段历史路径", str(guessed))

    res = project.repair_only(root, project.Options(new_name=""), lambda m: None)
    check(res.ok, "整体修复成功", str([o.problems for o in res.venvs]))

    target = str(v.python).lower()
    leftover = []
    for e in sorted(scripts.glob("*.exe")):
        hit = venvfix.read_exe_shebang(e)
        if hit:
            t, _ = venvfix.decode_shebang(hit[2])
            if t.lower() != target:
                leftover.append((e.name, t))
    check(not leftover, "所有入口点都指向当前解释器", str(leftover))

    if wrote_text:
        check("OldPlace" not in act.read_text(encoding="utf-8", errors="ignore"),
              "activate.bat 里的历史路径也修了")

    probs = venvfix.verify(v)
    check(not probs, "自检通过", str(probs))


def main() -> int:
    if LAB.exists():
        shutil.rmtree(LAB, ignore_errors=True)
    LAB.mkdir(parents=True)

    test_basic_rename()
    test_case_only()
    test_invalid_names()
    test_repair_broken()
    test_no_venv()
    test_multi_history()

    print("\n" + "=" * 56)
    print(f"通过 {len(PASSED)} 项，失败 {len(FAILED)} 项")
    for f in FAILED:
        print(f"  未通过：{f}")
    print(f"测试目录：{LAB}（可手动删）")
    return 0 if not FAILED else 1


if __name__ == "__main__":
    sys.exit(main())
