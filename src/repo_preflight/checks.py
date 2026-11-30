"""repo-preflight 的全部判定逻辑。

一条原则：**只报能落到具体文件/行的问题**，不猜。
每个检查返回一条 Finding（ok / warn / error），输出里一条一行。
"""

import fnmatch
import json
import os
import re
import subprocess

# 反斜杠单独定义：本文件会被 repo-preflight 自己扫一遍，模式里直接写
# "D:\\..." 会让工具把自己的正则当成真的本机路径。拆开拼就不会误报。
BS = chr(92)
# 正则里的「一个或多个反斜杠」：源码写成 BS + BS + "+"，
# 拼出来的模式是 \\+ ，扫描本文件时不会命中假路径。
SLASHES = BS + BS + "+"

EOL_EXTS = ("ps1", "psm1", "vbs", "vbe", "bat", "cmd", "reg", "inf")
SKIP_DIRS = {
    ".git", ".hg", ".svn", "node_modules", ".venv", "venv",
    "__pycache__", ".mypy_cache", ".pytest_cache", ".idea", ".vscode",
}
MAX_SCAN_BYTES = 4 * 1024 * 1024
MAX_DETAILS = 5
MB = 1024 * 1024

# 高置信度令牌。刻意不用 "password=xxx" 这类模糊规则：
# 误报一次，用户就再也不看这个工具的报告了。
RE_SECRET = (
    ("GitHub 令牌", re.compile("gh" + "[pousr]_[A-Za-z0-9]{30,}")),
    ("GitHub 细粒度令牌", re.compile("github_pat_[A-Za-z0-9_]{20,}")),
    ("sk- 风格密钥", re.compile("sk-[A-Za-z0-9]{20,}")),
    ("AWS 访问密钥", re.compile("AKIA[0-9A-Z]{16}")),
    ("私钥", re.compile("-----BEGIN [A-Z ]*PRIVATE KEY-----")),
)

# 本机用户目录。用户名限定在字母数字和 _.- ：宽到能覆盖真实账号，
# 窄到不会把正则源码里的 [A-Za-z] 当成路径。
RE_HOME = (
    ("Windows 用户目录",
     re.compile("([A-Za-" + "z]):" + SLASHES + "Users" + SLASHES + "([A-Za-z0-9._-]{2,})")),
    ("Linux/macOS 用户目录",
     re.compile("(?:/home|/Users)/([A-Za-z0-9._-]{2,})/")),
)

