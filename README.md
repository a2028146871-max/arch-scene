# 建模与渲染 · arch-scene

一个用于 **Codex 和 Blender** 的中文 Skill。给它建筑名称、参考图纸或一段场景设想，Codex 会整理建模依据、搭建可编辑场景，再用多个机位的实渲图检查空间、材质和光线。

![栖月水院的月洞门、临水廊道和石桥](docs/images/courtyard.jpg)

*原创场景「栖月水院」。从临水步道看向月洞门，检查门洞、远山与倒影的构图。*

## 试一句

```text
$arch-scene 复刻重庆工程职业技术大学江津校区。先查校园总图和公开实景，
核对北门、芳草湖与图书馆的位置。给我一个可编辑的 Blender 工程和三个机位的预览。
```

| 校区鸟瞰 | 芳草湖与图书馆 |
| --- | --- |
| ![校园建筑和道路的整体布局](docs/images/campus.jpg) | ![从芳草湖对岸看图书馆](docs/images/library.jpg) |
| 检查楼群、道路与水系的位置 | 检查立面比例、玻璃反射和岸线 |

两图来自同一份 Blender 校园模型。树木、地形和部分尺寸按公开资料推定。仓库只附示例图。

## 安装

1. 下载本仓库并解压。将 `skills/arch-scene` 整个目录复制到用户的 Codex 技能目录。使用独立安装包 `arch-scene.zip` 时，直接解压到技能目录即可。
2. 默认入口是 `~/.codex/skills/arch-scene/SKILL.md`。如果设置过 `CODEX_HOME`，入口是 `$CODEX_HOME/skills/arch-scene/SKILL.md`。已有同名版本时，请先备份自定义内容。
3. 重新打开 Codex，在新会话输入 `$arch-scene`，或在技能菜单选择「建模与渲染」。

也可在下载的仓库根目录运行以下命令。目标目录已存在时，命令会停止。

**Windows · PowerShell**

```powershell
$base = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $HOME '.codex' }
$dest = Join-Path $base 'skills/arch-scene'
if (Test-Path -LiteralPath $dest) { throw '已安装同名 Skill，请先备份。' }
New-Item -ItemType Directory -Path (Split-Path -Parent $dest) -Force | Out-Null
Copy-Item -LiteralPath './skills/arch-scene' -Destination $dest -Recurse
```

**macOS 或 Linux · 终端**

```sh
dest="${CODEX_HOME:-$HOME/.codex}/skills/arch-scene"
if [ -e "$dest" ]; then
  echo "已安装同名 Skill，请先备份。"
else
  mkdir -p "$(dirname "$dest")" && cp -R ./skills/arch-scene "$dest"
fi
```

## 第一次运行

- **只查资料**时直接在 Codex 发出请求。只给名称时，Codex 会在具备联网检索能力的环境中查找公开资料。若指定「只用我的材料」，就只使用所给范围。
- **建模或实渲**需要 Python 3.10 以上和 Blender。已在 Windows、Python 3.12、Blender 4.5.2 LTS 下实测。命令行工具只依赖 Python 标准库，`bpy` 由 Blender 提供。可以使用 CPU。
- 如果 Blender 安装在自定义位置，把环境变量 `ARCH_BLENDER` 设为可执行文件的完整路径。打开外来项目时，先检查 `project.json`，必要时用 `--blender` 显式指定可信程序。

安装后可先在 Codex 运行一次小测试。

```text
$arch-scene 在新目录「第一次试渲」里初始化项目。验证保存、重开和 CPU 试渲，
给我看自检图，暂时不建正式模型。
```

自检图保存在项目的 `06_报告/自检/` 下。正式制作时，Codex 会在 `00_简报/` 记录来源和假设，将可编辑工程放在 `03_工程/`，预览放在 `04_预览/`，最终输出放在 `05_成片/`。正式长渲前先用代表帧估算时间和磁盘用量。

## 常用任务

| 目的 | 可以这样说 |
| --- | --- |
| 考证历史建筑 | `$arch-scene 查圆明园海晏堂西立面，区分有依据和需要推定的部分，先不建模。` |
| 只使用自己的图纸 | `$arch-scene 只用我提供的总平面和立面图，搭建教学楼白模，标出没有尺寸的部分。` |
| 创作现代场景 | `$arch-scene 做一座山坡上的清水混凝土美术馆，入口朝西，从坡道与天井各试一个机位。` |
| 检查动画 | `$arch-scene 核对现有批次的第 1–120 帧。列出缺失或损坏的帧，保留已经完成的部分。` |

## 脚本与文档

Codex 负责理解需求、查证资料和编写具体场景的建模代码。`scene.py` 提供项目初始化、工程检查、渲染、估时和补帧。直接运行 `init` 只会生成测试工程。视频剪辑、声音与编码需要另行处理。

- [工作流入口](skills/arch-scene/SKILL.md) · [资料查证](skills/arch-scene/references/research.md) · [海晏堂案例](skills/arch-scene/references/haiyantang.md)
- [工具命令和预设](skills/arch-scene/references/tools.md) · [渲染与归档](skills/arch-scene/references/render.md)

维护者可以在仓库根目录运行 `python3 tools/package.py --check` 检查文件与相对链接，运行 `python3 tools/package.py` 生成 `dist/arch-scene.zip`。Windows 可用 `py -3 -X utf8` 替代 `python3`。若已有同名输出，用 `--out` 选择新文件。打包脚本只收录 Skill 所需的 12 个文件。
