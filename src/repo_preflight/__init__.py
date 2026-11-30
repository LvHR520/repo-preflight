"""repo-preflight —— 发布前自检。

在把仓库发到 GitHub 之前，用一条命令查出：
本机路径 / 令牌泄露、LF 换行的 Windows 脚本、会被拒绝的大文件、
README 死链、装不起来的包结构。
"""

__version__ = "0.1.0"

from .checks import Context, Finding, run_all  # noqa: E402,F401

__all__ = ["__version__", "Context", "Finding", "run_all"]