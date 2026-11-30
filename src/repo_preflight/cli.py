"""命令行入口：跑检查、排版、给退出码。"""

import argparse
import json
import os
import sys

from . import __version__
from .checks import Context, run_all

OK, WARN, ERROR = "ok", "warn", "error"

COLORS = {
    "ok": "\x1b[90m",
    "warn": "\x1b[33m",
    "error": "\x1b[31m",
    "head": "\x1b[36m",
    "dim": "\x1b[90m",
    "reset": "\x1b[0m",
}
LABEL = {"ok": "[ ok ]", "warn": "[warn]", "error": "[FAIL]"}


def build_parser():
    ap = argparse.ArgumentParser(
        prog="repo-preflight",
        description="发布前自检：一条命令查出会让陌生人装不起来的坑。",
    )
    ap.add_argument("path", nargs="?", default=".", help="仓库路径，默认当前目录")
    ap.add_argument("--release", action="store_true", help="发版模式：更严（缺演示图直接算阻断）")
    ap.add_argument("--json", action="store_true", help="输出 JSON，给 CI/脚本用")
    ap.add_argument("-q", "--quiet", action="store_true", help="只显示 warn / error")
    ap.add_argument("--deny", action="append", default=[], metavar="TEXT",
                    help="额外敏感词（可多次），命中也算阻断：--deny 张三")
    ap.add_argument("--exclude", action="append", default=[], metavar="GLOB",
                    help="跳过路径（可多次）：--exclude docs/archive/*")
    ap.add_argument("--max-mb", type=float, default=5.0, metavar="N",
                    help="单文件超过多少 MB 提醒入库，默认 5")
    ap.add_argument("--no-color", action="store_true", help="关掉颜色")
    ap.add_argument("--version", action="version", version="repo-preflight " + __version__)
    return ap


def _use_color(args):
    if args.no_color or os.environ.get("NO_COLOR"):
        return False
    return sys.stdout.isatty()


def _paint(text, color, enabled):
    if not enabled or not color:
        return text
    return color + text + COLORS["reset"]


def _display_root(ctx):
    """能在当前目录下显示成相对路径就显示相对路径，短一点，也不泄露盘符。"""
    try:
        rel = os.path.relpath(ctx.root)
    except ValueError:
        return ctx.root
    if rel.startswith(".."):
        return ctx.root
    return rel.replace(os.sep, "/")


def render(findings, ctx, release, quiet, color):
    counts = {OK: 0, WARN: 0, ERROR: 0}
    lines = []
    mode = "发版模式（--release）" if release else "普通模式"
    lines.append(_paint("repo-preflight %s  ·  %s" % (__version__, _display_root(ctx)),
                        COLORS["head"], color))
    if not quiet:
        lines.append(_paint(mode + "  ·  %d 个文件" % len(ctx.files)
                            + ("" if ctx.tracked else "（不是 git 仓库，扫全部文件）"),
                            COLORS["dim"], color))
    lines.append("-" * 72)
    for f in findings:
        counts[f.level] += 1
        if quiet and f.level == OK:
            continue
        lines.append("  " + _paint(LABEL[f.level], COLORS[f.level], color)
                     + " " + f.title + "  " + f.message)
        for det in f.details:
            lines.append("         " + _paint("- " + det, COLORS["dim"], color))
    lines.append("-" * 72)
    summary = "通过 %d / 提醒 %d / 阻断 %d" % (counts[OK], counts[WARN], counts[ERROR])
    if quiet:
        if counts[ERROR]:
            lines.append(summary + "  →  %d 个阻断项，先修再发" % counts[ERROR])
        else:
            lines.append(summary + "  →  干净，发版前用 --release 再跑一次")
        return "\n".join(lines), counts
    lines.append(summary)
    if counts[ERROR]:
        lines.append(_paint("结论：%d 个阻断项，先修再发。修完再跑一次。" % counts[ERROR],
                            COLORS["error"], color))
    else:
        hint = "结论：干净，可以推。"
        if not release:
            hint += "发版前加 --release 再跑一次。"
        lines.append(_paint(hint, COLORS["ok"], color))
    return "\n".join(lines), counts


def _force_utf8():
    """管道里的输出一律 UTF-8。

    Windows 上 stdout 被重定向时 Python 默认用 cp936，CI 日志和终端渲染
    （比如把输出渲染成 GIF 的工具）都会变成乱码。这里统一成 UTF-8。
    """
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass


def main(argv=None):
    _force_utf8()
    args = build_parser().parse_args(argv)
    root = os.path.abspath(args.path)
    if not os.path.isdir(root):
        print("路径不存在：%s" % args.path, file=sys.stderr)
        return 2
    ctx = Context(root, release=args.release, deny=args.deny,
                  exclude=args.exclude, max_mb=args.max_mb)
    findings = run_all(ctx)
    counts = {OK: 0, WARN: 0, ERROR: 0}
    for f in findings:
        counts[f.level] += 1

    if args.json:
        payload = {
            "tool": "repo-preflight",
            "version": __version__,
            "repo": ctx.root,
            "release": bool(args.release),
            "tracked_only": bool(ctx.tracked),
            "ok": counts[OK],
            "warn": counts[WARN],
            "error": counts[ERROR],
            "results": [f.as_dict() for f in findings],
        }
        print(json.dumps(payload, ensure_ascii=False))
        return 1 if counts[ERROR] else 0

    text, _ = render(findings, ctx, args.release, args.quiet, _use_color(args))
    print(text)
    return 1 if counts[ERROR] else 0


if __name__ == "__main__":
    sys.exit(main())