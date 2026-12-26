# Process Simulate 仿真接单工作流

从客户发来一张图，到对方拿到压缩包能按说明重播。这里有一套中文接单流程、一个离线接单页、一个可安装的 Codex 技能，以及能检查信号、动作和交付包的本地工具。

[**下载整套 ZIP**](https://github.com/corven66/process-simulate-workflow/archive/refs/heads/main.zip)　·　[虚构案例](examples/README.md)　·　[检查命令](skills/process-simulate-workflow/references/commands.md)　·　[客户模板](skills/process-simulate-workflow/assets)

## 先选交付方式

在接单页的“打包方式”里选一项。客户只说“我这边打不开”时，先看[换机排查与补发](skills/process-simulate-workflow/references/portable.md)。换夹具、改布局、调整堆叠或取消焊道显示时，按[改动影响表](skills/process-simulate-workflow/references/regression.md)确定重测范围。

| 交付约定 | 选择 | 放行前要做什么 |
|---|---|---|
| 单独给一份 PSZ 也能打开 | 标准包 | 对照实例 ID 检查内嵌资源，单独取出 PSZ，在空目录用新进程重开 |
| 工程和资源目录一起用 | 配套库 | 核对相对引用，按随包路径逐个检查模型，验证打开步骤 |
| 只收工程、说明书和视频 | 三项包 | 一个工程文件夹、一个 Word、一个固定机位 1080p MP4。内部清单留在包外，PSZ 也要单独重开 |

只想先检查一个文件时，在解压后的仓库根目录执行下面的命令。使用 Python 3.10+。脚本只读文件，实际播放要在 PS 里进行。

```powershell
python skills/process-simulate-workflow/scripts/psflow.py inspect "../工程/Cell.psz"
```

## 第一单怎么用

1. **谈需求和价格**　下载并解压，双击根目录的 `index.html`。点“填入示例”看一遍，再点“新建空单”。内部核算和对外报价分别填写。右侧能复制客户消息草稿。
2. **保存工单**　点“保存工单”下载 JSON。下次点“导入工单”继续编辑。页面在本机工作，无需服务器，不自动发消息或上传文件。关页前记得保存。完整 JSON 含内部记录，别发给客户。
3. **交给 Codex 制作**　按下文安装技能，把工单和来图放到私有工作目录。也可以直接给一句话，让助手先从现有资料里补齐清单。
4. **交付前复现**　核对图纸点数与软件回读，复测夹取、搬运、落座和第二轮。生成候选包，隔离原库后在新目录按说明再跑一遍。复测记录绑定实际交付包。

> **一次验收的关键**　客户要的结果、工程实际运行结果、视频里的效果、说明书中的步骤，四者要能逐项对应。缺少目标版本或实测证据时，明确写出未验证部分。

## 从询价到售后

```mermaid
flowchart LR
    A[来图与试开] --> B[范围与报价]
    B --> C[确认排期]
    C --> D[首件与点表]
    D --> E{实测合格}
    E -- 否 --> D
    E -- 是 --> F[多件与复位]
    F --> G[视频与说明]
    G --> H{新目录复现}
    H -- 失败 --> D
    H -- 通过 --> I[交付验收]
    I --> J[售后与复盘]
```

| 阶段 | 实际要做的事 | 可直接用的材料 |
|---|---|---|
| 询单、试开 | 理清客户究竟要自行播放、联动、视频还是教学，核对现有模型与版本 | [需求确认单](skills/process-simulate-workflow/assets/01-需求与确认.md) |
| 报价、排期 | 核工时、定范围、列交付物，区分原范围修正和新增工作 | [承接方法](skills/process-simulate-workflow/references/business.md) · [报价单](skills/process-simulate-workflow/assets/02-报价与排期.md) |
| 建站、首件 | Windows MCP 核实窗口和画面，PS MCP 核实对象、父级和运动 | [双 MCP 操作手册](skills/process-simulate-workflow/references/station.md) |
| 信号与联调 | 从图纸独立统计，逐点比对地址和类型，实测输入、输出与反馈 | [PLC 与传感器](skills/process-simulate-workflow/references/controls.md) |
| 整线、成片 | 连续运行、复位重播，核对视频首尾、声音、字幕、驱动方式 | [录屏与交付](skills/process-simulate-workflow/references/handoff.md) |
| 打包、验收 | 只带约定文件，独立解压，核实收件人入口和实际版本 | [打开与验收说明](skills/process-simulate-workflow/assets/03-打开与验收.md) |
| 修改、售后 | 复现第一处异常，保留认可版，按影响范围回归，再补一条测试 | [变更与售后单](skills/process-simulate-workflow/assets/04-变更和售后.md) |

## 最容易返工的四件事

| 风险 | 提前怎样发现 |
|---|---|
| 传感器漏点、接错 | 图纸、PS 检测器、启用信号和 PLC 表分开核。即使数量相等，也检查点号、位宽、地址和稳定回读。没碰到的限位单列测试 |
| 零件悬空、飞走 | 先核对整站组件，再在交接前后加密采样。查世界坐标、真实父级、夹持相对偏移、姿态、停放位置、速度和指定测距对，报告到对象和秒 |
| 客户看到的效果与视频不同 | 先约定原生播放、外部驱动、控制器联动或剪辑成片。文档明确实际打开入口、镜头与驱动差异 |
| 发错包、缺库、夹带内部文件 | 交付白名单、PSZ 实例和 PSZX 引用检查、文件摘要与新目录重开。候选包生成后，工单、原始证据或交付物变化须升版再验 |

## 安装 Codex 技能

将 `skills/process-simulate-workflow` 整个文件夹复制到自己的 `.codex/skills/` 下。Windows 在仓库根目录打开 PowerShell，已有同名技能时先比较版本。

```powershell
$dest = Join-Path $HOME ".codex/skills/process-simulate-workflow"
if (Test-Path -LiteralPath $dest) { throw "已有同名技能，请先比较版本" }
New-Item -ItemType Directory -Force -Path (Split-Path $dest) | Out-Null
Copy-Item -LiteralPath "./skills/process-simulate-workflow" -Destination $dest -Recurse
```

在能读取该技能的新会话中试一句。

> 用 $process-simulate-workflow 接这单。已有机器人和输送线，做衬套装盒。要能从 PS 打开重播，交付工程、无字幕视频和一页使用说明。先看资料，缺的关键条件集中问我，做好后换目录复测。

**已有私有经验库时**，技能会按本机 `$industrial-sim-rag` 的约定先检索同类项目、首条错误和老版本的验证边界，再处理本单。私有归档按本机已授权流程执行，发布前另造测试数据。该接口是可选扩展，仓库不含任何私有索引，也不依赖它运行演练。

安装技能不会自动配置 MCP。制作真实工程需要可用的 Process Simulate 和相应授权。读取本机窗口需要 Windows MCP，结构化读写需要适配的 PS MCP。PLC 部分按工单选择实际控制器及接口。仓库没有商业安装包、第三方模型、桥接二进制或客户源码。

## 不装 PS 也能试检查器

需要 Python 3.10+。以下是 PowerShell 命令，两个演练目录都需要是新目录。示例和数值全部虚构。

```powershell
$flow = "skills/process-simulate-workflow/scripts/psflow.py"
python examples/demo.py "../演练-正常"
python $flow check "../演练-正常"
python examples/demo.py "../演练-故障" --fault missing address owner jump drift
python $flow check "../演练-故障"
python -m unittest discover -s tests
```

第一单应为 `PASS`。第二单应为 `FAIL`，能看到少点、不完整地址、父级错误、位置跳变和松爪后漂移。`TODO` 表示仍缺证据。报告在各自的 `reports/check.md` 与 `reports/check.json`。详见 [从演练到真实工单](examples/README.md)。

**使用边界**　检查器只覆盖配置过的对象、时刻、接口与文件。离散采样不能排除全部碰撞，人工记录需要真实核验。跨版本兼容、Advanced 联调和连续运行要在目标环境实际复测。工作流用于离线与虚拟仿真，不做实机调试或安全验收。真实项目、报价、截图和日志请放在仓库之外。
