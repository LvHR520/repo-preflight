# repo-preflight

**English:** `repo-preflight` is a pre-publish health check for GitHub repositories: machine paths and secrets, broken Windows script line endings, dead README links and un-installable package layouts — one command, one report.

> 发到 GitHub 之前，用一条命令查出会让陌生人装不起来的坑：本机路径和令牌、双击打不开的脚本、README 死链、装不起来的包结构。

![演示：同一个工具，坏仓库抓出 5 个阻断，干净仓库 0 阻断](docs/demo.gif)

## 快速事实

| 项 | 内容 |
|---|---|
| 是什么 | 发布前自检 CLI，一条命令出一份体检报告 |
| 解决什么 | 仓库里躺着你的本机路径、脚本 LF 换行、README 图是死链 |
| 要不要联网 | 不用，纯本地，零依赖（只有标准库） |
| 支持平台 | Windows / macOS / Linux，Python 3.8+ |
| 退出码 | `0` 干净 / `1` 有阻断 / `2` 用法错误 |

## 快速开始

```bash
pip install git+https://github.com/LvHR520/repo-preflight

repo-preflight .              # 推送前：只看有没有阻断项
repo-preflight . --release    # 发版前：更严，缺演示图也算阻断
```

在仓库里直接跑（不装）：

```bash
PYTHONPATH=src python -m repo_preflight .
```

Windows PowerShell 用 `$env:PYTHONPATH='src'; python -m repo_preflight .`。

## 它查什么

| 检查项 | 什么情况算阻断 | 什么情况只提醒 |
|---|---|---|
| 令牌 / 私钥 | 命中 GitHub 令牌、`sk-` 密钥、AWS key、私钥块 | — |
| 本机路径 / 私人信息 | 命中 Windows / macOS / Linux 的用户目录路径，或 `--deny` 里的词 | — |
| 脚本换行 | `.ps1/.psm1/.vbs/.bat/.cmd/.reg/.inf` 里有纯 LF 行 | `.gitattributes` 没锁 `eol=crlf` |
| 必备文件 | 缺 `README.md` 或 `LICENSE` | 缺 `.gitignore` |
| 不该入库的文件 | 已跟踪 `models/`、`*.log`、`__pycache__`、`.venv` | 跟踪了 `.exe/.zip/.dll`，或单文件超过 5 MB |
| 体积 / 下载时间 | 镜像速度下也超过 5 分钟，且没给镜像链接 | 直连超过 5 分钟 |
| README 首屏 | 发版模式下缺一句话 / 快速事实 / 快速开始 / 图 | 普通模式下缺上面任一项 |
| README 链接 | 图指向不存在的文件 | 普通链接指向不存在的文件 |
| 安装信息 | `pyproject.toml` 缺 name/version，或命令行入口指向不存在的模块 | 版本号不像 semver |
| LICENSE | 少于 200 字节，或认不出许可证类型 | — |
| CHANGELOG | — | 缺失，或前 25 行没有版本条目 |
| AGENTS.md | — | 缺失，或没有「改完怎么验证」的代码块 |
| 演示物料 | 发版模式下仓库里没有任何图 | 只有静态图，或 GIF 小得像占位图 |

退出码直接可以当闸门用。

## 一次真实的输出

对一个「忘了删令牌、脚本是 LF、README 图不见了、没放 LICENSE」的仓库：

```
$ repo-preflight demo/broken --quiet
repo-preflight 0.1.0  ·  demo/broken
------------------------------------------------------------------------
  [FAIL] 必备文件  缺：LICENSE
  [FAIL] 令牌 / 私钥  发现 1 处，值已打码
         - src/copy.py:2  GitHub 令牌（值 ghp_…AA）
  [FAIL] 本机路径 / 私人信息  发现 1 处，值已打码
         - src/copy.py:1  Windows 用户目录
  [FAIL] 脚本换行  1 个 Windows 脚本里混着 LF
         - deploy.vbs：2 行是 LF
  [warn] README 首屏  结构齐了，但首屏没有能显示的图
  [FAIL] README 链接  1 张图找不到
         - docs/missing.png
  [warn] 演示物料  还没有任何图（推送不拦，发版会拦）
------------------------------------------------------------------------
通过 6 / 提醒 2 / 阻断 5  →  5 个阻断项，先修再发
```

报告里的泄露值一律打码——报告本身也会被截图、贴进 issue。
复现这一屏：`python examples/demo.py`（现场生成这两个仓库再跑）。

## 在 CI 里当闸门

```yaml
- uses: actions/checkout@v4
- run: pip install git+https://github.com/LvHR520/repo-preflight
- run: repo-preflight . --release
```

要扫姓名、学号、公司内网域名这类词，用 `--deny`（可给多次），或设进环境变量再拼进命令：

```bash
repo-preflight . --deny "Real Name" --deny 2026-0001 --deny internal.corp.example
```

## 它不做什么

- **不修文件**。只报告，不动你一个字节。修换行用 [crlf-doctor](https://github.com/LvHR520/crlf-doctor)。
- **不是密钥扫描服务**。只认高置信度格式；宁可漏报，也不想让你因为一堆误报关掉它。
- **不管代码质量**。lint、测试覆盖率、依赖漏洞都不在范围内。
- **不判断内容对不对**。README 写得再空，只要结构在，它也不管。

## 常见问题

**Q：和 gitleaks / trufflehog 重复吗？**

重叠在令牌那一项。区别是它们只盯密钥，这个工具同时看「陌生人能不能装起来」这一整条链：换行、死链、入口模块、下载时间。发布前你只需要跑一条命令，而不是三条。

**Q：为什么只扫 git 已经跟踪的文件？**

因为只有这些会进仓库。工作副本里的草稿、`.venv`、`__pycache__` 不该占用你的注意力。新写的文件先 `git add` 再跑。不是 git 仓库时（比如 CI 里解压出来的包）会扫全部文件。

**Q：误报怎么办？**

先看是不是真问题。确认是误报就用 `--exclude docs/archive/*` 跳过路径，或把那段文字改掉。规则本身是刻意保守的：`password = "xxx"` 这种模糊匹配没有做，就是因为误报一次用户就再也不看报告了。

**Q：为什么体积按 26 KB/s 和 300 KB/s 算，而不是实测？**

因为发布前不该花时间测速，而且测出来的数只代表你这一条线路。26 KB/s 是国内直连 GitHub 的经验值，300 KB/s 是国内镜像的经验值。两个都算一遍，才知道该不该拆包或给镜像。

## 和发布闸门的关系

这套判定最早是给每个仓库装的 `gate.ps1`（11 项检查，推 tag 时 CI 跑同一份）。
问题是 PowerShell 只在 Windows 上跑得舒服，社区里要复用得让用户装 pwsh。

所以抽成一个 Python CLI：判定不变、输出更像体检报告、任何平台一条 `pip install` 就能用。
仓库里的 `gate.ps1` 仍然在跑——它是发版闸门，这个是推送前的手电筒。

## 已知限制

- **只扫 git 已跟踪的文件**。`git add` 之前的新文件不在范围内。
- **单文件超过 4 MB 不扫内容**，只算体积（避免扫二进制卡住）。
- **规则偏保守**。高置信度令牌才报，宁可漏报也不误报。
- **Windows 用户目录之外的自定义目录不会自动认**，要用 `--deny` 补一条。
- **体积估算是常数**，不是你的实测网速。
- **不检查 git 历史**。已经提交过的秘密，删掉文件也还在历史里；这种情况要 `git filter-repo`。

## 许可证

[MIT](LICENSE)