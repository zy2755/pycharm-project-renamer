"""造一个仿真 PyCharm 项目，用来端到端测试。"""

import pathlib
import sys

root = pathlib.Path(sys.argv[1]).resolve()
name = root.name
root.mkdir(parents=True, exist_ok=True)
idea = root / ".idea"
idea.mkdir(parents=True, exist_ok=True)

(idea / ".name").write_text(name, encoding="utf-8")

(idea / "modules.xml").write_text(
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<project version="4">\n'
    '  <component name="ProjectModuleManager">\n'
    "    <modules>\n"
    f'      <module fileurl="file://$PROJECT_DIR$/.idea/{name}.iml" '
    f'filepath="$PROJECT_DIR$/.idea/{name}.iml" />\n'
    "    </modules>\n"
    "  </component>\n"
    "</project>\n",
    encoding="utf-8",
)

(idea / f"{name}.iml").write_text(
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<module type="PYTHON_MODULE" version="4">\n'
    '  <component name="NewModuleRootManager">\n'
    '    <content url="file://$MODULE_DIR$">\n'
    '      <sourceFolder url="file://$MODULE_DIR$" isTestSource="false" />\n'
    '      <excludeFolder url="file://$MODULE_DIR$/.venv" />\n'
    "    </content>\n"
    f'    <orderEntry type="jdk" jdkName="Python 3.13 ({name})" jdkType="Python SDK" />\n'
    '    <orderEntry type="sourceFolder" forTests="false" />\n'
    "  </component>\n"
    "</module>\n",
    encoding="utf-8",
)

(idea / "misc.xml").write_text(
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<project version="4">\n'
    f'  <component name="ProjectRootManager" version="2" '
    f'project-jdk-name="Python 3.13 ({name})" project-jdk-type="Python SDK" />\n'
    "</project>\n",
    encoding="utf-8",
)

(idea / "workspace.xml").write_text(
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<project version="4">\n'
    '  <component name="RunManager">\n'
    '    <configuration name="main" type="PythonConfigurationType" factoryName="Python">\n'
    '      <option name="INTERPRETER_OPTIONS" value="" />\n'
    f'      <option name="SDK_HOME" value="{root}\\.venv\\Scripts\\python.exe" />\n'
    '      <option name="WORKING_DIRECTORY" value="$PROJECT_DIR$" />\n'
    '      <option name="SCRIPT_NAME" value="$PROJECT_DIR$/main.py" />\n'
    "    </configuration>\n"
    "  </component>\n"
    "</project>\n",
    encoding="utf-8",
)

(root / "main.py").write_text("print('hello from project')\n", encoding="utf-8")
(root / "requirements.txt").write_text("", encoding="utf-8")

# 一个故意写死旧路径的配置文件，用来测试"扫描报告"
(root / "config.ini").write_text(
    "[paths]\nvenv = " + str(root / ".venv") + "\\n",
    encoding="utf-8",
)

print("lab created:", root)
