# 检查命令与证据格式

需要 Python 3.10 以上。脚本仅用标准库。视频流检查另需可用的 `ffprobe`。真实建站需要双方实际许可和相应的软件接口。脚本不会启动控制器或发送客户消息。

下例从仓库根目录运行，用 `python` 表示本机可用的 Python 3。安装为技能后也可以把 `$tools` 指向技能目录的 `scripts`。

## 1　接单

```powershell
$tools = "skills/process-simulate-workflow/scripts"
$flow = "$tools/psflow.py"
$job = "../orders/PS017"
python $flow new $job --brief "../PS017-R01.json" --source "../来图"
```

`--brief` 使用接单页保存的 JSON。`--source` 允许重复，只记摘要和相对名字，原始资料自行保管。工单放在资料目录与公开仓库之外。无接单页时用下面的方式建立空单。未给 `--points` 时点数按待核对处理，确认没有点位时注明 `--points 0`。

```powershell
python $flow new "../orders/PS018" --title "工作站" --code PS018 --mode advanced --points 8
```

| 位置 | 用途 |
|---|---|
| `internal/` | 原始需求、来源摘要、成本和四份模板。`quote` 读取 `estimate.csv`，空费率不自动估价 |
| `job.json` | 实际检查依据。填写目标版本、模式、图纸数量、交付文件、`criteria` 和轨迹计划 |
| `work/` | 工程和试验副本。保留原始输入与认可版 |
| `evidence/` | 图纸点表、回读、采样与人工证据。`review.csv` 的 proof 相对此目录 |
| `reports/` | 检查结论、资源详情、空模板和计划时刻。可重新生成 |
| `delivery/` | 只放约定的交付文件，使用相对路径和 `/` |
| `releases/` | 候选包、独立展开目录、复测证明、放行文件与留档记录 |

网页里的进度用于沟通。它不会自动把 `review.csv` 签成 PASS。建单后按 `job.json` 执行，页面不与工单目录双向同步。改要求时归档上一版并更新修订号，重新制定计划、重新采样。

```powershell
python $flow quote $job
python $flow plan $job
python $flow check $job
```

`plan` 更新 `reports/review.next.csv`、空白 CSV 和采样时刻。若验收要求已变，请先归档旧表，用新表替换工单根目录的 `review.csv`，逐项复核。`check` 输出 `reports/check.md` 与 `check.json`。返回 0 表示所配置的项目通过，2 表示待取证，1 表示有错或超限。命令参数写错也可能返回 2，先看终端提示。

## 2　信号

CSV 用 UTF-8，首行为英文列名，字段可写中文。点号、时间和带前导零的序列须保留文本形式，避免表格软件把 `010` 改成 `10`。

在 `job.json` 中填写 `point_count`，未确定时保留 `points_unknown: true`。定好数量再改为 `false`。直接 I/Q 接口设 `signal_method` 为 `direct`，`signals` 填 `{"point_count":3,"compare_all":true}`。如只做 PS 内部检测，或是共享点、DB 与非同名映射等本检查器不支持的接口，明确用 `manual`，在验收表附独立点清单和逐点实测，说明自动比对缺失的原因。

| `evidence/` 文件 | 表头 | 来源与含义 |
|---|---|---|
| `points.csv` | `point,source,detector,symbol,address,type,test` | 依据图纸独立制作。例 `B1,图A第1页,Sense_Tray,Tray,%I12.0,Bool,010` |
| `ps.csv` | `name,type,address,active,kind` | PS 实际回读，含内部信号和启用状态 |
| `plc.csv` | `name,type,address` | 控制器接口导出，例 `Tray,Bool,%I12.0` |
| `probes.csv` | `point,time_s,detector_value,ps_value,plc_value` | 分别采集三路已稳定的数值。同一点时间严格递增，每次触发和复位都留记录 |

```powershell
python $flow tia "$job/evidence/plc.csv" "../导出/输入.xml" "../导出/输出.xml"
```

`tia` 只读取含 `SW.Tags.PlcTag` 的变量表 XML，禁止覆盖已有结果。`compare_all` 默认为真，比较全部启用信号和控制器直接地址表。设为假只按约定符号配对，仍检查两边各自的地址格式和重叠。`detector` 与 `symbol` 相同表示直接信号，不同表示内部检测器与同名的外部地址变量分开。只对这种明确的两层结构检查内部源未外发。模拟量的 `test` 可填 `0|640|0`，这里比较相同原码，不做扫描对齐和工程量换算。

## 3　运动

`motion_method` 默认 `trace`。把下面的虚构示例放到 `job.json` 的 `motion` 字段，再按实际设计修改。也可运行仓库 `examples/demo.py` 查看完整工单。

```json
{
  "operation": "LAB_cycle",
  "duration_s": 4,
  "step_s": 0.2,
  "event_s": 0.025,
  "tol_mm": 0.2,
  "tol_deg": 0.3,
  "tracks": [{
    "name": "Sleeve",
    "max_mm_s": 150,
    "max_deg_s": 90,
    "bounds_mm": [[-10,-10,0],[200,10,120]],
    "targets": [[0,0,0,20],[2,90,0,60],[3,180,0,20]],
    "spans": [
      {"until_s":1,"mode":"park","at_mm":[0,0,20]},
      {"until_s":3,"mode":"held","parent":"Jaw","offset_mm":[0,0,-20]},
      {"until_s":4,"mode":"park","at_mm":[180,0,20]}
    ]
  }],
  "gaps": [{"a":"Jaw","b":"Fence","min_mm":12}]
}
```

