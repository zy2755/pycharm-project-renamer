"""端到端测试：同步 PyCharm 全局解释器表（jdk.table.xml）。

    python tests/e2e_ideglobal.py

不依赖 pytest，直接 python 运行，失败即抛异常。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import xml.dom.minidom
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

from rename_tool import ideglobal, ideworkspace, paths, project, venvfix  # noqa: E402

BASE_PY = Path(sys.executable)
LAB = (Path("D:/Projects/_e2e_ideglobal") if os.name == "nt"
       else Path(tempfile.gettempdir()) / "_e2e_ideglobal")

PASSED: list[str] = []
FAILED: list[str] = []
_ORIG_FIND_TABLES = ideglobal.find_tables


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


# 一块「属于旧项目」的 SDK + 一块别的项目的 + 一块占位符形式（$USER_HOME$）
TABLE_TEMPLATE = """<?xml version="1.0" encoding="UTF-8"?>
<application>
  <component name="PythonSdkTable">
    <jdk version="2">
      <name value="{old_bs}\\.venv" />
      <type value="Python SDK" />
      <version value="Python 3.13.15" />
      <homePath value="{old_fs}/.venv/Scripts/python.exe" />
      <roots>
        <classPath>
          <root type="composite">
            <root url="file://{old_fs}/.venv/Lib/site-packages" type="simple" />
            <root url="file://D:/Python313/Lib" type="simple" />
          </root>
        </classPath>
      </roots>
      <additional ASSOCIATED_PROJECT_PATH="{old_fs}" WORKING_DIRECTORY="{old_bs}" SDK_UUID="uuid-1111">
        <setting name="FLAVOR_ID" value="VirtualEnvSdkFlavor" />
        <setting name="FLAVOR_DATA" value="{{}}" />
      </additional>
    </jdk>
    <jdk version="2">
      <name value="D:\\Other\\keepme\\.venv" />
      <type value="Python SDK" />
      <homePath value="D:/Other/keepme/.venv/Scripts/python.exe" />
      <roots>
        <classPath>
          <root type="composite">
            <root url="file://D:/Other/keepme/.venv/Lib/site-packages" type="simple" />
          </root>
        </classPath>
      </roots>
      <additional ASSOCIATED_PROJECT_PATH="D:/Other/keepme" WORKING_DIRECTORY="D:\\Other\\keepme" SDK_UUID="uuid-2222" />
    </jdk>
    <jdk version="2">
      <name value="$USER_HOME$/someproj/.venv" />
      <type value="Python SDK" />
      <homePath value="$USER_HOME$/someproj/.venv/Scripts/python.exe" />
    </jdk>
  </component>
