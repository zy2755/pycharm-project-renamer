"""端到端测试：同步 PyCharm 工作区记忆（workspace/<ProjectId>.xml）。

    python tests/e2e_ideworkspace.py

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

from rename_tool import ideglobal, ideworkspace, project  # noqa: E402

BASE_PY = Path(sys.executable)
LAB = (Path("D:/Projects/_e2e_ideworkspace") if os.name == "nt"
       else Path(tempfile.gettempdir()) / "_e2e_ideworkspace")

PASSED: list[str] = []
FAILED: list[str] = []
_ORIG_FIND_WS = ideworkspace.find_workspaces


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


def add_pid(root: Path, pid: str) -> None:
    """给 .idea/workspace.xml 塞一个 ProjectId（真实 PyCharm 项目都有）。"""
    ws = root / ".idea" / "workspace.xml"
    t = ws.read_text(encoding="utf-8")
    t = t.replace("</project>", f'  <component name="ProjectId" id="{pid}" />\n</project>')
    ws.write_text(t, encoding="utf-8")


def set_idea_sdk(root: Path, sdk_name: str) -> None:
    iml = root / ".idea" / f"{root.name}.iml"
    text = iml.read_text(encoding="utf-8")
    text = text.replace(f'jdkName="Python 3.13 ({root.name})"', f'jdkName="{sdk_name}"')
    iml.write_text(text, encoding="utf-8")
    misc = root / ".idea" / "misc.xml"
    t2 = misc.read_text(encoding="utf-8")
    t2 = t2.replace(f'project-jdk-name="Python 3.13 ({root.name})"',
                    f'project-jdk-name="{sdk_name}"')
    misc.write_text(t2, encoding="utf-8")


def ws_xml(old: Path, new: Path, *, fallback: Path, other: Path, gone: Path,
           sibling: Path) -> str:
    escaped = str(old).replace("\\", "\\\\")
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<project version="4">\n'
        '  <component name="FileEditorManager">\n'
        '    <leaf>\n'
        f'      <file name="main.py" url="file://{old.as_posix()}/main.py" />\n'
        '    </leaf>\n'
        '  </component>\n'
        '  <component name="PropertiesComponent"><![CDATA[{\n'
        '  "keyToString": {\n'
        f'    "last_opened_file_path": "{escaped}",\n'
        f'    "terminal.sibling": "{sibling}"\n'
        '  }\n'
        '}]]></component>\n'
        '  <component name="TerminalTabsStorage">\n'
        '    <option name="tabs">\n'
        f'      <TerminalSessionPersistedTab name="本地" workingDirectory="{old}" processType="SHELL">\n'
        '        <option name="shellCommand">\n'
        '          <option value="powershell.exe" />\n'
        '        </option>\n'
        '      </TerminalSessionPersistedTab>\n'
        f'      <TerminalSessionPersistedTab name="子目录" workingDirectory="{old}\\sub" processType="SHELL" />\n'
        f'      <TerminalSessionPersistedTab name="回退" workingDirectory="{fallback}" processType="SHELL" />\n'
        f'      <TerminalSessionPersistedTab name="已删" workingDirectory="{gone}" processType="SHELL" />\n'
        f'      <TerminalSessionPersistedTab name="别的" workingDirectory="{other}" processType="SHELL" />\n'
        '    </option>\n'
        '  </component>\n'
        '</project>\n'
    )


def simple_ws_xml(tabs: list[tuple[str, str]], extra: str = "") -> str:
    body = "\n".join(
        f'      <TerminalSessionPersistedTab name="{n}" workingDirectory="{cwd}" processType="SHELL" />'
        for n, cwd in tabs
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<project version="4">\n'
        f'  {extra}\n'
        '  <component name="TerminalTabsStorage">\n'
        '    <option name="tabs">\n'
        f"{body}\n"
        '    </option>\n'
        '  </component>\n'
        '</project>\n'
    )


# --------------------------------------------------------------------------- #

def test_pure_sync() -> None:
    print("\n[1] 直接同步工作区记忆（只动匹配的路径与跑偏的终端目录）")
    work = LAB / "pure"
    shutil.rmtree(work, ignore_errors=True)
    old = work / "oldws"
    new = work / "newws"
    old.mkdir(parents=True)
    other = work / "other_keep"
    other.mkdir(parents=True)
    gone = work / "was_deleted"
    sibling = work / "oldws2" / "keep"
    sibling.mkdir(parents=True)

    ws = work / "state.xml"
    ws.write_text(
        ws_xml(old, new, fallback=work, other=other, gone=gone, sibling=sibling),
        encoding="utf-8", newline="",
    )
    before = ws.read_bytes()

    rep = ideworkspace.sync_workspace(old, new, workspaces=[ws], running_check=lambda: False)
    check(rep.applied and rep.path_count == 4, "把 4 处旧路径换成新路径", str(rep))
    check(rep.tab_count == 2 and len(rep.changed_tabs) == 2,
          "归位 2 个跑偏的终端标签（回退到父目录 / 目录已不存在）", str(rep.changed_tabs))
    check(len(rep.backups) == 1 and Path(rep.backups[0]).read_bytes() == before,
          "写之前先备份原文件")

    text = ws.read_text(encoding="utf-8")
    check("oldws/" not in text and "oldws\\" not in text.replace("oldws2", ""),
          "旧路径（含正斜杠写法）都换掉了")
    check(f'url="file://{new.as_posix()}/main.py"' in text, "file:// 形式也换了")
    check(f'last_opened_file_path": "{str(new).replace(chr(92), chr(92) * 2)}"' in text,
          "JSON 转义的双反斜杠写法也换了")
    check(f'workingDirectory="{new}"' in text, "终端标签在旧根 → 换成新根")
    check(f'workingDirectory="{new}\\sub"' in text, "终端标签在旧根子目录 → 跟着换")
    check(text.count(f'workingDirectory="{new}"') == 3,
          "回退到父目录、目录已不存在的两个标签都归位到新根")
    check(f'workingDirectory="{other}"' in text, "用户自己 cd 去的现存目录不动")
    check(str(sibling) in text, "只是名字前缀相同（oldws2）的兄弟目录不受影响")
    xml.dom.minidom.parse(str(ws))
    print("  [OK] 改完的 XML 结构合法")

    backups_before = sorted(work.glob("state.xml.bak-*"))
    rep2 = ideworkspace.sync_workspace(old, new, workspaces=[ws], running_check=lambda: False)
    check(not rep2.applied and rep2.tab_count == 0 and rep2.path_count == 0,
          "再跑一次没有变化（幂等）")
    check(sorted(work.glob("state.xml.bak-*")) == backups_before, "没有多余的备份")


def test_running_skip() -> None:
    print("\n[2] PyCharm 正在运行时跳过")
    work = LAB / "running"
    shutil.rmtree(work, ignore_errors=True)
    old = work / "oldws"
    new = work / "newws"
    old.mkdir(parents=True)
    ws = work / "state.xml"
    ws.write_text(simple_ws_xml([("本地", str(old))]), encoding="utf-8")
    before = ws.read_bytes()

    rep = ideworkspace.sync_workspace(old, new, workspaces=[ws], running_check=lambda: True)
    check(rep.skipped_running and not rep.applied, "检测到运行中就不动手", str(rep))
    check(ws.read_bytes() == before, "文件内容未变")
    check(not list(work.glob("state.xml.bak-*")), "没有生成备份")


def test_find_and_pid() -> None:
    print("\n[3] 找工作区文件 / 按 ProjectId 精确匹配")
    if os.name != "nt":
        print("  [SKIP] 非 Windows 跳过")
        return
    work = LAB / "discover"
    shutil.rmtree(work, ignore_errors=True)
    appdata = work / "appdata"
    w1 = appdata / "JetBrains" / "PyCharm2026.2" / "workspace" / "PIDAAA.xml"
    w2 = appdata / "JetBrains" / "PyCharmCE2025.2" / "workspace" / "PIDBBB.xml"
    other = appdata / "JetBrains" / "IntelliJIdea2025.1" / "workspace" / "PIDCCC.xml"
    junk = appdata / "JetBrains" / "PyCharm2026.2" / "workspace" / "notes.txt"
    table = appdata / "JetBrains" / "PyCharm2026.2" / "options" / "jdk.table.xml"
    for p in (w1, w2, other, junk, table):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("<project/>", encoding="utf-8")

    prev = ideworkspace.find_workspaces
    ideworkspace.find_workspaces = _ORIG_FIND_WS      # 用真实实现
    try:
        got = ideworkspace.find_workspaces(appdata)
        check(set(got) == {w1, w2}, "只挑 PyCharm*/workspace/*.xml", str(got))
        check(ideworkspace.find_workspaces(appdata / "nope") == [], "没有配置目录时返回空")
    finally:
        ideworkspace.find_workspaces = prev

    # 按 ProjectId 精确匹配：另一个项目的工作区文件就算提到旧路径也不碰
    old = work / "oldproj"
    new = work / "newproj"
    old.mkdir(parents=True)
    root = work / "proj"
    (root / ".idea").mkdir(parents=True)
    (root / ".idea" / "workspace.xml").write_text(
        '<project version="4">\n  <component name="ProjectId" id="PIDAAA" />\n</project>\n',
        encoding="utf-8",
    )
    check(ideworkspace.project_id(root) == "PIDAAA", "能从 .idea/workspace.xml 读出 ProjectId")
    check(ideworkspace.project_id(work / "nope") is None, "没有 .idea 时返回 None")

    (new / ".idea").mkdir(parents=True)
    (new / ".idea" / "workspace.xml").write_text(
        '<project version="4">\n  <component name="ProjectId" id="PIDAAA" />\n</project>\n',
        encoding="utf-8",
    )

    w1.write_text(simple_ws_xml([("本地", str(old))]), encoding="utf-8")
    w2.write_text(simple_ws_xml([("本地", str(old))]), encoding="utf-8")
    ideworkspace.find_workspaces = _ORIG_FIND_WS
    try:
        rep = ideworkspace.sync_workspace(old, new, appdata=appdata,
                                          running_check=lambda: False)
    finally:
        ideworkspace.find_workspaces = lambda *_a, **_k: []
    check(rep.applied and rep.files == [str(w1)], "只同步 ProjectId 对上的那个文件", str(rep.files))
    check("newproj" in w1.read_text(encoding="utf-8"), "对应的文件已改")
    check(str(old) in w2.read_text(encoding="utf-8"), "别的项目的工作区文件原样不动")


def test_execute_rename() -> None:
    print("\n[4] 改名流程自动同步（execute）")
    work = LAB / "flow"
    old = work / "oldflow"
    new = work / "newflow"
    shutil.rmtree(work, ignore_errors=True)
    make_project(old)
    add_pid(old, "PIDFLOW0001")
    my_ws = work / "PIDFLOW0001.xml"
    other_ws = work / "PIDOTHER0002.xml"
    my_ws.write_text(
        simple_ws_xml([("本地", str(work)), ("旧根", str(old))],
                      extra=f'<recent path="{old}\\main.py" />'),
        encoding="utf-8",
    )
    other_ws.write_text(simple_ws_xml([("别的", str(old))]), encoding="utf-8")
    other_before = other_ws.read_bytes()

    prev = ideworkspace.find_workspaces
    ideworkspace.find_workspaces = lambda *_a, **_k: [my_ws, other_ws]
    try:
        opts = project.Options(new_name=new.name)
        plan = project.build_plan(old, new.name, opts)
        logs: list[str] = []
        res = project.execute(plan, opts, logs.append)
    finally:
        ideworkspace.find_workspaces = prev

    check(res.ok and new.is_dir(), "改名成功", "; ".join(res.fatal))
    check(res.ide_ws is not None and res.ide_ws.tab_count == 1 and res.ide_ws.path_count >= 2,
          "同步了 1 个终端标签和旧的路径记录", str(res.ide_ws))
    check(any("终端记忆" in m for m in logs), "日志里有终端记忆的记录")
    text = my_ws.read_text(encoding="utf-8")
    check("oldflow" not in text and "newflow" in text, "工作区记忆里旧路径都换成新路径")
    check(f'workingDirectory="{new}"' in text, "回退到父目录的终端标签归位到新根")
    check(other_ws.read_bytes() == other_before, "不是这个项目的工作区文件不动")
    xml.dom.minidom.parse(str(my_ws))
    print("  [OK] 改完的 XML 结构合法")


def test_flag_off() -> None:
    print("\n[5] Options.fix_ide_ws=False 时不碰工作区记忆")
    work = LAB / "flag"
    old = work / "oldflag"
    new = work / "newflag"
    shutil.rmtree(work, ignore_errors=True)
    make_project(old)
    add_pid(old, "PIDFLAG0001")
    my_ws = work / "PIDFLAG0001.xml"
    my_ws.write_text(simple_ws_xml([("本地", str(old))]), encoding="utf-8")
    before = my_ws.read_bytes()

    prev = ideworkspace.find_workspaces
    ideworkspace.find_workspaces = lambda *_a, **_k: [my_ws]
    try:
        opts = project.Options(new_name=new.name, fix_ide_ws=False)
        plan = project.build_plan(old, new.name, opts)
        res = project.execute(plan, opts, lambda _m: None)
    finally:
        ideworkspace.find_workspaces = prev

    check(res.ok, "改名仍然成功")
    check(res.ide_ws is None, "没有执行终端记忆同步")
    check(my_ws.read_bytes() == before, "工作区文件原样未动")


def test_repair_only() -> None:
    print("\n[6] 只修虚拟环境：venv 修好了，终端记忆也跟着补")
    work = LAB / "repair"
    old = work / "oldrep"
    new = work / "newrep"
    shutil.rmtree(work, ignore_errors=True)
    make_project(old)
    set_idea_sdk(old, str(old) + "\\.venv")
    add_pid(old, "PIDREP0001")
    my_ws = work / "PIDREP0001.xml"
    my_ws.write_text(
        simple_ws_xml([("回退", str(work)), ("旧根", str(old))]),
        encoding="utf-8",
    )
    os.rename(old, new)                       # 用户自己改了目录名

    prev = ideworkspace.find_workspaces
    ideworkspace.find_workspaces = lambda *_a, **_k: [my_ws]
    try:
        res = project.repair_only(new, project.Options(new_name=""), lambda _m: None)
    finally:
        ideworkspace.find_workspaces = prev

    check(res.ok, "修复成功", str([o.problems for o in res.venvs]))
    check(res.ide_ws is not None and res.ide_ws.tab_count >= 1 and res.ide_ws.path_count >= 1,
          "工作区记忆里的旧路径和跑偏的终端目录都补上了", str(res.ide_ws))
    text = my_ws.read_text(encoding="utf-8")
    check("oldrep" not in text and "newrep" in text, "旧路径换成新路径")
    check(f'workingDirectory="{new}"' in text, "终端标签归位到项目根")
    xml.dom.minidom.parse(str(my_ws))
    print("  [OK] 改完的 XML 结构合法")

    # (b) 最像用户那次的场景：venv、.idea 全没问题，只有终端上次停在父目录
    print("\n[7] 只修虚拟环境：只靠 ProjectId 也能把父目录里的终端标签拉回来")
    work2 = LAB / "repair2"
    root = work2 / "rootproj"
    shutil.rmtree(work2, ignore_errors=True)
    make_project(root)
    add_pid(root, "PIDREP0002")
    ws2 = work2 / "PIDREP0002.xml"
    ws2.write_text(simple_ws_xml([("本地", str(work2))]), encoding="utf-8")

    prev = ideworkspace.find_workspaces
    ideworkspace.find_workspaces = lambda *_a, **_k: [ws2]
    try:
        res2 = project.repair_only(root, project.Options(new_name=""), lambda _m: None)
    finally:
        ideworkspace.find_workspaces = prev
    check(res2.ok, "修复成功")
    check(res2.ide_ws is not None and res2.ide_ws.tab_count == 1,
          "终端标签从父目录归位（没有旧根线索也能修）", str(res2.ide_ws))
    check(f'workingDirectory="{root}"' in ws2.read_text(encoding="utf-8"),
          "workingDirectory 改成项目根")


def main() -> int:
    # 兜底：任何情况下都不碰真实用户的 PyCharm 配置
    global _ORIG_FIND_WS
    _ORIG_FIND_WS = ideworkspace.find_workspaces
    ideworkspace.find_workspaces = lambda *_a, **_k: []
    ideworkspace.pycharm_running = lambda: False
    ideglobal.find_tables = lambda *_a, **_k: []
    ideglobal.pycharm_running = lambda: False

    if LAB.exists():
        shutil.rmtree(LAB, ignore_errors=True)
    LAB.mkdir(parents=True)

    test_pure_sync()
    test_running_skip()
    test_find_and_pid()
    test_execute_rename()
    test_flag_off()
    test_repair_only()

    print("\n" + "=" * 56)
    print(f"通过 {len(PASSED)} 项，失败 {len(FAILED)} 项")
    for f in FAILED:
        print(f"  未通过：{f}")
    print(f"测试目录：{LAB}（可手动删）")
    return 0 if not FAILED else 1


if __name__ == "__main__":
    sys.exit(main())
