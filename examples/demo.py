#!/usr/bin/env python
"""生成两个演示仓库，各跑一遍 repo-preflight。

GIF 里的每一行都是下面这两次真实运行的输出，没有手写结果。
仓库根目录直接跑：python examples/demo.py
"""

import base64
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
DEMO = os.path.join(ROOT, "demo")
BS = chr(92)

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk"
    "YPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
)

README = """# demo-tool

> 一句话说明这个工具做什么，谁在什么场景下用。

![截图](docs/missing.png)

## 快速事实

| 项 | 内容 |
|---|---|
| 平台 | 全平台 |

## 快速开始

```bash
demo-tool run .
```
"""

LICENSE_TEXT = "MIT License\n\n" + ("Permission is hereby granted, free of charge. " * 40)

AGENTS = """# AGENTS.md

## 验证改动的命令

```bash
python -m unittest
```
"""

CHANGELOG = "# 更新日志\n\n## [0.1.0] - 2026-11-30\n\n- 首个版本\n"


def write(root, rel, content, newline="\n"):
    path = os.path.join(root, rel.replace("/", os.sep))
    parent = os.path.dirname(path)
    if parent and not os.path.isdir(parent):
        os.makedirs(parent)
    data = content.encode("utf-8") if isinstance(content, str) else content
    if newline != "\n":
        data = data.replace(b"\n", newline.encode("utf-8"))
    with open(path, "wb") as fh:
        fh.write(data)


def build():
    if os.path.isdir(DEMO):
        shutil.rmtree(DEMO)
    broken = os.path.join(DEMO, "broken")
    clean = os.path.join(DEMO, "clean")

    # ---- 坏的：四类真问题 ----
    write(broken, "README.md", README)
    write(broken, "AGENTS.md", AGENTS)
    write(broken, "CHANGELOG.md", CHANGELOG)
    write(broken, ".gitignore", "__pycache__/\n")
    write(broken, ".gitattributes", "*.ps1 text eol=crlf\n*.vbs text eol=crlf\n")
    # 作者本机路径 + 一个忘记删的令牌（用 chr(92) 拼，免得演示脚本自己变成泄露源）
    write(broken, "src/copy.py",
          "SOURCE = " + repr("C:" + BS + "Users" + BS + "alice" + BS + "Desktop") + "\n"
          'TOKEN = "' + "ghp" + "_" + "A" * 36 + '"\n')
    # 双击会打不开的 LF 脚本
    write(broken, "deploy.vbs", "Set fso = CreateObject()\nWScript.Echo 1\n")

    # ---- 干净的：同样的检查，全过 ----
    write(clean, "README.md", README.replace("docs/missing.png", "docs/shot.png"))
    write(clean, "LICENSE", LICENSE_TEXT)
    write(clean, "AGENTS.md", AGENTS)
    write(clean, "CHANGELOG.md", CHANGELOG)
    write(clean, ".gitignore", "__pycache__/\n*.pyc\n")
    write(clean, ".gitattributes", "*.ps1 text eol=crlf\n*.vbs text eol=crlf\n")
    write(clean, "docs/shot.png", PNG)
    write(clean, "deploy.vbs", "Set fso = CreateObject()\nWScript.Echo 1\n", newline="\r\n")
    write(clean, "src/copy.py", "SOURCE = 'project-relative/path'\n")


def run(rel, extra=()):
    cmd = [sys.executable, "-m", "repo_preflight", "demo/" + rel, "--quiet"] + list(extra)
    env = dict(os.environ)
    env["PYTHONPATH"] = SRC + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    print("$ python " + " ".join(cmd[1:]), flush=True)
    proc = subprocess.run(cmd, cwd=ROOT, env=env)
    return proc.returncode


def main():
    build()
    codes = [run("broken"), run("clean")]
    if codes != [1, 0]:
        print("演示前提不成立：期望退出码 [1, 0]，实际 %s" % codes, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())