RE_JUNK = re.compile(
    r"(^|/)models/|\.log$|(^|/)__pycache__/|\.pyc$|(^|/)\.venv/|"
    r"(^|/)node_modules/|\.DS_Store$|Thumbs\.db$"
)
RE_BINARY = re.compile(r"\.(exe|dll|zip|7z|msi|pdb|so|dylib|jar)$", re.I)
RE_IMAGE = re.compile(r"\.(gif|png|webp|jpe?g)$", re.I)
RE_LINK = re.compile(r"(!?)\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
RE_VERSION_HEAD = re.compile(r"^#{2,3}\s*\[?v?\d+\.\d+\.\d+")
RE_SEMVER = re.compile(r"^\d+\.\d+\.\d+([-+][0-9A-Za-z.-]+)?$")
RE_START_HEAD = re.compile(
    r"^#{1,4}\s*(快速开始|快速上手|三步上手|安装|用法|"
    r"Quick\s*Start|Getting\s*Started|Install|Usage)",
    re.I,
)


# --------------------------------------------------------------------------
# 结果对象
# --------------------------------------------------------------------------

class Finding:
    __slots__ = ("id", "level", "title", "message", "details")

    def __init__(self, fid, level, title, message, details=()):
        self.id = fid
        self.level = level          # ok | warn | error
        self.title = title
        self.message = message
        self.details = list(details)

    def as_dict(self):
        return {
            "id": self.id,
            "level": self.level,
            "title": self.title,
            "message": self.message,
            "details": self.details,
        }


def _finding(fid, level, title, message, details=()):
    return Finding(fid, level, title, message, details)


def _trim(items, n=MAX_DETAILS):
    items = list(items)
    if len(items) <= n:
        return items
    return items[:n] + ["…还有 %d 处" % (len(items) - n)]


def _mask(value):
    """泄露值打码：报告本身也会被截图、被贴进 issue。"""
    if len(value) <= 8:
        return value[:1] + "…"
    return value[:4] + "…" + value[-2:]


def _fmt_bytes(n):
    if n >= 1024 ** 3:
        return "%.1f GB" % (n / 1024.0 ** 3)
    if n >= MB:
        return "%.1f MB" % (n / float(MB))
    return "%d KB" % max(1, n // 1024)


def _fmt_time(seconds):
    if seconds < 90:
        return "%d 秒" % round(seconds)
    if seconds < 5400:
        return "%d 分钟" % round(seconds / 60.0)
    return "%.1f 小时" % (seconds / 3600.0)


# --------------------------------------------------------------------------
# 仓库上下文：文件清单、文本缓存
# --------------------------------------------------------------------------

class Context:
    def __init__(self, root, release=False, deny=(), exclude=(), max_mb=5.0):
        self.root = os.path.abspath(root)
        self.release = release
        self.deny = [d for d in deny if d]
        self.exclude = [e for e in exclude if e]
        self.max_mb = max_mb
        self._files = None
        self._tracked = False
        self._text = {}
        self._scan = None

    # ---- 文件清单 ----
    @property
    def files(self):
        if self._files is None:
            tracked = _git_files(self.root)
            if tracked is not None and os.path.isdir(os.path.join(self.root, ".git")):
                self._tracked = True
                self._files = tracked
            else:
                self._tracked = False
                self._files = _walk(self.root, self.exclude)
        return self._files

    @property
    def tracked(self):
        _ = self.files
        return self._tracked

    def path(self, rel):
        return os.path.join(self.root, rel.replace("/", os.sep))

    def text(self, rel, limit=MAX_SCAN_BYTES):
        key = (rel, limit)
        if key in self._text:
            return self._text[key]
        try:
            with open(self.path(rel), "rb") as fh:
                data = fh.read(limit + 1)
        except OSError:
            self._text[key] = None
            return None
        if len(data) > limit or b"\0" in data[:8192]:
            self._text[key] = None
            return None
        value = data.decode("utf-8", "replace")
        self._text[key] = value
        return value

    def size(self, rel):
        try:
            return os.path.getsize(self.path(rel))
        except OSError:
            return 0

    def readme(self):
        return self.text("README.md")

    @property
    def eol_exts(self):
        found = []
        for rel in self.files:
            ext = rel.rsplit(".", 1)[-1].lower() if "." in rel else ""
            if ext in EOL_EXTS and ext not in found:
                found.append(ext)
        return found

    def scan(self):
        if self._scan is None:
            self._scan = _scan_leaks(self)
        return self._scan


def _excluded(rel, patterns):
    rel = rel.replace(os.sep, "/")
    for pat in patterns:
        if fnmatch.fnmatch(rel, pat):
            return True
        if fnmatch.fnmatch(rel, pat.rstrip("/") + "/*"):
            return True
    return False


def _walk(root, exclude):
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = os.path.relpath(dirpath, root)
        rel_dir = "" if rel_dir == "." else rel_dir.replace(os.sep, "/")
        dirnames[:] = sorted(
            d for d in dirnames
            if d not in SKIP_DIRS and not _excluded((rel_dir + "/" + d).lstrip("/"), exclude)
        )
        for name in sorted(filenames):
            rel = (rel_dir + "/" + name).lstrip("/")
            if _excluded(rel, exclude):
                continue
            out.append(rel)
    return out


def _git_files(root):
    """已跟踪文件；不是 git 仓库或 git 不可用时返回 None。"""
    try:
        proc = subprocess.run(
            ["git", "-C", root, "ls-files", "-z"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    return [p.decode("utf-8", "replace") for p in proc.stdout.split(b"\0") if p]


# --------------------------------------------------------------------------
# 各类检查
# --------------------------------------------------------------------------

def check_files(ctx):
    wanted = [("README.md", "error"), ("LICENSE", "error"), (".gitignore", "warn")]
    missing = [(n, lv) for n, lv in wanted if not os.path.exists(ctx.path(n))]
    errors = [n for n, lv in missing if lv == "error"]
    if errors:
        return [_finding("files", "error", "必备文件", "缺：%s" % "、".join(errors))]
    if missing:
        return [_finding("files", "warn", "必备文件",
                         "缺 .gitignore：__pycache__、.venv、日志会跟着进仓库")]
    return [_finding("files", "ok", "必备文件", "README.md、LICENSE、.gitignore 都在")]


def check_license(ctx):
    text = ctx.text("LICENSE")
    if text is None:
        return []          # 缺文件已由 check_files 报过
    if len(text) < 200:
        return [_finding("license", "error", "LICENSE", "只有 %d 字节，不是有效许可证" % len(text))]
    if not re.search(r"MIT|Apache|GPL|BSD|Mozilla|Unlicense", text):
        return [_finding("license", "error", "LICENSE", "认不出许可证类型（要有 MIT/Apache/GPL 等字样）")]
    return [_finding("license", "ok", "LICENSE", "有效")]


def check_secrets(ctx):
    hits = ctx.scan()[0]
    if not hits:
        return [_finding("secrets", "ok", "令牌 / 私钥", "未发现")]
    details = ["%s:%d  %s（值 %s）" % (rel, line, label, _mask(value))
               for rel, line, label, value in hits]
    return [_finding("secrets", "error", "令牌 / 私钥",
                     "发现 %d 处，值已打码" % len(hits), _trim(details))]


def check_personal(ctx):
    hits = ctx.scan()[1]
    if not hits:
        note = "未发现"
        if not ctx.deny:
            note += "（没给 --deny，姓名/学号没覆盖）"
        return [_finding("personal", "ok", "本机路径 / 私人信息", note)]
    details = ["%s:%d  %s" % (rel, line, label) for rel, line, label, _ in hits]
    return [_finding("personal", "error", "本机路径 / 私人信息",
                     "发现 %d 处，值已打码" % len(hits), _trim(details))]


def check_eol(ctx):
    bad = []
    for rel in ctx.files:
        if not rel.lower().endswith(tuple("." + e for e in EOL_EXTS)):
            continue
        data = _read_bytes(ctx.path(rel), 8 * MB)
        if data is None or b"\n" not in data:
            continue
        bare = data.count(b"\n") - data.count(b"\r\n")
        if bare > 0:
            bad.append((rel, bare))
    if bad:
        details = ["%s：%d 行是 LF" % (rel, n) for rel, n in bad]
        return [_finding("eol", "error", "脚本换行",
                         "%d 个 Windows 脚本里混着 LF" % len(bad), _trim(details))]
    if not ctx.eol_exts:
        return [_finding("eol", "ok", "脚本换行", "没有 .ps1/.vbs/.bat 需要检查")]
    return [_finding("eol", "ok", "脚本换行",
                     "%d 个脚本都是 CRLF" % sum(1 for f in ctx.files
                                                if f.lower().endswith(tuple("." + e for e in EOL_EXTS))))]


def check_gitattributes(ctx):
    exts = ctx.eol_exts
    if not exts:
        return []
    attr = ctx.text(".gitattributes") or ""
    missing = [e for e in exts
               if not re.search(r"\*\." + re.escape(e) + r"\s+[^\n]*eol=crlf", attr, re.I)]
    if missing:
        return [_finding("gitattributes", "warn", ".gitattributes",
                         "没锁：%s" % "、".join("*." + e + " eol=crlf" for e in missing),
                         ["现在是对的，但别人克隆后可能变成 LF（Windows 脚本会打不开）"])]
    return [_finding("gitattributes", "ok", ".gitattributes", "已锁死 %d 类脚本的 eol=crlf" % len(exts))]


def check_junk(ctx):
    junk, bins, large = [], [], []
    for rel in ctx.files:
        if RE_JUNK.search(rel):
            junk.append(rel)
            continue
        if RE_BINARY.search(rel):
            bins.append(rel)
        size = ctx.size(rel)
        if size > ctx.max_mb * MB:
            large.append((rel, size))
    if junk:
        return [_finding("junk", "error", "不该入库的文件",
                         "%d 个不该被跟踪" % len(junk),
                         _trim(junk) + ["这些应该进 .gitignore，而不是进仓库"])]
    if bins or large:
        details = ["跟踪了二进制：%s" % "、".join(_trim(bins, 3))] if bins else []
        if large:
            details.append("%d 个文件超过 %g MB：%s" % (
                len(large), ctx.max_mb,
                "、".join("%s（%s）" % (r, _fmt_bytes(s)) for r, s in large[:3])))
        return [_finding("junk", "warn", "不该入库的文件", "有二进制或超大文件", details)]
    return [_finding("junk", "ok", "不该入库的文件", "没有 models/、日志、缓存、二进制产物")]


def check_readme(ctx):
    text = ctx.readme()
    if text is None:
        return []
    lines = text.splitlines()
    head = lines[:80]
    quote = any(l.strip().startswith(">") and len(l.strip()) > 10 for l in head[:15])
    facts = any(re.search(r"快速事实|快速信息|Quick\s*Facts", l, re.I) for l in head)
    start = any(RE_START_HEAD.search(l) for l in head)
    imgs = [m.group(2) for m in RE_LINK.finditer("\n".join(head)) if m.group(1) == "!"]
    img_ok = False
    for src in imgs:
        if re.match(r"^[a-z]+://", src, re.I):
            img_ok = True
        elif os.path.exists(ctx.path(src.split("#")[0])):
            img_ok = True

    lack = []
    if not quote:
        lack.append("一句话（引用行）")
    if not facts:
        lack.append("快速事实表")
    if not start:
        lack.append("快速开始小节")

    if lack:
        msg = "前 80 行缺：%s" % "、".join(lack)
        level = "error" if ctx.release else "warn"
        return [_finding("readme", level, "README 首屏", msg,
                         ["陌生人 10 秒内要能知道：做什么、怎么跑、要不要联网"])]
    if not img_ok:
        msg = "结构齐了，但首屏没有能显示的图"
        if ctx.release:
            return [_finding("readme", "error", "README 首屏", msg,
                             ["发版必须有真实演示图或动图"])]
        return [_finding("readme", "warn", "README 首屏", msg)]
    return [_finding("readme", "ok", "README 首屏", "一句话 + 快速事实 + 快速开始 + 有图")]


def check_links(ctx):
    text = ctx.readme()
    if text is None:
        return []
    dead_images, dead_docs, total = [], [], 0
    for m in RE_LINK.finditer(text):
        target = m.group(2).strip("<>")
        if not target or target.startswith("#") or re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", target):
            continue
        local = target.split("#")[0]
        if not local:
            continue
        total += 1
        if not os.path.exists(ctx.path(local)):
            (dead_images if m.group(1) == "!" else dead_docs).append(local)
    if dead_images:
        return [_finding("links", "error", "README 链接",
                         "%d 张图找不到" % len(dead_images), _trim(dead_images))]
    if dead_docs:
        return [_finding("links", "warn", "README 链接",
                         "%d 个本地链接指向不存在的文件" % len(dead_docs), _trim(dead_docs))]
    return [_finding("links", "ok", "README 链接",
                     "%d 个本地链接都能打开" % total if total else "README 里没有本地链接")]


def check_size(ctx):
    total = sum(ctx.size(rel) for rel in ctx.files)
    mirror = ""
    for doc in ("README.md", "AGENTS.md"):
        text = ctx.text(doc)
        if text and re.search(r"ghfast|ghproxy|mirror|镜像", text, re.I):
            mirror = doc
            break
    slow = total / 26.0 / 1024
    fast = total / 300.0 / 1024
    msg = "预计 %s；直连 26 KB/s ≈ %s；镜像 300 KB/s ≈ %s" % (
        _fmt_bytes(total), _fmt_time(slow), _fmt_time(fast))
    if fast > 300:
        if mirror:
            return [_finding("size", "warn", "体积 / 下载时间",
                             msg + "；%s 已给镜像" % mirror)]
        return [_finding("size", "error", "体积 / 下载时间",
                         msg + "；超过 5 分钟且没给镜像")]
    if slow > 300:
        if mirror:
            return [_finding("size", "ok", "体积 / 下载时间", msg + "；已给镜像")]
        return [_finding("size", "warn", "体积 / 下载时间",
                         msg + "；README 里补一条镜像链接")]
    return [_finding("size", "ok", "体积 / 下载时间", msg)]


def check_demo(ctx):
    images = [f for f in ctx.files if RE_IMAGE.search(f)]
    gifs = [f for f in images if f.lower().endswith(".gif")]
    if not images:
        if ctx.release:
            return [_finding("demo", "error", "演示物料", "仓库里没有任何图，发版必须有")]
        return [_finding("demo", "warn", "演示物料", "还没有任何图（推送不拦，发版会拦）")]
    if not gifs:
        return [_finding("demo", "warn", "演示物料",
                         "只有静态图（%s），确认是真实产物不是装饰图" % "、".join(images[:3]))]
    total = sum(ctx.size(g) for g in gifs)
    if total < 200 * 1024:
        return [_finding("demo", "warn", "演示物料",
                         "%d 个 GIF 共只有 %s，像坏图或占位图" % (len(gifs), _fmt_bytes(total)))]
    return [_finding("demo", "ok", "演示物料",
                     "%d 个 GIF，共 %s" % (len(gifs), _fmt_bytes(total)))]


def check_package(ctx):
    py = ctx.text("pyproject.toml")
    pj = ctx.text("package.json")
    if py is not None:
        return _check_pyproject(ctx, py)
    if pj is not None:
        return _check_package_json(ctx, pj)
    return [_finding("package", "ok", "安装信息",
                     "没有 pyproject.toml / package.json，按纯脚本仓库检查")]


def _section(text, name):
    m = re.search(r"(?ms)^\[" + re.escape(name) + r"\]\s*\n(.*?)(?=^\[|\Z)", text)
    return m.group(1) if m else ""


def _toml_value(section, key):
    m = re.search(r"(?m)^\s*" + re.escape(key) + r"\s*=\s*\"([^\"]*)\"", section)
    return m.group(1) if m else ""


def _check_pyproject(ctx, text):
    project = _section(text, "project")
    name = _toml_value(project, "name")
    version = _toml_value(project, "version")
    if not name or not version:
        missing = [k for k in ("name", "version") if not _toml_value(project, k)]
        return [_finding("package", "error", "安装信息",
                         "pyproject.toml 的 [project] 缺：%s" % "、".join(missing))]
    details = []
    bad = []
    scripts = _section(text, "project.scripts")
    for line in scripts.splitlines():
        m = re.match(r"^\s*([A-Za-z0-9_.-]+)\s*=\s*\"([^\"]+)\"", line)
        if not m:
            continue
        cmd, target = m.group(1), m.group(2)
        module = target.split(":")[0]
        rel = module.replace(".", "/")
        candidates = [
            "src/" + rel + ".py", rel + ".py",
            "src/" + rel + "/__init__.py", rel + "/__init__.py",
        ]
        if not any(os.path.exists(ctx.path(c)) for c in candidates):
            bad.append("%s → %s（找不到 %s）" % (cmd, target, candidates[0]))
        details.append("%s → %s" % (cmd, target))
    if bad:
        return [_finding("package", "error", "安装信息",
                         "命令行入口指向不存在的模块", _trim(bad))]
    if not RE_SEMVER.match(version):
        return [_finding("package", "warn", "安装信息",
                         "%s %s：版本号不像 semver" % (name, version))]
    msg = "%s %s" % (name, version)
    if details:
        msg += "；入口 " + "、".join(d.split(" → ")[0] for d in details) + " 存在"
    return [_finding("package", "ok", "安装信息", msg)]


def _check_package_json(ctx, text):
    try:
        data = json.loads(text)
    except ValueError:
        return [_finding("package", "error", "安装信息", "package.json 解析失败")]
    name = data.get("name")
    version = data.get("version")
    if not name or not version:
        return [_finding("package", "error", "安装信息", "package.json 缺 name 或 version")]
    return [_finding("package", "ok", "安装信息", "%s %s" % (name, version))]


def check_changelog(ctx):
    text = ctx.text("CHANGELOG.md")
    if text is None:
        return [_finding("changelog", "warn", "CHANGELOG",
                         "没有 CHANGELOG.md，用户不知道这版改了什么")]
    for line in text.splitlines()[:25]:
        if RE_VERSION_HEAD.match(line):
            return [_finding("changelog", "ok", "CHANGELOG", "最新条目：%s" % line.strip())]
    return [_finding("changelog", "warn", "CHANGELOG",
                     "前 25 行找不到「## 0.1.0」这样的版本条目")]


def check_agents(ctx):
    text = ctx.text("AGENTS.md")
    if text is None:
        return [_finding("agents", "warn", "AGENTS.md",
                         "没有 AGENTS.md：AI 助手不知道改完该跑什么")]
    if ("验证" in text or "verify" in text.lower()) and "```" in text:
        return [_finding("agents", "ok", "AGENTS.md", "有验证小节和可复制命令")]
    return [_finding("agents", "warn", "AGENTS.md",
                     "缺「改完怎么验证」的代码块")]


# --------------------------------------------------------------------------
# 工具函数
# --------------------------------------------------------------------------

def _read_bytes(path, limit):
    try:
        with open(path, "rb") as fh:
            return fh.read(limit + 1)
    except OSError:
        return None


def _scan_leaks(ctx):
    secrets, personal = [], []
    for rel in ctx.files:
        text = ctx.text(rel)
        if text is None:
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            for label, rx in RE_SECRET:
                m = rx.search(line)
                if m:
                    secrets.append((rel, lineno, label, m.group(0)))
            for label, rx in RE_HOME:
                m = rx.search(line)
                if m:
                    personal.append((rel, lineno, label, m.group(0)))
            low = line.lower()
            for pat in ctx.deny:
                if pat.lower() in low:
                    personal.append((rel, lineno, "自定义敏感词", pat))
    return secrets, personal


CHECKS = (
    check_files,
    check_secrets,
    check_personal,
    check_eol,
    check_gitattributes,
    check_junk,
    check_size,
    check_readme,
    check_links,
    check_package,
    check_license,
    check_changelog,
    check_agents,
    check_demo,
)


def run_all(ctx):
    findings = []
    for check in CHECKS:
        findings.extend(check(ctx))
    return findings