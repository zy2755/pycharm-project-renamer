#!/usr/bin/env python
"""命令行入口：方便批处理和自动化测试。

    python cli.py inspect  D:\\Projects\\某个项目
    python cli.py rename   D:\\Projects\\旧名字   新名字
    python cli.py repair   D:\\Projects\\已经被改坏的项目
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from rename_tool import batch, paths, project, venvfix  # noqa: E402


def _log(msg: str) -> None:
    print(msg, flush=True)


def cmd_inspect(args) -> int:
    root = Path(args.path).resolve()
    if not root.is_dir():
        print(f"目录不存在：{root}")
        return 2

    print(f"项目：{root}")
    idea = root / ".idea"
    print(f".idea：{'有' if idea.is_dir() else '没有'}")
    print(f"Git ：{'有' if (root / '.git').exists() else '没有'}")

    venvs = venvfix.detect(root)
    if not venvs:
        print("虚拟环境：没找到")
    for v in venvs:
        print(f"虚拟环境：{v.root}")
        print(f"  基础解释器：{v.base_python or '未知'}")
        print(f"  版本：{v.version or '未知'}")
        print(f"  系统包：{'是' if v.system_site else '否'}")
        eps = venvfix.entry_points(v)
        print(f"  入口程序 {len(eps)} 个：")
        for line in eps:
            print(f"    {line}")

        olds = venvfix.guess_old_roots(v, root)
        for old in olds:
            print(f"  ⚠ 它记录的旧项目路径：{old}")

        problems = venvfix.verify(v, olds[0] if olds else None)
        if problems:
            print("  ⚠ 自检问题：")
            for p in problems:
                print(f"    - {p}")
        else:
            print("  ✓ 自检通过")
    return 0


def cmd_rename(args) -> int:
    opts = project.Options(
        new_name=args.name,
        fix_idea=not args.no_idea,
        fix_venv=not args.no_venv,
        venv_mode=args.mode,
        clean_pyc=not args.keep_pycache,
        scan_others=not args.no_scan,
        fix_ide_sdk=not args.no_ide_sdk,
        fix_ide_ws=not args.no_ide_ws,
    )
    plan = project.build_plan(args.path, args.name, opts)

    print(f"原目录：{plan.old_root}")
    print(f"新目录：{plan.new_root}")
    for b in plan.blockers:
        print(f"✗ 无法进行：{b}")
    for w in plan.warnings:
        print(f"! 提醒：{w}")
    if plan.blockers:
        return 2

    if args.dry_run:
        print("\n[预演] 将要做的事：")
        print(f"  1. 目录改名 → {plan.new_name}")
        if opts.fix_idea and plan.idea:
            print("  2. 修复 .idea 里的路径与模块名")
            if opts.fix_ide_sdk:
                print("     并同步 PyCharm 全局解释器表（PyCharm 开着时会跳过）")
            if opts.fix_ide_ws:
                print("     并同步 PyCharm 终端记忆目录（PyCharm 开着时会跳过）")
        for v in plan.venvs:
            print(f"  3. 修复虚拟环境 {v.name}（{len(venvfix.entry_points(v))} 个入口程序）")
        return 0

    print()
    res = project.execute(plan, opts, _log)

    print()
    if res.fatal:
        print(f"[失败] {res.fatal}")
        return 1
    print(f"[{'成功' if res.ok else '部分完成'}] 目录已改名为 {plan.new_name}")
    for v in res.venvs:
        print(f"  虚拟环境 {v.venv.name}：{v.message}")
        for p in v.problems:
            print(f"    - {p}")
    if res.ide_sdk:
        if res.ide_sdk.skipped_running:
            print("  PyCharm 全局解释器表：PyCharm 正在运行，已跳过（关掉后再跑一次即可）")
        elif res.ide_sdk.sdk_count:
            print(f"  PyCharm 全局解释器表：已同步 {res.ide_sdk.sdk_count} 个 SDK 条目（原配置已备份）")
    if res.ide_ws:
        if res.ide_ws.skipped_running:
            print("  PyCharm 终端记忆：PyCharm 正在运行，已跳过（关掉后再跑一次即可）")
        elif res.ide_ws.tab_count or res.ide_ws.path_count:
            print(f"  PyCharm 终端记忆：已更新 {res.ide_ws.tab_count} 个终端标签目录、"
                  f"{res.ide_ws.path_count} 处旧路径（原状态已备份）")
    if res.scan_hits:
        print(f"  另有 {len(res.scan_hits)} 个文件还提到旧路径（未修改）：")
        for rel, n in res.scan_hits[:20]:
            print(f"    {rel}  ({n} 处)")
        if len(res.scan_hits) > 20:
            print(f"    …还有 {len(res.scan_hits) - 20} 个")
    return 0 if res.ok else 1


def cmd_repair(args) -> int:
    opts = project.Options(new_name="", clean_pyc=not args.keep_pycache,
                           fix_ide_sdk=not args.no_ide_sdk,
                           fix_ide_ws=not args.no_ide_ws)
    res = project.repair_only(args.path, opts, _log)
    if res.fatal:
        print(f"[失败] {res.fatal}")
        return 1
    if res.ide_sdk and res.ide_sdk.sdk_count:
        print(f"PyCharm 全局解释器表：已同步 {res.ide_sdk.sdk_count} 个 SDK 条目（原配置已备份）")
    if res.ide_ws and (res.ide_ws.tab_count or res.ide_ws.path_count):
        print(f"PyCharm 终端记忆：已更新 {res.ide_ws.tab_count} 个终端标签目录、"
              f"{res.ide_ws.path_count} 处旧路径（原状态已备份）")
    return 0 if res.ok else 1


def cmd_batch(args) -> int:
    items: list[batch.Item] = []
    rule = dict(prefix=args.prefix, suffix=args.suffix,
                find=args.find, replace=args.replace)

    for raw in args.targets:
        raw = raw.strip().strip('"').strip("'")
        if "=" in raw:                       # 目录=新名字
            path_s, name = raw.split("=", 1)
            items.append(batch.Item(Path(os.path.abspath(path_s.strip())), name.strip()))
            continue

        p = Path(os.path.abspath(raw))
        if not p.is_dir():
            print(f"✗ 目录不存在：{p}")
            return 2
        kids = batch.find_children(p)
        if kids:
            print(f"{p} 下面找到 {len(kids)} 个项目")
            for k in kids:
                items.append(batch.Item(k, batch.apply_rule(k.name, **rule)))
        else:
            items.append(batch.Item(p, batch.apply_rule(p.name, **rule)))

    if not items:
        print("没有要处理的项目")
        return 2

    problems = batch.check_items(items)
    print(f"\n共 {len(items)} 个：")
    for i, it in enumerate(items):
        mark = "✗" if i in problems else "·"
        print(f"  {mark} {it.path}  →  {it.new_name or '（空）'}")
        if i in problems:
            print(f"      {problems[i]}")

    ready = len(items) - len(problems)
    if not ready:
        print("\n没有可以改的，退出。")
        return 2
    if args.dry_run:
        print(f"\n[预演] {ready} 个会改，{len(problems)} 个会跳过")
        return 0

    opts = dict(
        fix_idea=not args.no_idea,
        fix_venv=not args.no_venv,
        venv_mode=args.mode,
        clean_pyc=not args.keep_pycache,
        scan_others=not args.no_scan,
        fix_ide_sdk=not args.no_ide_sdk,
        fix_ide_ws=not args.no_ide_ws,
    )
    print()
    rep = batch.run_batch(
        items,
        lambda name: project.Options(new_name=name, **opts),
        _log,
        stop_on_error=args.stop_on_error,
    )
    print()
    print(batch.summarize(rep, limit=50))
    return 0 if rep.ok else 1


def main() -> int:
    ap = argparse.ArgumentParser(
        prog="rename-helper",
        description="PyCharm 项目改名小助手（命令行版）",
    )
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_ins = sub.add_parser("inspect", help="看看项目里有什么、venv 健不健康")
    p_ins.add_argument("path")
    p_ins.set_defaults(func=cmd_inspect)

    p_ren = sub.add_parser("rename", help="改项目目录名并修好虚拟环境")
    p_ren.add_argument("path")
    p_ren.add_argument("name")
    p_ren.add_argument("--dry-run", action="store_true", help="只看计划，不动手")
    p_ren.add_argument("--mode", default="auto", choices=["auto", "repair", "rebuild"])
    p_ren.add_argument("--no-idea", action="store_true", help="不碰 .idea")
    p_ren.add_argument("--no-venv", action="store_true", help="不碰虚拟环境")
    p_ren.add_argument("--no-scan", action="store_true", help="不扫描其它文件")
    p_ren.add_argument("--no-ide-sdk", action="store_true",
                       help="不同步 PyCharm 全局解释器表（jdk.table.xml）")
    p_ren.add_argument("--no-ide-ws", action="store_true",
                       help="不同步 PyCharm 终端记忆目录（workspace/<ProjectId>.xml）")
    p_ren.add_argument("--keep-pycache", action="store_true", help="保留 __pycache__")
    p_ren.set_defaults(func=cmd_rename)

    p_bat = sub.add_parser(
        "batch", help="批量改名：写 目录=新名字，或给个父文件夹自动扫子项目")
    p_bat.add_argument("targets", nargs="+", help="目录，或 目录=新名字")
    p_bat.add_argument("--prefix", default="", help="给原名加前缀")
    p_bat.add_argument("--suffix", default="", help="给原名加后缀")
    p_bat.add_argument("--find", default="", help="原名里要被替换的片段")
    p_bat.add_argument("--replace", default="", help="替换成什么")
    p_bat.add_argument("--dry-run", action="store_true", help="只看计划，不动手")
    p_bat.add_argument("--stop-on-error", action="store_true", help="某项失败就停")
    p_bat.add_argument("--mode", default="auto", choices=["auto", "repair", "rebuild"])
    p_bat.add_argument("--no-idea", action="store_true")
    p_bat.add_argument("--no-venv", action="store_true")
    p_bat.add_argument("--no-scan", action="store_true")
    p_bat.add_argument("--no-ide-sdk", action="store_true",
                       help="不同步 PyCharm 全局解释器表")
    p_bat.add_argument("--no-ide-ws", action="store_true",
                       help="不同步 PyCharm 终端记忆目录")
    p_bat.add_argument("--keep-pycache", action="store_true")
    p_bat.set_defaults(func=cmd_batch)

    p_rep = sub.add_parser("repair", help="只修虚拟环境（救回已改坏的项目）")
    p_rep.add_argument("path")
    p_rep.add_argument("--keep-pycache", action="store_true")
    p_rep.add_argument("--no-ide-sdk", action="store_true",
                       help="不同步 PyCharm 全局解释器表")
    p_rep.add_argument("--no-ide-ws", action="store_true",
                       help="不同步 PyCharm 终端记忆目录")
    p_rep.set_defaults(func=cmd_repair)

    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
