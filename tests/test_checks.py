"""repo-preflight 的单元测试。

跑法（不需要装包）：
    python -m unittest discover -s tests -v
"""

import base64
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(os.path.dirname(HERE), "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from repo_preflight import __version__                    # noqa: E402
from repo_preflight.checks import Context, run_all        # noqa: E402
from repo_preflight.cli import main                       # noqa: E402

# 用 chr(92)，这样测试文件本身不会带着一条真的 Windows 用户目录路径；
# 私钥头和 POSIX 路径也拆开拼，避免测试数据触发仓库自己的脱敏闸门。
BS = chr(92)
WIN_HOME = "C:" + BS + "Users" + BS + "alice" + BS + "notes.txt"
POSIX_HOME = "/" + "home/alice/code/app.py"
TOKEN = "ghp" + "_" + "A" * 36
PRIVATE_KEY_HEAD = "-----BEGIN RSA " + "PRIVATE KEY-----"

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk"
    "YPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
)

GOOD_README = """# demo

> 一句话说明这个工具做什么，谁在什么场景下用。

![演示](docs/shot.png)

## 快速事实

| 项 | 内容 |
|---|---|
| 平台 | 全平台 |
| 要不要联网 | 否 |

## 快速开始

```bash
demo run .
```
"""

LICENSE_TEXT = "MIT License\n\n" + ("Permission is hereby granted, free of charge. " * 40)

GITATTR = "*.ps1 text eol=crlf\n*.vbs text eol=crlf\n"


def write(root, rel, content, newline="\n"):
    path = os.path.join(root, rel.replace("/", os.sep))
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    data = content.encode("utf-8") if isinstance(content, str) else content
    if newline != "\n":
        data = data.replace(b"\n", newline.encode("utf-8"))
    with open(path, "wb") as fh:
        fh.write(data)


def make_repo(root, readme=GOOD_README, license_text=LICENSE_TEXT, gitattr=GITATTR):
    write(root, "README.md", readme)
    if license_text is not None:
        write(root, "LICENSE", license_text)
    if gitattr is not None:
        write(root, ".gitattributes", gitattr)
    write(root, ".gitignore", "__pycache__/\n*.pyc\n")
    write(root, "docs/shot.png", PNG)


def findings_for(root, **kwargs):
    return run_all(Context(root, **kwargs))


def pick(findings, fid):
    return [f for f in findings if f.id == fid][0]


class RepoTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="preflight-test-")
        self.addCleanup(shutil.rmtree, self.root, True)

    def clean(self):
        make_repo(self.root)


class TestCleanRepo(RepoTest):
    def test_clean_repo_has_no_error(self):
        self.clean()
        errs = [f for f in findings_for(self.root) if f.level == "error"]
        self.assertEqual([], errs, [f.id + ": " + f.message for f in errs])

    def test_clean_repo_passes_release_but_warns_without_gif(self):
        self.clean()
        fs = findings_for(self.root, release=True)
        demo = pick(fs, "demo")
        self.assertEqual("warn", demo.level)   # 只有静态图，发版前应补动图

    def test_every_check_returns_a_finding(self):
        self.clean()
        ids = {f.id for f in findings_for(self.root)}
        for expected in ("files", "secrets", "personal", "eol", "junk",
                         "size", "readme", "links", "package", "license",
                         "changelog", "agents", "demo"):
            self.assertIn(expected, ids)


