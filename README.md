# PyCharm 项目改名小助手

> 改项目文件夹的名字（一个或一批），然后把所有会被改坏的东西顺手修好 —— 一键完成。

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](#环境要求)
[![Platform](https://img.shields.io/badge/Platform-Windows%2010%20%7C%2011-0078D4?logo=windows&logoColor=white)](#环境要求)
[![License](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Dependencies](https://img.shields.io/badge/Dependencies-无（仅标准库）-brightgreen.svg)](#环境要求)

```
双击  PyCharm改名小助手.pyw
```

**它做的事**：改目录名 → 修 `.venv` 里硬编码的绝对路径 → 修 `.idea` 配置 → 同步 PyCharm 配置（全局解释器表 + 终端记忆目录）→ 跑一次真命令自检。
**它不做的事**：不重装依赖、不联网、不碰你其它项目的配置。

---

## 环境要求

- **Windows 10 / 11**
- **Python 3.10+**（实测 3.10 / 3.13 / 3.14 三个版本全部测试通过）
- **不需要装任何第三方包** —— 全程只用标准库（`tkinter` 也是 Python 官方安装包自带的）

```bash
git clone https://github.com/zy2755/pycharm-project-renamer.git
cd pycharm-project-renamer
python cli.py inspect "D:\Projects\某个项目"     # 不用装依赖，直接跑
```

---

## 它解决什么问题

在 PyCharm 里给项目改个名，本来是很正常的事。但 Windows 上的虚拟环境会把**绝对路径**硬编码进一堆文件里：

```
D:\Projects\旧名字\.venv\Scripts\pip.exe
                                 └── 文件末尾藏着 "#!D:\Projects\旧名字\.venv\Scripts\python.exe"
```

文件夹一改名，这行 shebang 就指向了不存在的路径。于是：

```
> pip install requests
Fatal error in launcher: Unable to create process using 'D:\Projects\旧名字\...'
```

网上流传的解法是"删掉 .venv 重新建，再重装依赖" —— 项目依赖多的时候，这一套要十几分钟，还容易装错版本。

**但其实根本不需要。** 实测发现：改名后 `.venv\python.exe` 和 `pyvenv.cfg` 都还活得好好的（`python -m pip` 照样能跑），坏掉的只是 `Scripts` 下那些 `.exe` 里硬编码的一行路径。把这行改掉，环境立刻复活，依赖一个都不用重装。

这个工具就是把"改目录名 → 修 .exe → 修 .idea → 验证"这一套串起来，**1 秒左右**跑完。

---

## 怎么用

### 图形界面（推荐）

双击 `PyCharm改名小助手.pyw`。

![界面](docs/界面.png)

1. 点「浏览…」选项目目录，或者**直接把文件夹从资源管理器拖进窗口**
2. 「新名称」会自动填上当前名字，改成你要的
3. 看一眼检测结果（会告诉你找到几个虚拟环境、几个入口程序）
4. 点「开始改名」

拖拽是直接调 Windows 自带的 `WM_DROPFILES` 实现的，没有引入 `tkinterdnd2` 之类的第三方库（保持零依赖）。拖单个文件夹就填进当前页；一次拖进来多个，会自动切到「批量改名」页。

改名前**请先关掉 PyCharm**，否则目录被占用会改不动（工具会提示你）。

如果双击没反应，说明你的 Python 没装 tkinter —— 改双击 `启动.bat`，它会自动找一个能用的 Python。

### 命令行

```bash
# 看看一个项目里有什么、虚拟环境健不健康
python cli.py inspect "D:\Projects\某个项目"

# 改名前先预演，确认要做什么（不动手）
python cli.py rename "D:\Projects\旧名字" 新名字 --dry-run

# 真的改名
python cli.py rename "D:\Projects\旧名字" 新名字

# 批量：一个文件夹下所有项目统一加前缀（先看计划）
python cli.py batch "D:\Projects" --prefix "2026_" --dry-run

# 批量：一个个点名，写 目录=新名字
python cli.py batch "D:\Projects\甲=新甲" "D:\Projects\乙=新乙"

# 批量：把名字里的 old 换成 new
python cli.py batch "D:\Projects" --find old --replace new

# 只修虚拟环境，不改名
python cli.py repair "D:\Projects\已经被改坏的项目"
```

命令行带多个目录启动界面时，会自动进「批量改名」页。

```bash
pythonw PyCharm改名小助手.pyw "D:\Projects\甲" "D:\Projects\乙"
```

---

## 第二个标签页：批量改名

一堆项目要统一收拾的时候用它。比如所有项目都加个前缀、或者把名字里某段词一起换掉。

![批量页](docs/批量界面.png)

1. 点「添加项目…」一个个加，或者点「**加整个文件夹…**」—— 它会自动认出这个文件夹下面哪些是项目（看 `.idea`、`.venv`、`*.py` 这些痕迹），不是一个项目的文件夹会被跳过。也可以**直接把多个文件夹一起拖进窗口**（拖进一个装着项目的父目录，会自动展开成里面的子项目）
2. 填「命名规则」：前缀 / 后缀 / 把…换成，然后点「应用到全部」或「只应用选中」
3. 也可以直接**双击表格里「新名称」那一格**单改某一个
4. 点「开始批量改名」

几个细节是特意做的：

- **规则基于「原目录名」算**，所以连点两次「应用到全部」不会变成 `A_A_项目`。
- 表格里的「状态」列会**边填边校验**：名字非法、目标已存在、两个项目改成同一个名字、某个项目套在另一个要改名的项目里面 —— 都会当场标红说清楚，不用等跑到一半才发现。
- **一项失败不影响其它项**。想稳一点可以勾「某一项失败就停下」。
- 改名成功后表格里的路径会**同步更新成新路径**，所以不会出现"再点一次全是目录不存在"。

---

## 第三个标签页：救回已经被改坏的项目

如果你**之前已经手动改过名**（在资源管理器里 F2 那种），虚拟环境现在是坏的 —— 用这个。

有个小魔法：**旧路径不用你告诉它**。`pip.exe` 里的 shebang 自己记着"我原本在 `D:\xxx\旧名字`"，工具读出来，改成当前路径就行。

所以这条路是纯修复：不重装依赖，也不动别的项目的配置；如果 PyCharm 的全局配置（解释器表 / 终端记忆目录）还指着旧路径，也会一并同步。

**经历过多次改名 / 搬家也没问题**：一个 `.venv` 可能同时存在好几段历史路径 —— 早期装的包记早期路径，后来装的包记后来的路径（比如 `pip` 装的那批和后来 `PyInstaller` 装的那批就不是同一批）。工具会从**每一个** exe 自己的 shebang 读路径，逐个归位到当前解释器，文本文件里的各路旧路径也会一并替换。

---

## 它到底改了哪些东西

| 位置 | 改什么 | 不改会怎样 |
|---|---|---|
| `Scripts/*.exe` | 末尾 shebang 里的解释器路径 | `pip`、`pytest`、`django-admin` 等命令全部报 Fatal error |
| `Scripts/activate*` | `VIRTUAL_ENV` 里的路径 | `activate` 之后提示符指向不存在的目录 |
| `pyvenv.cfg` | `command` 行里的历史记录 | 只是不好看，不影响功能 |
| `Lib/site-packages/*.pth`<br>`*.egg-link`、`direct_url.json` | `pip install -e .` 写下的项目路径 | 可编辑安装的包 import 失败 |
| `.idea/.name` | 项目名 | PyCharm 里项目名对不上 |
| `.idea/modules.xml`<br>`旧名.iml` | 模块文件和它的引用 | 打开后模块丢失、代码不成"项目" |
| `.idea/workspace.xml` | 运行配置里的 `SDK_HOME` 等绝对路径 | 运行配置全红，跑不起来 |
| PyCharm 全局配置<br>`%APPDATA%\JetBrains\PyCharm*\options\jdk.table.xml` | 指向旧项目路径的 SDK 条目（`name`、`homePath`、`site-packages`、`additional`） | PyCharm 运行报 `Cannot run program "旧路径\.venv\Scripts\python.exe"` |
| PyCharm 工作区记忆<br>`%APPDATA%\JetBrains\PyCharm*\workspace\<ProjectId>.xml` | 指向旧项目路径的记录；终端标签上次停在哪（`TerminalSessionPersistedTab` 的 `workingDirectory`） | 终端开在旧项目的父目录（如 `PS D:\Projects>`），PyCharm 找不到对应解释器于是不激活 venv，提示符没有 `(.venv)` |
| 项目内 `__pycache__` | 直接删掉 | 报错时的 traceback 会显示旧路径，看着迷惑 |

**故意不改的**：

- 解释器的**自定义显示名**（如 `Python 3.13 (旧名字)`）：如果 SDK 名本身就是旧路径（PyCharm 的默认做法，如 `D:\Projects\旧名字\.venv`），同步解释器表时会一并改成新路径；如果名字是自定义的，工具只在日志里提示你，要改在 PyCharm 里改。
- 你自己配置文件里写死的路径（比如 `config.ini` 里的 `venv = D:\...`）。工具会扫出来**列给你看**，但不会擅自改 —— 那种改法很容易改错。

> 同步全局解释器表之前会自动把原文件备份成 `jdk.table.xml.bak-时间戳`；同步终端记忆之前会备份成 `<ProjectId>.xml.bak-时间戳`。PyCharm 开着的时候这两步都会跳过（它退出时会覆盖配置），关掉后用「只修虚拟环境」再点一次就能补上。家里还有其他项目的 SDK 条目和工作区文件，一个字都不会动。
>
> 终端标签只会在「目录落在旧项目里」「是旧项目的上级目录（也就是旧目录没了之后被 Windows 退回去的那个）」「已经不存在」这三种情况下归位到项目根；你自己 `cd` 到别的现存目录的标签不动。

---

## 原理：为什么改 shebang 不用重装

pip 生成的 `.exe` 长得像这样：

```
[PE 可执行文件本体][#!D:\旧路径\.venv\Scripts\python.exe\n][一个 zip，里面装着 __main__.py]
```

前段是个通用启动器，运行时它会读自己尾部的 `#!` 行，拿到解释器路径，再去执行后面 zip 里的 `__main__.py`。

所以修复只是：**把这行 `#!...` 换成新路径**。zip 里的偏移量都是相对 zip 自己起点算的，shebang 变长变短都不影响 —— 实测新旧路径长度差 34 个字符、路径全是中文，替换后 `pip --version` 立刻正常。

有个坑值得单独说：**shebang 的行尾不是只有一种**。

```
distlib 0.3.7+ / Python 3.11+   →  #!D:\...\python.exe\n
distlib 老版本 / Python 3.10-   →  #!D:\...\python.exe\n\r\n   ← 后面多一个空行
```

只认单个 `\n` 的解析器（我第一版就是）在 Python 3.10 及更早建的虚拟环境上会**全部认不出来**，表现为"这个项目没有可修的入口点"，然后悄悄什么都不做。现在两种行尾都会剥掉，并且**原样保留**原来的行尾风格，不改变文件格式。

代码里对应的就是 `rename_tool/venvfix.py` 的 `read_exe_shebang()` / `write_exe_shebang()`。

---

## 文件结构

```
PyCharm改名小助手.pyw   双击入口
启动.bat                找不到 tkinter 时的兜底启动
cli.py                  命令行
rename_tool/
  paths.py              路径的多写法 × 多编码替换（这一层最容易漏）
  venvfix.py            虚拟环境探测 / 修复 / 验证 / 重建
  idefix.py             .idea 配置修复
  ideglobal.py          同步 PyCharm 全局解释器表（jdk.table.xml）
  ideworkspace.py       同步 PyCharm 工作区记忆（workspace/<ProjectId>.xml 终端目录等）
  project.py            改名总流程、预检、回滚
  batch.py              批量：扫项目、命名规则、逐项执行
  dnd.py                Windows 拖放（DragAcceptFiles + WM_DROPFILES，零依赖）
  gui.py                图形界面（Win11 云母深色主题）
  ui_widgets.py         自绘控件库：抗锯齿引擎 + 圆角卡片/自动换行容器/导航栏/按钮/分段/开关/指标卡/徽标/滚动条
tests/
  e2e.py                端到端测试（造真项目、真 venv 来跑）
  e2e_batch.py          批量模式的端到端测试
  e2e_drop.py           拖拽测试：真发 WM_DROPFILES 消息 + 界面路由断言
  e2e_ideglobal.py      全局解释器表同步的端到端测试
  e2e_ideworkspace.py   终端记忆目录同步的端到端测试
  make_lab.py           造仿真 PyCharm 项目
  gui_smoke.py          界面冒烟测试
  gui_batch_smoke.py    批量界面冒烟（真的点一次「开始」）
  ui_flow.py            三页完整交互流程测试（真点击/双击/滚轮/拖拽 + 断言）
  ui_smooth.py          动效流畅度探针（补间帧间隔断言 + 开关 6 倍放大裁切）
  ui_shot.py            三页界面截图（造假项目逐页截）
  screenshot.py         截图小工具（GDI，无第三方依赖）
```

跑测试：

```bash
python tests/e2e.py
python tests/e2e_batch.py
python tests/e2e_drop.py    # 拖拽（会短暂建一个隐藏窗口）
python tests/e2e_ideglobal.py   # 全局解释器表同步
python tests/e2e_ideworkspace.py   # 终端记忆目录同步
python tests/ui_flow.py     # 三页交互流程（造真 venv，约一分钟）
python tests/ui_smooth.py   # 切页/开关动效帧率与抗锯齿检查
```

---

## 需要注意

- **先关 PyCharm**。它开着的时候目录被锁，改名会失败（提示"有程序正在占用"）；全局解释器表和终端记忆目录也会跳过（关掉后用「只修虚拟环境」补一次即可）。
- **别把工具放在要改名的项目里面**。工具会检测并拒绝，避免把自己连根拔起。
- **路径别太长**。改名后如果最长路径超过 258 字符，会提前警告（Windows 的 260 限制）。
- **跨盘移动不在范围内**。这是"改名"，不是"搬移"。
- **批量先看状态列**。标红的那几行会跳过，不会拦住其它项目；想先空跑一遍就用 `--dry-run`。
- 如果日志里说"修完自检还是没过"，选「直接重建」模式 —— 那需要联网重装依赖，是真正的兜底方案。

---

## 兼容性说明

- **Windows 10 / 11**，实测在 Windows 11 家庭中文版 + Python 3.10 / 3.13 / 3.14 下通过全部测试（35 + 34 + 16 + 32 + 39 项断言）。
- **界面在 Tk 8.6 和 Tk 9 下都能正常渲染**：自绘抗锯齿控件在 Tk 9 用 `#rrggbbaa` 透明色，在 Tk 8.6（Python 3.13 及更早自带）会退回「与画布底色预混合」的写法，视觉一致。
- **半粗体文字统一用 `Microsoft YaHei UI` + bold**：Tk 里 Segoe 的半粗体族遇到中文会被 GDI 回落到宋体（衬线），只有自带中文字形的族才稳。
- **文件拖拽、全局解释器表 / 终端记忆同步仅 Windows 可用**（非 Windows 上自动跳过，其余功能不受影响）。
- **不用虚拟环境的项目**照样能改名（只改目录 + `.idea`）。
- **多个虚拟环境**（比如 `.venv` 和 `venv` 并存）会逐个处理。
- **跨盘移动**不在范围内 —— 这是改名，不是搬移。
- Linux / macOS 上虚拟环境不写绝对路径，用不上这个工具（代码里有平台判断，但没做跨平台测试）。

核心思路（改 exe 尾部的 shebang）来自 CPython 的 `PC/launcher.c` 与 `pip` 生成入口点的方式，不依赖任何未公开格式。

---

## 参考与致谢

- 入口点 `.exe` 的结构：CPython 源码 `PC/launcher.c`、`pip/_vendor/distlib/scripts.py`
- 触发问题的现象：`Fatal error in launcher: Unable to create process using '...'`
- 这个工具的思路来源：给项目改名时被这个问题坑过一次，然后发现"其实不用重装依赖"

## 许可

[MIT](LICENSE) —— 随便用、随便改，出问题我不背锅（但欢迎提 issue）。

