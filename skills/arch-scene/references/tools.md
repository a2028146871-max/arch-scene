# 可执行工具

## 从哪里启动

这是 Python 3.10+ 标准库脚本，建模与渲染由 Blender 的内置 Python 执行。在 Windows 和 Blender 4.5 LTS 下验证过。工程操作可离线执行。资料检索由 Codex 在会话中按 [查找与核验](research.md) 完成，运行本脚本不会自动访问网站。Windows 示例，替换项目路径即可。

```powershell
$skillsHome = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $HOME '.codex' }
$tool = Join-Path $skillsHome 'skills/arch-scene/scripts/scene.py'
$project = Join-Path $HOME 'BlenderProjects/我的新项目'
py -3 -X utf8 $tool init $project
```

在 macOS 或 Linux 上可使用以下命令。若 Skill 安装在项目内，改用实际的脚本路径。

```sh
tool="${CODEX_HOME:-$HOME/.codex}/skills/arch-scene/scripts/scene.py"
project="$HOME/BlenderProjects/我的新项目"
python3 -X utf8 "$tool" init "$project"
```

找程序的顺序是 `--blender`、环境变量 `ARCH_BLENDER`、项目 project.json、Skill 根目录 local.json、PATH、常用安装路径。处理他人提供的工程前，核实项目配置中的可执行文件路径，必要时用 `--blender` 指向本机可信的 Blender 程序。显式指定只影响当次，长期迁移需同步更新项目配置。AUTO 会探测 Cycles 设备，优先 OptiX；驱动在渲染时失败则检查日志，用新批次显式选 `--device CPU` 测一帧。不要把探测到设备描述成已经加速成功。

`init` 建立分区、简报、00_简报/资料来源.md、项目规则和 project.json，已有同名文件保留。在独立的 06_报告/自检 下保存、重开并实渲测试工程，重复运行时另存自检版本。它不创建正式主场景。建立主场景时将 .blend 写入 03_工程，并将相对路径填入 project.json 的 blend 字段，或用 `--blend` 指定其他版本。用户只要初始化时到此即可。

## 检查和渲染

```powershell
py -3 -X utf8 $tool check $project
py -3 -X utf8 $tool render $project --preset draft --batch 白模01 --frames 1-3
py -3 -X utf8 $tool render $project --preset look --batch 主景01 --frames 1
py -3 -X utf8 $tool render $project --preset look --camera 'B_廊下回望' --batch 反向01
py -3 -X utf8 $tool render $project --preset proof --batch 试片01 --frames 1,12-15,24
py -3 -X utf8 $tool render $project --preset final --batch 细节01 --roi 0.31,0.25,0.63,0.67
py -3 -X utf8 $tool estimate $project --batch 试片01 --count 240
py -3 -X utf8 $tool missing $project --batch 试片01 --frames 1-24
```

这些命令分别举例，镜头名、真实帧范围和批次须按项目取值。用 check 报告取得相机列表。帧号支持单帧、闭区间、逗号组合。局部框以整幅画面左上为原点，按左、上、右、下的归一化坐标传入，输出裁切范围。样帧不满意先改模型，不拼补未经比较的局部图。

|预设|引擎和默认宽度|用途和输出|
|---|---|---|
|draft|Workbench 960|04_预览，PNG 白模或物体色，先看构图、运镜|
|look|Cycles 1280，16 采样|04_预览，AgX PNG，先看材质和光线|
|proof|Cycles 1920，64 采样|05_成片，线性半精度 OpenEXR|
|final|Cycles 3840，128 采样|05_成片，线性半精度 OpenEXR|

保持场景宽高比、帧率、帧号和相机动画。竖屏如需 1080×1920，在 9:16 工程传 `--width 1080`。可用 `--samples` 覆盖 Cycles 采样。按需保留自定义引擎或色彩管理时，另做专用脚本。工具按活动场景逐帧执行，不导出视频、音频或合成器的附加文件，关闭 VSE 和多视图。它不会保存对源工程的渲染设置改动。需要依赖自定义自动执行脚本时先查清脚本用途及环境。

## 检查结果如何用

- `06_报告/环境.json` 留存初始化实测。`上次检查.json` 与 `运行/*.result.json` 记录体检、载入和总耗时、每帧耗时、基础面数、工程文件大小、贴图、重复网格、修改器、缓存、依赖、渲染设置与增量。`.log` 是原始 Blender 输出。
- 独立面数只算一次每个网格，放置面数按场景中网格对象累计，均不展开修改器、几何节点、毛发和集合实例。重复候选只对比坐标和拓扑。贴图为单份 RGBA 近似。超大几何跳查、外部缓存、UDIM 或序列另行记录并手核。颜色不同、未使用或有增长均不直接删除。增幅提示线 35% 仅用于定位异常。
- Windows 峰值工作集来自进程计数器。机器 RAM 可用值、首张 NVIDIA 卡的显存是系统范围采样，可能漏掉短峰值，不能当作本任务独占。不可得时留空。若有同批 Windows 工作集实测，批量续渲前核对可用 RAM 能否容纳峰值并另留 512 MiB。系统可用内存低于 0.5 GiB 或首卡空闲显存低于 512 MiB 时提示复核。这是本机工具的预留量，不能保证避免所有尖峰。每次评估线程与磁盘余量，同用户同一临时目录的本工具串行运行；其他程序需另查。
- 缺外部依赖、非法变换、指定相机无效、批次参数冲突、空间不足等会停止。自检目录和报错的工程不更新正式比较基准。体检不替代实渲。脚本退出码 0 通过，2 为执行失败或阻断，3 为 missing 找到缺失或损坏帧。

## 断点和回滚

按工程版本、镜头、区域及参数命名独立批次，名字用中文、字母、数字、下划线或短横线。批次记录在 06_报告/批次。重复同一命令只算所请求范围里缺失或内容校验失败的帧。发现损坏先旁存 .bak，再替换。批次有未登记同名帧时先核对。检查器按输出指纹验证已有帧，不等同于核对工程的艺术正确性。

修改工程、脚本、相机、预设、外部依赖或缓存后换新批次。外部文件仅核对路径、大小和修改时间，目录缓存、序列和 UDIM 需手工确认。受影响的帧单独重算，后期按版本清单组合。不要用同名旧帧冒充已更新内容。

超过 12 帧的批次先在相同设置下测少量代表帧，再请求完整范围。draft 和 look 的短预演自主推进，proof 与 final 超过 12 帧时有误操作保护，获准后才加 `--approved`。任何实际长渲即使帧数少，也先确认。不要拆批绕过决定。