- `park` 是无附着的静止状态，对照世界位置和起始姿态。`held` 按实际挂接父级和相对变换检查，建议提供 `offset_mm`。未给偏置时只检查相对首帧漂移。固定工具也可以在整个周期使用这个模式。
- `free` 是无附着的自由运动。每条轨迹要有独立参考位置。`targets` 的每行是 `[秒,X,Y,Z]`。`bounds_mm` 为世界坐标上下界。`gaps` 列出明确禁止接触的实际对象对。
- `plan` 会生成两侧加密后的时间表。每个时间每个目标对象一行，至少覆盖全部计划时刻。`poses.csv` 含 `time_s,object,parent,x,y,z,xx,xy,xz,yx,yy,yz,rx,ry,rz,rxx,rxy,rxz,ryx,ryy,ryz`。先填世界原点、局部 X 和 Y 轴在世界坐标中的单位向量，再填相对父级的同九项。无挂接时父级为空，相对数据等于世界数据。`gaps.csv` 为 `time_s,a,b,mm`。
- 取不到结构化数据时，只有在范围允许且人工证据可充分说明时才用 `manual`，写清原因和实测方法。已读出的异常仍应处理。避免将测距对象、速度和公差设为没有意义的数值。

### 选做整站清点，避免漏看静止部件

只读动态工件时，支架或工具可能根本不在采样列表里。真实建站优先把 `"assembly":{"count":12,"tol_mm":0.5,"tol_deg":0.3}` 加进 `job.json`，按装配清单填写实际数量与允许偏差。`plan` 生成 `assembly_plan.template.csv`。按独立设计或上一份已确认正确的原版填写 `evidence/assembly_plan.csv`。第一次建站先查图纸、全景和关键坐标，禁止直接拿待检工程自证正确。

- `--assembly` 读取 PS 物理树里能定位的 `ITxComponent`，回读到 `evidence/assembly.csv`。单独调用只看初始帧。若配置了 `motion`，需在一次回读中同时使用 `--assembly --motion`，逐个计划时刻取证。长周期项目按工序拆分，预留磁盘与采样时间。
- 以容器名与组件名共同识别对象。同一容器重名要先消歧。`kind` 为 PS 实际类型。`parent` 为实际挂接，若为子坐标系则包括组件与中间连杆，如 `RobotNorth/J6/TCP`。两个机器人的法兰可能同名。`visibility` 按软件实际枚举填。世界与相对坐标字段同位姿表。
- 设计表先写 `role`，回读表先写 `time_s`。其余列相同。`fixed` 逐帧核对父级、位置、姿态、可见性与类型。`moving` 要有同名运动轨迹。`tool` 表示刚性挂接的工具或随件的几何，核对父级与相对变换。`effect` 仅用于特效，检查初始状态与采样覆盖。所有角色核对初始位置与姿态。
- 脚本识别组件级偏移、漏件和额外组件。设备内部连杆、网格内部的几何、特效实际时序及连续碰撞仍要另验。不支持此接口时在人工装配项记录结构清点、视图和测量依据。

## 4　可选的 PS MCP 离线采样

本仓库不分发商业软件、实施插件或桥接程序。可选适配器面向支持 `--instance PID`、MCP stdio 和 `run_csharp` 的可信本地 TxTools 桥接。首次使用先审阅 `ps_capture.py` 和固定的 `readback.cs`。不要使用客户包中的未知可执行文件。其他接口请直接提供同格式 CSV。

1. 在私有目录复制研究和库。确保仿真与控制器断开、工作已保存。用本机支持的离线启动方式打开这份独立 `.psz`，进程启动参数须包含独立的 `offline` 参数和此文件的绝对路径，窗口标题中可见 `[文件名.psz]`。适配器不替你启动软件。
2. Windows MCP 读取 PID、标题、可见窗口和回零状态。确认研究、总操作与对象名唯一，当前时间为零且未在播放。适配器会依次跳转仿真时间，可能使软件显示已修改。只用可丢弃副本。
3. 按实际情况调用。示例变量替换成本机已核实的路径与 PID。只读信号时使用 `--signals`，有完整运动计划时使用 `--motion`，整站清点使用 `--assembly`，需要多项时组合指定。

```powershell
$env:PS_MCP_BRIDGE = "D:\受信工具\TxToolsMcpBridge.exe"
python "$tools/ps_capture.py" $job --pid 12345 --study "D:\测试副本\Cell.psz" --motion --offline-copy
```

4. 核实输出和回零，再执行 `check`。采样附带配置、研究文件和 CSV 的摘要。配置变化后应归档并重采。拒绝覆盖已有结果。适配器只回读离线 PS 场景与信号定义，不采集 Advanced 实时输入，不能替代 `probes.csv`。超时后先核实 PS 状态，再决定是否重试。