</application>
"""


def write_table(path: Path, old_root: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        TABLE_TEMPLATE.format(old_bs=str(old_root), old_fs=old_root.as_posix()),
        encoding="utf-8", newline="",
    )


def set_idea_sdk(root: Path, sdk_name: str) -> None:
    """把 .idea 里的解释器名改成真实 PyCharm 的路径形式（D:\\旧项目\\.venv）。"""
    iml = root / ".idea" / f"{root.name}.iml"
    text = iml.read_text(encoding="utf-8")
    text = text.replace(f'jdkName="Python 3.13 ({root.name})"', f'jdkName="{sdk_name}"')
    iml.write_text(text, encoding="utf-8")
    misc = root / ".idea" / "misc.xml"
    t2 = misc.read_text(encoding="utf-8")
    t2 = t2.replace(f'project-jdk-name="Python 3.13 ({root.name})"',
                    f'project-jdk-name="{sdk_name}"')
    misc.write_text(t2, encoding="utf-8")


# --------------------------------------------------------------------------- #

def test_pure_sync() -> None:
    print("\n[1] 直接同步全局表（只动匹配的块）")
    work = LAB / "pure"
    shutil.rmtree(work, ignore_errors=True)
    old = work / "oldproj"
    new = work / "newproj"
    old.mkdir(parents=True)
    table = work / "jdk.table.xml"
    write_table(table, old)
    before = table.read_bytes()

    rep = ideglobal.sync_sdks(old, new, tables=[table], running_check=lambda: False)
    check(rep.applied and rep.sdk_count == 1, "识别并同步 1 个 SDK 条目", str(rep))
    check(len(rep.backups) == 1 and Path(rep.backups[0]).read_bytes() == before,
          "写之前先备份原文件")
    text = table.read_text(encoding="utf-8")
    check("oldproj" not in text, "旧路径完全消失")
    check(str(new) in text and new.as_posix() in text,
          "反斜杠 / 正斜杠两种写法都换了")
    check(f"file://{new.as_posix()}/.venv/Lib/site-packages" in text,
          "site-packages 的 root url 也换了")
    check('ASSOCIATED_PROJECT_PATH="' + new.as_posix() + '"' in text
          and 'WORKING_DIRECTORY="' + str(new) + '"' in text,
          "additional 里的两个路径也换了")
    check("D:/Other/keepme/.venv/Scripts/python.exe" in text
          and "$USER_HOME$/someproj/.venv/Scripts/python.exe" in text,
          "别的项目的 SDK、占位符形式的 SDK 原样保留")
    xml.dom.minidom.parse(str(table))
    print("  [OK] 改完的 XML 结构合法")

    backups_before = sorted(work.glob("jdk.table.xml.bak-*"))
    rep2 = ideglobal.sync_sdks(old, new, tables=[table], running_check=lambda: False)
    check(not rep2.applied and rep2.sdk_count == 0, "再跑一次没有变化（幂等）")
    check(sorted(work.glob("jdk.table.xml.bak-*")) == backups_before, "没有多余的备份")


def test_running_skip() -> None:
    print("\n[2] PyCharm 正在运行时跳过")
    work = LAB / "running"
    shutil.rmtree(work, ignore_errors=True)
    old = work / "oldproj"
    new = work / "newproj"
    old.mkdir(parents=True)
    table = work / "jdk.table.xml"
    write_table(table, old)
    before = table.read_bytes()

    rep = ideglobal.sync_sdks(old, new, tables=[table], running_check=lambda: True)
    check(rep.skipped_running and not rep.applied and rep.sdk_count == 0,
          "检测到运行中就不动手", str(rep))
    check(table.read_bytes() == before, "文件内容未变")
    check(not list(work.glob("jdk.table.xml.bak-*")), "没有生成备份")


def test_find_tables() -> None:
    print("\n[3] 找 PyCharm 配置目录（多版本、多产品）")
    if os.name != "nt":
        print("  [SKIP] 非 Windows 跳过")
        return
    appdata = LAB / "appdata"
    shutil.rmtree(appdata, ignore_errors=True)
    t1 = appdata / "JetBrains" / "PyCharm2026.2" / "options" / "jdk.table.xml"
    t2 = appdata / "JetBrains" / "PyCharmCE2025.2" / "options" / "jdk.table.xml"
    other = appdata / "JetBrains" / "IntelliJIdea2025.1" / "options" / "jdk.table.xml"
    nocomp = appdata / "JetBrains" / "PyCharm2024.1" / "options" / "other.xml"
    for p in (t1, t2, other, nocomp):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("<application/>", encoding="utf-8")

    prev = ideglobal.find_tables
    ideglobal.find_tables = _ORIG_FIND_TABLES        # 用真实实现（main 里为兜底 patch 过）
    try:
        got = ideglobal.find_tables(appdata)
        check(set(got) == {t1, t2}, "只挑 PyCharm*/options/jdk.table.xml", str(got))

        empty = appdata / "nope"
        empty.mkdir(parents=True)
        check(ideglobal.find_tables(empty) == [], "没有配置目录时返回空")
    finally:
        ideglobal.find_tables = prev


def test_execute_rename() -> None:
    print("\n[4] 改名流程自动同步（execute）")
    work = LAB / "flow"
    old = work / "oldflow"
    new = work / "newflow"
    shutil.rmtree(work, ignore_errors=True)
    make_project(old)
    table = work / "jdk.table.xml"
    write_table(table, old)
    set_idea_sdk(old, str(old) + "\\.venv")

    prev_find, prev_run = ideglobal.find_tables, ideglobal.pycharm_running
    ideglobal.find_tables = lambda *_a, **_k: [table]
    ideglobal.pycharm_running = lambda: False
    try:
        opts = project.Options(new_name=new.name)
        plan = project.build_plan(old, new.name, opts)
        logs: list[str] = []
        res = project.execute(plan, opts, logs.append)
    finally:
        ideglobal.find_tables, ideglobal.pycharm_running = prev_find, prev_run

    check(res.ok and new.is_dir(), "改名成功", "; ".join(res.fatal))
    check(res.ide_sdk is not None and res.ide_sdk.sdk_count == 1,
          "自动同步了 1 个 SDK 条目", str(res.ide_sdk))
    check(any("解释器表" in m for m in logs), "日志里有解释器表的记录")
    text = table.read_text(encoding="utf-8")
    check("oldflow" not in text and "newflow" in text, "表里旧路径已换成新路径")
    check(len(res.ide_sdk.backups) == 1 and Path(res.ide_sdk.backups[0]).is_file(),
          "备份文件在")

    iml = (new / ".idea" / f"{new.name}.iml").read_text(encoding="utf-8")
    expect_jdk = f'jdkName="{new}\\.venv"'
    check(expect_jdk in iml, ".iml 的 jdkName 同步成了新名字", iml)
    check(f'<name value="{new}\\.venv" />' in text,
          "表里的 SDK 名和 .iml 的 jdkName 对上了")
    xml.dom.minidom.parse(str(table))
    print("  [OK] 改完的 XML 结构合法")


def test_repair_only_syncs_global() -> None:
    print("\n[5] venv 已经修好，但 PyCharm 配置还是旧的（只修虚拟环境）")
    work = LAB / "repair"
    old = work / "oldrep"
    new = work / "newrep"
    shutil.rmtree(work, ignore_errors=True)
    make_project(old)
    table = work / "jdk.table.xml"
    write_table(table, old)
    set_idea_sdk(old, str(old) + "\\.venv")

    # 模拟用户自己改了目录名（.idea、venv、全局表都还是旧路径）
    os.rename(old, new)

    # 第一遍：只修 venv，不动 PyCharm 配置
    res0 = project.repair_only(new, project.Options(new_name="", fix_ide_sdk=False),
                               lambda _m: None)
    check(res0.ok, "先只把 venv 修好", str([o.problems for o in res0.venvs]))
    v = venvfix.detect(new)[0]
    check(not venvfix.guess_old_roots(v, new), "此时 venv 里已经没有旧路径线索")
    check("oldrep" in table.read_text(encoding="utf-8"), "全局表还是旧路径")

    # 从 .idea 残留的 jdkName 反推旧项目根
    olds = ideglobal.guess_old_roots(new, [v.root])
    check(any(paths.same_path(p, old) for p in olds),
          "能从 .idea 反推出旧项目根", str(olds))

    prev_find, prev_run = ideglobal.find_tables, ideglobal.pycharm_running
    ideglobal.find_tables = lambda *_a, **_k: [table]
    ideglobal.pycharm_running = lambda: False
    try:
        res = project.repair_only(new, project.Options(new_name=""), lambda _m: None)
    finally:
        ideglobal.find_tables, ideglobal.pycharm_running = prev_find, prev_run

    check(res.ok, "第二遍修复成功", str([o.problems for o in res.venvs]))
    check(res.ide_sdk is not None and res.ide_sdk.sdk_count >= 1,
          "重新点一次修复，全局表也同步了", str(res.ide_sdk))
    text = table.read_text(encoding="utf-8")
    check("oldrep" not in text and "newrep" in text, "表里已指向新路径")
    iml = (new / ".idea" / "oldrep.iml").read_text(encoding="utf-8")
    check("oldrep" not in iml and "newrep" in iml, ".idea 里的旧引用也同步了", iml)


def test_skip_flag() -> None:
    print("\n[6] Options.fix_ide_sdk=False 时不碰全局表")
    work = LAB / "flag"
    old = work / "oldflag"
    new = work / "newflag"
    shutil.rmtree(work, ignore_errors=True)
    make_project(old)
    table = work / "jdk.table.xml"
    write_table(table, old)
    before = table.read_bytes()

    prev_find, prev_run = ideglobal.find_tables, ideglobal.pycharm_running
    ideglobal.find_tables = lambda *_a, **_k: [table]
    ideglobal.pycharm_running = lambda: False
    try:
        opts = project.Options(new_name=new.name, fix_ide_sdk=False)
        plan = project.build_plan(old, new.name, opts)
        res = project.execute(plan, opts, lambda _m: None)
    finally:
        ideglobal.find_tables, ideglobal.pycharm_running = prev_find, prev_run

    check(res.ok, "改名仍然成功")
    check(res.ide_sdk is None, "没有执行同步")
    check(table.read_bytes() == before, "全局表原样未动")


def main() -> int:
    # 兜底：任何情况下都不碰真实用户的 PyCharm 配置
    global _ORIG_FIND_TABLES
    _ORIG_FIND_TABLES = ideglobal.find_tables
    ideglobal.find_tables = lambda *_a, **_k: []
    ideglobal.pycharm_running = lambda: False
    # 终端记忆同步不是本文件的测试对象，也别去碰真实配置
    ideworkspace.find_workspaces = lambda *_a, **_k: []
    ideworkspace.pycharm_running = lambda: False

    if LAB.exists():
        shutil.rmtree(LAB, ignore_errors=True)
    LAB.mkdir(parents=True)

    test_pure_sync()
    test_running_skip()
    test_find_tables()
    test_execute_rename()
    test_repair_only_syncs_global()
    test_skip_flag()

    print("\n" + "=" * 56)
    print(f"通过 {len(PASSED)} 项，失败 {len(FAILED)} 项")
    for f in FAILED:
        print(f"  未通过：{f}")
    print(f"测试目录：{LAB}（可手动删）")
    return 0 if not FAILED else 1


if __name__ == "__main__":
    sys.exit(main())
