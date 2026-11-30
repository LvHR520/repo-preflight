# 更新日志

格式参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，版本号遵循[语义化版本](https://semver.org/lang/zh-CN/)。

## v0.1.0 - 2026-11-30

### 新增

- `repo-preflight <路径>`：一条命令跑 13 类检查，输出「通过 / 提醒 / 阻断」。
- 泄露检查：GitHub 令牌、`sk-` 密钥、AWS key、私钥块、三平台用户目录路径；报告里的值一律打码。
- 换行检查：`.ps1/.psm1/.vbs/.bat/.cmd/.reg/.inf` 里出现纯 LF 行即阻断，并检查 `.gitattributes` 是否锁死 `eol=crlf`。
- 入库检查：`models/`、`*.log`、`__pycache__`、`.venv` 阻断；二进制和超大文件提醒。
- README 检查：首屏四件套（一句话、快速事实、快速开始、图）、本地链接与图片死链。
- 安装检查：解析 `pyproject.toml` / `package.json`，命令行入口指向不存在的模块直接阻断。
- 体积与下载时间：按直连 26 KB/s、镜像 300 KB/s 双算，超 5 分钟时看 README 有没有镜像链接。
- `--release` 发版模式：缺演示图、README 首屏不全从提醒升级为阻断。
- `--json` 给 CI 用；`--quiet` 只显示问题；`--deny` 补姓名/学号等自定义敏感词；`--exclude` 跳过路径。
- 退出码语义：`0` 干净 / `1` 有阻断 / `2` 用法错误。
- 39 项单元测试，Windows 与 Linux 双平台跑。
- `examples/demo.py`：现场生成坏仓库和干净仓库，README 的 GIF 由它产出。

### 说明

- 只扫 git 已跟踪的文件；不是 git 仓库时扫全部文件。
- 单文件超过 4 MB 不扫内容，只算体积。
- 只报告，不修文件。