class TestLeaks(RepoTest):
    def test_token_is_error(self):
        self.clean()
        write(self.root, "src/app.py", 'TOKEN = "%s"\n' % TOKEN)
        f = pick(findings_for(self.root), "secrets")
        self.assertEqual("error", f.level)

    def test_token_is_masked_in_report(self):
        self.clean()
        write(self.root, "src/app.py", 'TOKEN = "%s"\n' % TOKEN)
        f = pick(findings_for(self.root), "secrets")
        self.assertNotIn(TOKEN, " ".join(f.details))

    def test_private_key_is_error(self):
        self.clean()
        write(self.root, "key.pem", PRIVATE_KEY_HEAD + "\nx\n")
        self.assertEqual("error", pick(findings_for(self.root), "secrets").level)

    def test_windows_home_path_is_error(self):
        self.clean()
        write(self.root, "notes.md", "本机：" + WIN_HOME + "\n")
        f = pick(findings_for(self.root), "personal")
        self.assertEqual("error", f.level)
        self.assertIn("Windows 用户目录", " ".join(f.details))

    def test_posix_home_path_is_error(self):
        self.clean()
        write(self.root, "notes.md", "src at " + POSIX_HOME + "\n")
        self.assertEqual("error", pick(findings_for(self.root), "personal").level)

    def test_deny_word_is_error(self):
        self.clean()
        write(self.root, "notes.md", "作者 Fake-Name S-0001\n")
        fs = findings_for(self.root, deny=["Fake-Name", "S-0001"])
        f = pick(fs, "personal")
        self.assertEqual("error", f.level)
        self.assertEqual(2, len(f.details))

    def test_no_deny_is_only_a_note(self):
        self.clean()
        f = pick(findings_for(self.root), "personal")
        self.assertEqual("ok", f.level)
        self.assertIn("没给 --deny", f.message)

    def test_regex_source_is_not_a_false_positive(self):
        """模式表本身不能被当成泄露：这是最容易翻车的一处。"""
        self.clean()
        write(self.root, "src/patterns.py",
              'R = re.compile("gh" + "[pousr]_[A-Za-z0-9]{30,}")\n'
              "P = " + repr("([A-Za-" + "z]):" + BS + "+Users" + BS + "+") + "\n")
        self.assertEqual("ok", pick(findings_for(self.root), "secrets").level)
        self.assertEqual("ok", pick(findings_for(self.root), "personal").level)


class TestLineEndings(RepoTest):
    def test_lf_script_is_error(self):
        self.clean()
        write(self.root, "deploy.vbs", "Set fso = CreateObject()\nWScript.Echo 1\n", newline="\n")
        f = pick(findings_for(self.root), "eol")
        self.assertEqual("error", f.level)
        self.assertIn("deploy.vbs", " ".join(f.details))

    def test_crlf_script_is_ok(self):
        self.clean()
        write(self.root, "deploy.vbs", "Set fso = CreateObject()\nWScript.Echo 1\n", newline="\r\n")
        self.assertEqual("ok", pick(findings_for(self.root), "eol").level)

    def test_mixed_line_endings_are_error(self):
        self.clean()
        write(self.root, "run.bat", "@echo off\r\necho a\necho b\n")
        self.assertEqual("error", pick(findings_for(self.root), "eol").level)

    def test_missing_gitattributes_lock_warns(self):
        self.clean()
        write(self.root, ".gitattributes", "*.vbs text eol=crlf\n")
        write(self.root, "run.ps1", "Write-Host ok\n", newline="\r\n")
        f = pick(findings_for(self.root), "gitattributes")
        self.assertEqual("warn", f.level)
        self.assertIn("*.ps1", f.message)

    def test_gitattributes_lock_is_ok(self):
        self.clean()
        write(self.root, "run.ps1", "Write-Host ok\n", newline="\r\n")
        write(self.root, "run.vbs", "WScript.Echo 1\n", newline="\r\n")
        self.assertEqual("ok", pick(findings_for(self.root), "gitattributes").level)


class TestReadme(RepoTest):
    def test_missing_license_is_error(self):
        self.clean()
        os.remove(os.path.join(self.root, "LICENSE"))
        self.assertEqual("error", pick(findings_for(self.root), "files").level)

    def test_empty_license_is_error(self):
        self.clean()
        write(self.root, "LICENSE", "MIT")
        self.assertEqual("error", pick(findings_for(self.root), "license").level)

    def test_dead_image_link_is_error(self):
        self.clean()
        os.remove(os.path.join(self.root, "docs", "shot.png"))
        self.assertEqual("error", pick(findings_for(self.root), "links").level)

    def test_missing_hero_is_warn_then_error_on_release(self):
        self.clean()
        write(self.root, "README.md", "# demo\n\n什么都没有。\n")
        self.assertEqual("warn", pick(findings_for(self.root), "readme").level)
        self.assertEqual("error", pick(findings_for(self.root, release=True), "readme").level)

    def test_missing_changelog_warns(self):
        self.clean()
        self.assertEqual("warn", pick(findings_for(self.root), "changelog").level)

    def test_changelog_version_entry_is_ok(self):
        self.clean()
        write(self.root, "CHANGELOG.md", "# 更新日志\n\n## [0.1.0] - 2026-11-30\n\n- 首个版本\n")
        self.assertEqual("ok", pick(findings_for(self.root), "changelog").level)

    def test_missing_agents_md_warns(self):
        self.clean()
        self.assertEqual("warn", pick(findings_for(self.root), "agents").level)


