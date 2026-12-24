"""批量模式的端到端测试：真实目录、真实 venv。

    python tests/e2e_batch.py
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

from rename_tool import batch, ideglobal, ideworkspace, project  # noqa: E402

# 测试不碰真实的 PyCharm 全局配置（jdk.table.xml / workspace/*.xml）
ideglobal.find_tables = lambda *_a, **_k: []
ideglobal.pycharm_running = lambda: False
ideworkspace.find_workspaces = lambda *_a, **_k: []
ideworkspace.pycharm_running = lambda: False

BASE_PY = Path(sys.executable)
LAB = (Path("D:/Projects/_e2e_batch") if os.name == "nt"
       else Path(tempfile.gettempdir()) / "_e2e_batch")

PASSED: list[str] = []
FAILED: list[str] = []


def check(cond: bool, label: str, detail: str = "") -> None:
    if cond:
        PASSED.append(label)
        print(f"  [OK] {label}")
    else:
        FAILED.append(label)
        print(f"  [FAIL] {label} {detail}")


def make_project(path: Path, venv: bool = False) -> None:
    subprocess.run([str(BASE_PY), str(HERE / "make_lab.py"), str(path)],
                   check=True, capture_output=True)
    if venv:
        subprocess.run([str(BASE_PY), "-m", "venv", str(path / ".venv")],
                       check=True, capture_output=True)


def run_pip(venv: Path) -> tuple[int, str]:
    exe = venv / ("Scripts/pip.exe" if os.name == "nt" else "bin/pip")
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    p = subprocess.run([str(exe), "--version"], capture_output=True, env=env)
    return p.returncode, (p.stdout + p.stderr).decode("utf-8", "replace")


def make_broken_venv(proj: Path) -> None:
    """造一个「有 pyvenv.cfg 但没有解释器」的假环境 —— 修不好，用来测停止行为。"""
    v = proj / ".venv"
    (v / "Scripts").mkdir(parents=True, exist_ok=True)
    (v / "pyvenv.cfg").write_text(
        "home = C:\\NoSuchPythonDir\n"
        "include-system-site-packages = false\n"
        "version = 3.13.0\n",
        encoding="utf-8",
    )


def opts_factory(fix_idea=True, mode=project.MODE_AUTO, scan=False):
    def make(name: str) -> project.Options:
        return project.Options(new_name=name, fix_idea=fix_idea, fix_venv=True,
                               venv_mode=mode, scan_others=scan)
    return make


# --------------------------------------------------------------------------- #

def test_find_children() -> None:
    print("\n[1] 扫文件夹：找出里面像项目的子目录")
    area = LAB / "扫扫看"
    shutil.rmtree(area, ignore_errors=True)
    area.mkdir(parents=True)
    make_project(area / "项目A")
    make_project(area / "项目B")
    make_project(area / "项目C")
    (area / "随手放的东西").mkdir()
    (area / "随手放的东西" / "笔记.txt").write_text("x", encoding="utf-8")
    (area / "node_modules" / "pkg").mkdir(parents=True)
    (area / ".git").mkdir()

    kids = batch.find_children(area)
    names = [k.name for k in kids]
    check(names == ["项目A", "项目B", "项目C"], "只挑出 3 个项目", str(names))
    check("随手放的东西" not in names, "没项目特征的目录被忽略")
    check("node_modules" not in names, "node_modules 被跳过")
    check(not batch.looks_like_project(area / "随手放的东西"), "纯文本目录不算项目")
    check(batch.looks_like_project(area / "项目A"), "有 .idea 的算项目")


def test_check_items() -> None:
    print("\n[2] 预检：重名 / 嵌套 / 非法名 / 空名")
    area = LAB / "预检"
    shutil.rmtree(area, ignore_errors=True)
    area.mkdir(parents=True)
    for n in ("甲", "乙", "丙"):
        make_project(area / n)
    make_project(area / "甲" / "里层项目")

    # 同一个父目录下改成同一个名字
    dup = [batch.Item(area / "甲", "新名"), batch.Item(area / "乙", "新名")]
    probs = batch.check_items(dup)
    check(len(probs) == 2, "两个撞名都被标出来", str(probs))

    # 非法字符
    bad = [batch.Item(area / "丙", "含有/斜杠")]
    check(0 in batch.check_items(bad), "非法字符被拦")

    # 空名：严格模式拦，宽松模式放
    empty = [batch.Item(area / "丙", "")]
    check(0 in batch.check_items(empty), "严格模式拦空名")
    check(not batch.check_items(empty, require_name=False), "宽松模式不拦空名")

    # 嵌套
    nested = [batch.Item(area / "甲", "甲的新名"),
              batch.Item(area / "甲" / "里层项目", "里层新名")]
    probs = batch.check_items(nested)
    check(1 in probs and "里面" in probs[1], "里层项目被拦（外层改名会让它失效）",
          str(probs))

    # 目标已经存在
    (area / "已占用").mkdir(exist_ok=True)
    exists = [batch.Item(area / "丙", "已占用")]
    check(0 in batch.check_items(exists), "目标已存在被拦")


def test_rule() -> None:
    print("\n[3] 命名规则")
    check(batch.apply_rule("demo", prefix="A_") == "A_demo", "加前缀")
    check(batch.apply_rule("demo", suffix="_v2") == "demo_v2", "加后缀")
    check(batch.apply_rule("old_demo_old", find="old", replace="new") == "new_demo_new",
          "替换所有出现")
    once = batch.apply_rule("demo", prefix="A_", suffix="_v2")
    again = batch.apply_rule("demo", prefix="A_", suffix="_v2")
    check(once == again == "A_demo_v2",
          "都基于原名算，界面上连点两次不会叠成 A_A_demo", f"{once} / {again}")


def test_batch_run() -> None:
    print("\n[4] 真跑一批（其中一个带真 venv）")
    area = LAB / "真跑"
    shutil.rmtree(area, ignore_errors=True)
    area.mkdir(parents=True)
    make_project(area / "爬虫")
    make_project(area / "带环境的", venv=True)

    items = [batch.Item(area / n) for n in ("爬虫", "带环境的")]
    for it in items:
        it.new_name = batch.apply_rule(it.current_name, prefix="新-")
    check(not batch.check_items(items), "预检没问题")

    report = batch.run_batch(items, opts_factory(), lambda m: None)
    check(report.count("ok") == 2, "两个都成功", str([o.status for o in report.outcomes]))
    check((area / "新-爬虫").is_dir(), "普通项目改名成功")
    check((area / "新-带环境的").is_dir(), "带 venv 的项目改名成功")

    code, out = run_pip(area / "新-带环境的" / ".venv")
    check(code == 0, "改名后 pip.exe 还能跑", out[:200])
    check("pip" in out.lower(), "pip 输出正常", out[:120])


def test_mixed_and_stop() -> None:
    print("\n[5] 坏名字只跳过，不连累别人")
    area = LAB / "混合"
    shutil.rmtree(area, ignore_errors=True)
    area.mkdir(parents=True)
    for n in ("好的", "坏的"):
        make_project(area / n)
    items = [batch.Item(area / "坏的", "含*星号"), batch.Item(area / "好的", "改好了")]
    report = batch.run_batch(items, opts_factory(), lambda m: None)
    statuses = [o.status for o in report.outcomes]
    check(statuses == ["skipped", "ok"], "坏的跳过、好的照改", str(statuses))
    check((area / "改好了").is_dir(), "好项目确实改成了")

    print("\n[6] 勾了「失败就停」：后面的不再动")
    area2 = LAB / "停止"
    shutil.rmtree(area2, ignore_errors=True)
    area2.mkdir(parents=True)
    make_project(area2 / "修不好的")
    make_broken_venv(area2 / "修不好的")
    make_project(area2 / "后面的")

    items = [batch.Item(area2 / "修不好的", "修不好的改"),
             batch.Item(area2 / "后面的", "后面的改")]
    report = batch.run_batch(items, opts_factory(mode=project.MODE_REPAIR),
                             lambda m: None, stop_on_error=True)
    statuses = [o.status for o in report.outcomes]
    check(statuses[0] in ("partial", "failed"), "第一个没弄好", str(statuses))
    check(statuses[1] == "skipped", "第二个被跳过", str(statuses))
    check("停止" in report.outcomes[1].message, "跳过原因写清楚了",
          report.outcomes[1].message)
    check((area2 / "后面的").is_dir(), "后面那个真的没被动")


def test_cli_dry_run() -> None:
    print("\n[7] 命令行 --dry-run")
    area = LAB / "命令行"
    shutil.rmtree(area, ignore_errors=True)
    area.mkdir(parents=True)
    for n in ("cmd1", "cmd2"):
        make_project(area / n)

    p = subprocess.run(
        [str(BASE_PY), str(ROOT / "cli.py"), "batch", str(area),
         "--prefix", "P_", "--dry-run"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    out = p.stdout + p.stderr
    check(p.returncode == 0, "退出码 0", out[-300:])
    check("预演" in out, "打印了预演", out[-300:])
    check("P_cmd1" in out and "P_cmd2" in out, "两个项目都算上了", out[-400:])
    check((area / "cmd1").is_dir(), "预演没动硬盘")


def test_cli_real() -> None:
    print("\n[8] 命令行真跑")
    area = LAB / "命令行真跑"
    shutil.rmtree(area, ignore_errors=True)
    area.mkdir(parents=True)
    make_project(area / "x1", venv=True)
    make_project(area / "x2")

    p = subprocess.run(
        [str(BASE_PY), str(ROOT / "cli.py"), "batch", str(area),
         "--find", "x", "--replace", "y", "--no-scan"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    out = p.stdout + p.stderr
    check(p.returncode == 0, "退出码 0", out[-300:])
    check((area / "y1").is_dir() and (area / "y2").is_dir(), "两个都改成了",
          str([p.name for p in area.iterdir()]))
    code, pipout = run_pip(area / "y1" / ".venv")
    check(code == 0, "改完 pip 还能跑", pipout[:200])


def main() -> int:
    if LAB.exists():
        shutil.rmtree(LAB, ignore_errors=True)
    LAB.mkdir(parents=True)

    test_find_children()
    test_check_items()
    test_rule()
    test_batch_run()
    test_mixed_and_stop()
    test_cli_dry_run()
    test_cli_real()

    print("\n" + "=" * 56)
    print(f"通过 {len(PASSED)} 项，失败 {len(FAILED)} 项")
    for f in FAILED:
        print(f"  未通过：{f}")
    print(f"测试目录：{LAB}（可手动删）")
    return 0 if not FAILED else 1


if __name__ == "__main__":
    sys.exit(main())