## 5　证据与打包

在接单页选择打包方式，或修改 `job.json` 的 `handoff` 字段。旧工单未填时默认 `standard`。新增检查项后先运行 `plan`，对照生成的 `reports/review.next.csv` 复核 `review.csv`。保留旧修订与原始证据。

| handoff | 对直接列入交付清单的 PSZ 做什么 | ZIP 中的清单 |
|---|---|---|
| `standard` | 检查独立内嵌，逐个生成单文件复测副本 | 包内 |
| `library` | 允许从 PSZ 同级目录解析相对库，清单须列全每个模型文件 | 包内 |
| `course` | 独立内嵌加三项包检查 | 仅在工单内保留 |

单独试查时，第一条按单发要求检查，第二条允许随包库。两者的区别见[实例匹配说明](portable.md)。`check` 会按工单自动选择。嵌套在其他交付 ZIP 里的研究需先解压单独检查。

```powershell
python $flow inspect "../试开/工程/Cell.psz"
python $flow inspect "../试开/工程/Cell.psz" --with-library
```

三项包配置示例，以下两项合并到实际工单中。

```json
{
  "handoff": "course",
  "deliverables": ["工程/Cell.psz", "任务书与说明书.docx", "固定机位.mp4"]
}
```

工程目录下只允许一个直属 PSZ，配套模型可另列 JT、XML、BMP 的相对路径。Word 检查压缩结构与正文条目，MP4 需要 `ffprobe` 读取到 1920×1080，三项模式下不能用 `manual` 跳过。固定机位、动作完整性、Word 图片和说明文字仍要人工核对。内部复盘、脚本和校验清单都不放进三项包。


`review.csv` 保留生成的编号与原条款。每行填写 `verdict` 为 `TODO`、`FAIL` 或 `PASS`。通过时填写 `proof` 及 `observation`，例如 `回放/抓取记录.txt` 和“第 2 件松爪后测得 Z 保持 72 mm，第二次启动仍正确”。脚本能查文件及填写完整性，无法代替人判断证据真假。

```powershell
python $flow inspect "$job/delivery/01_工作站.pszx" --json "$job/reports/package-first.json"
python $flow check $job
python $flow pack $job
```

- 对于 PSZX，`inspect` 读取含一份 `.psz` 和 `Library.zip` 的独立包。检查 `PmReferenceFile` 的相对引用、COJT 目录下 JT 和 TuneData、外部路径与压缩错误。只识别有限的未实例化原型引用链，列表仍需人工核对。未知包结构返回待核实。切勿用改扩展名伪造兼容性。
- 缺失资源优先补齐并重包。确属未使用的历史项，需先核对对象树及重开结果，再按单条记录到 `evidence/unused.csv`。表头用 `package,reference,reason,proof`，分别是包文件名、检查报告的相对引用、原因和独立证据路径。不能用它排除在用资源。
- 视频可在 `job.json` 的 `videos` 里按交付相对路径设置 `{"演示.mp4":{"min_s":40,"audio":"none","no_subtitle_track":true}}`。音轨可选 `none`、`required`、`either`。烧录文字、配音是否清楚、动作有无剪掉，需要回看。无探测器又有完整人工记录时，可注明 `{"manual":true}` 并在验收表注明限制。
- `pack` 通过才生成 `releases/工单号-修订号/`。标准包及配套库包的 `MANIFEST.json` 只包含工单号、修订、运行模式、演练标记和交付文件摘要。实际项目在 `clean/` 中按 [独立复测步骤](handoff.md) 打开。内置清单用于一致性核对，单独留存的整包摘要用于确认拿到的是同一版。
- 对独立 PSZ，另用新进程打开 `solo/<编号>/` 里的副本。关闭且不要保存改动。在 `reopen.json` 的 `solo` 对应文件项中分别填 `result`、`observation` 和相对 `proof/` 的证据文件名 `proof`。保持摘要原样。放行时再次检查副本与包内文件摘要、目录是否夹带文件、证据是否存在。用单独进程、隔离库、检查设备类型与完整播放由操作者执行并留证。
- 将真实复测文件置于同级 `proof/`，填写 `reopen.json` 的 `tested_version`、`entry`、`observation`、`proof`（相对 `proof/` 的文件名）和 `result`。只有目标条件实测通过才填 `PASS`，保留原 `zip_sha256`。

```powershell
python $flow release $job
# 标准包、配套库包
python $flow verify "$job/releases/PS017-R01/approved/PS017-R01.zip" --out "../独立复查-新目录"
```

`verify` 可加 `--sha256` 和先前独立留存的整包摘要。禁止覆盖已存在的解压目录。修改了工单、交付内容或原始证据后，旧候选包不得沿用，更新修订号重新验证。`release` 只在本地生成放行副本，发送和收款另行确认。

三项包验包时使用保存在工单里的原始 `baseline.json`，不要给客户补塞清单。基准文件和复测证据需单独保管。

```powershell
$stage = "$job/releases/PS017-R01"
python $flow verify "$stage/approved/PS017-R01.zip" --baseline "$stage/baseline.json"
```