class TestJunkAndSize(RepoTest):
    def test_models_dir_is_error(self):
        self.clean()
        write(self.root, "models/ggml.bin", b"\x00" * 16)
        self.assertEqual("error", pick(findings_for(self.root), "junk").level)

    def test_log_file_is_error(self):
        self.clean()
        write(self.root, "debug.log", "x\n")
        self.assertEqual("error", pick(findings_for(self.root), "junk").level)

    def test_big_file_warns_but_does_not_block(self):
        self.clean()
        write(self.root, "data.bin", b"\x00" * (6 * 1024 * 1024))
        fs = findings_for(self.root)
        self.assertEqual("warn", pick(fs, "junk").level)
        self.assertNotEqual("error", pick(fs, "size").level)

    def test_slow_download_without_mirror_warns(self):
        self.clean()
        write(self.root, "big.bin", b"\x00" * (9 * 1024 * 1024))
        self.assertEqual("warn", pick(findings_for(self.root), "size").level)

    def test_mirror_link_downgrades_size_warning(self):
        self.clean()
        write(self.root, "big.bin", b"\x00" * (9 * 1024 * 1024))
        write(self.root, "README.md", GOOD_README + "\n下载慢就用镜像：https://ghfast.top/\n")
        self.assertEqual("ok", pick(findings_for(self.root), "size").level)

    def test_over_5min_even_with_mirror_warns(self):
        """镜像也超 5 分钟：提醒但不拦（和发布闸门的判定一致）。"""
        self.clean()
        write(self.root, "huge.bin", b"\x00" * (120 * 1024 * 1024))
        write(self.root, "README.md", GOOD_README + "\n镜像：https://ghfast.top/\n")
        f = pick(findings_for(self.root), "size")
        self.assertEqual("warn", f.level)
        self.assertIn("镜像", f.message)


class TestPackage(RepoTest):
    PYPROJECT = """[project]
name = "demo"
version = "0.1.0"

[project.scripts]
demo = "demo.cli:main"
"""

    def test_missing_entry_module_is_error(self):
        self.clean()
        write(self.root, "pyproject.toml", self.PYPROJECT)
        f = pick(findings_for(self.root), "package")
        self.assertEqual("error", f.level)
        self.assertIn("demo.cli", " ".join(f.details))

    def test_entry_module_exists_is_ok(self):
        self.clean()
        write(self.root, "pyproject.toml", self.PYPROJECT)
        write(self.root, "src/demo/cli.py", "def main():\n    return 0\n")
        self.assertEqual("ok", pick(findings_for(self.root), "package").level)

    def test_missing_version_is_error(self):
        self.clean()
        write(self.root, "pyproject.toml", '[project]\nname = "demo"\n')
        self.assertEqual("error", pick(findings_for(self.root), "package").level)

    def test_package_json_is_read(self):
        self.clean()
        os.remove(os.path.join(self.root, "LICENSE"))
        write(self.root, "LICENSE", LICENSE_TEXT)
        write(self.root, "package.json", json.dumps({"name": "demo", "version": "1.2.3"}))
        self.assertEqual("ok", pick(findings_for(self.root), "package").level)


class TestCli(RepoTest):
    def run_cli(self, argv):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = main(argv)
        return code, buf.getvalue()

    def test_clean_repo_exits_zero(self):
        self.clean()
        code, out = self.run_cli([self.root])
        self.assertEqual(0, code)
        self.assertIn("可以推", out)

    def test_repo_with_leak_exits_one(self):
        self.clean()
        write(self.root, "src/app.py", 'TOKEN = "%s"\n' % TOKEN)
        code, out = self.run_cli([self.root])
        self.assertEqual(1, code)
        self.assertIn("阻断", out)

    def test_missing_path_exits_two(self):
        code, _ = self.run_cli([os.path.join(self.root, "nope")])
        self.assertEqual(2, code)

    def test_json_mode_is_parseable(self):
        self.clean()
        code, out = self.run_cli([self.root, "--json"])
        data = json.loads(out)
        self.assertEqual(0, code)
        self.assertEqual("repo-preflight", data["tool"])
        self.assertEqual(__version__, data["version"])
        self.assertTrue(data["results"])

    def test_quiet_hides_ok_lines(self):
        self.clean()
        _, out = self.run_cli([self.root, "--quiet"])
        self.assertNotIn("[ ok ]", out)

    def test_version_flag(self):
        with self.assertRaises(SystemExit) as ctx:
            self.run_cli(["--version"])
        self.assertEqual(0, ctx.exception.code)


if __name__ == "__main__":
    unittest.main()