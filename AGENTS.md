# AGENTS.md

给编码助手读的项目说明书。人读的版本在 [README.md](README.md)。

## 这个项目是什么

一个零依赖的 Python CLI，发布前跑一遍：把「会让陌生人装不起来」的问题列出来。

单包 `src/repo_preflight/`，无框架、无构建步骤：

| 文件 | 职责 |
|---|---|
| `checks.py` | 全部判定逻辑，一个检查一个函数，返回一条 `Finding` |
| `cli.py` | 参数、排版、退出码 |
| `examples/demo.py` | 现场生成 `demo/broken` 与 `demo/clean`，README 的 GIF 由它产出 |

判定原则：**只报能落到具体文件/行的问题**，不猜、不评分、不修文件。

## 怎么跑起来

```powershell
$env:PYTHONPATH = 'src'
python -m repo_preflight .
```

装了以后是 `repo-preflight .`。

## 验证改动的命令

改完必须跑这几条，全部通过才算没弄坏：

```powershell
$env:PYTHONPATH = 'src'
python -m unittest discover -s tests -v      # 39 项单元测试
python -m repo_preflight --version           # 入口能起来
python -m repo_preflight .                   # 对自身仓库跑，应该 0 阻断
python examples/demo.py                      # 演示前提：期望退出码 1 和 0
```

第 3 条是自证：**本工具必须能干净地过自己这一关**。
第 4 条会真的写出 `demo/` 目录（已 gitignore），它同时也是 README 里 GIF 的来源。

## 不要动的地方

| 位置 | 原因 |
|---|---|
| `checks.py` 里 `"gh" + "_..."`、`BS`、`SLASHES` 的拆写法 | 整串写会导致工具扫自己时把正则源码当成真的令牌/路径，自检直接红灯 |
| `run_all()` 里 `CHECKS` 的顺序 | 报告顺序就是阅读顺序：先安全项，再结构项，最后发布项 |
| 退出码 `0/1/2` | 已经被 CI 和 README 承诺，改了别人接的闸门会静默失效 |
| `SKIP_DIRS` 里的 `.git` | 扫进 `.git` 会把索引和包文件当文本读，又慢又乱 |
| `_mask()` | 报告会被截图和转发，泄露值必须打码，不能为了好排查就全露 |

## 已知限制

- 只扫 git 已跟踪的文件；未 `git add` 的新文件不在范围。
- 单文件超过 4 MB 只算体积，不扫内容。
- 高置信度规则：漏报多于误报。
- 体积按 26 KB/s / 300 KB/s 两个常数估算，不是实测网速。
- 只读不写：不修换行、不删文件、不改 `.gitignore`。

## 提交前

- 不要提交 `demo/`、`__pycache__/`、`*.egg-info/`、`build/`、`dist/`
- 改行为要更新 `CHANGELOG.md`
- 改完 GIF 要重新生成（`python _factory\term2gif.py`，见仓库外产线）
- 发版：打 `v*` tag，CI 自动构建并发布到 Release
- 推送前跑 `pwsh ..\_factory\gate.ps1 -RepoPath .`