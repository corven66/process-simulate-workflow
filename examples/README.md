# 练一次接单、故障定位和放行

这里是虚构的“蓝色衬套装盒”工单。没有真实客户、商业模型、PS 工程或 PLC 连接。全部坐标和信号均由 `demo.py` 生成。演练只验证流程和检查器。

## 看懂同一张单

离线打开仓库根目录的 `index.html`，点“填入示例”，也可以导入本目录的 `brief.json`。核算包含资料、工站、联动与整理四项。内部金额 1,230 元，独立填写的对外报价 1,280 元。这是演示用数值，不代表市场定价。

工件先停在左侧，1 秒时由夹爪接管，2 秒经过抬升点，3 秒落在右侧，4 秒仍应保持不动。图 A 有三个输入，分别代表托盘、夹持和到盒状态。控制器模式标为本地软件控制器演练。

## 生成样本并检查

在仓库根目录打开 PowerShell。练习目录必须尚不存在。下次练习可以换名字。

```powershell
$flow = "skills/process-simulate-workflow/scripts/psflow.py"
$ok = "../LAB07-good"
$bad = "../LAB07-bad"
python examples/demo.py $ok
python $flow quote $ok
python $flow check $ok
python examples/demo.py $bad --fault missing address stuck jump owner slip drift gap extra
python $flow check $bad
```

| 故障参数 | 预期提示 | 先去查哪里 |
|---|---|---|
| `missing` | IO_COUNT | 约定三个点，表里只有两个 |
| `address` | PS_ADDRESS、IO_INTERNAL | 内部检测器误启用，地址只有 I |
| `stuck` | IO_EDGE | B2 回读一直为 0 |
| `mismatch` | IO_CHAIN | B3 的控制器回读未跟随。单独测试，不与删除 B3 的 missing 合用 |
| `jump` | MOVE_JUMP | 1.4 秒时 Z 突跳 |
| `slip` | MOVE_SLIP | 1.8 秒时相对夹爪滑移 2 mm |
| `owner` | MOVE_PARENT | 2.2 秒时工件挂到错误父级 |
| `gap` | GAP_LOW | 2.4 秒时测距仅 2 mm |
| `drift` | MOVE_PARK | 3.6 秒时已释放工件再次移动 |
| `extra` | DELIVERY | 文件夹里出现未约定的文件 |

## 候选包和复测

```powershell
python $flow pack $ok
$trial = "$ok/releases/LAB07-R01"
python $flow verify "$trial/LAB07-R01.zip"
python $flow release $ok
```

此时 `release` 应拒绝放行，因为没有第二次复测的记录。打开 `clean/操作说明.txt` 和 `clean/测量摘要.csv`，实际清点行数。把观察结果写入 `proof/复测.txt`。编辑 `reopen.json`，保留 ZIP 摘要，填写以下内容。

| 字段 | 填什么 |
|---|---|
| `tested_version` | 本次实际使用的查看程序与版本 |
| `entry` | 从哪个文件开始打开 |
| `observation` | 读到了哪些点、行数和验收结论 |
| `proof` | `复测.txt` |
| `result` | 确认正确才填 `PASS` |

再执行 `python $flow release $ok`。演练只会生成 `example-only/`。若改动原工单的证据或交付内容，旧包会被拒绝。不要将演练证据用于生产订单。

## 换成真实工单

从“新建空单”开始，关闭演练标记。按 [命令手册](../skills/process-simulate-workflow/references/commands.md) 用 `new --brief` 建单。真实工单默认全部人工项为 TODO。用独立设计配置轨迹，用 PS 和控制器的实际回读替换演练数据的来源。先试验最小闭环，修正后重采，再进行整线、视频、文档和新目录复验。
