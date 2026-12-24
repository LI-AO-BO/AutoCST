# 专用会话和单次求解

更新于 2026-12-24。适用于 Windows、CST Studio Suite 2025 和本仓库的 Python 环境。

第一次接入一台电脑，先用空波导校准。它有已知的传播规律，能发现长度、频率、单位、端口和求解器设置上的问题。再给波导加一个已知 RC 负载，检查端点、电压电流和耗散。两项完成之后再换成研究对象。

## 先检查，再复用

同一个专用 CST 窗口可以连续做多项任务。下面的第一行仅读启动条件，第二行在**第一次**申请一个新窗口并给它起名，第三行在换了终端、助手重启或下一批工作开始时查回原窗口。已有专用实例时，用 `-CstPid` 加 `-Remember bench` 代替第二行。

```powershell
.\Start-CstSession.ps1 -Preflight
.\Start-CstSession.ps1 -New -Visible -Remember bench
$session = .\Start-CstSession.ps1 -Resume bench | Out-String | ConvertFrom-Json
```

- `blocked=true` 表示已知的管理员运行标记会挡住当前进程直接新建。CST 可能已经在运行，此时仍可按名检查。许可证和其他启动条件不能靠这一项排除。Windows 的[提权确认](https://learn.microsoft.com/zh-cn/windows/security/application-security/application-control/user-account-control/how-it-works)由系统处理。程序不会点击安全桌面或改动权限。
- 名称使用 1 至 48 个英文字母、数字、连字符或下划线，以字母或数字开头，大小写等价。只在当前工作副本的 `.autocst/` 保存进程号及创建时间。名称不随代码上传。每次重连都现场查询工程数和静默模式，不沿用旧值。即使进程号被 Windows 重新分配，旧名称也不会选中新进程。
- `empty_session=false` 表示仍有工程，保留现场。重连仅检查原进程，不会恢复或重复提交求解。检查超时、窗口已关闭或电脑重启时均不会自动启动。先查原作业及文件。确认需要新实例时显式使用 `-New` 和新名称。
- Python 和 MATLAB 可调用同一命令行。依次使用 `research session --preflight`、`research session <pid> --remember bench` 和 `research session --resume bench`，前面加 `python -m autocst`。现有按进程号检查的命令保持可用。

## 选定实例

在仓库根目录执行。首次使用先运行 `.\setup.ps1`。前台模式不需要安装计划任务。

```powershell
$python = '.\.venv\Scripts\python.exe'
$session = .\Start-CstSession.ps1 -New -Visible | Out-String | ConvertFrom-Json
$session
& $python -m autocst research session $session.cst_pid --creation-time $session.cst_creation_time
```

如果已打开专用实例，用 `.\Start-CstSession.ps1 -CstPid 12345` 替换第二行，数字换成本次实际进程号。MCP 的 `cst_inspect_session` 提供同一只读检查。返回的创建时间始终以字符串传递，转成双精度数可能丢失精度。

- `-New -Visible` 启动一次 64 位主程序并显示普通窗口，便于跟随建模和求解过程。省略 `-Visible` 会隐藏窗口。两种方式都遵循系统的权限确认。自动发现列表为空时仍可对指定进程调用 `DesignEnvironment.connect(pid)`。不会切换到列表中的其他实例。脚本不更改注册表、兼容设置或权限。
- 探针仅读取连接状态、工程数、静默状态和本地结果库版本。单次原生调用由独立 Python 进程限时。新实例就绪前允许多次探测。超时后先检查原实例、系统确认与许可证对话框，用同一个 PID 重试探测。连接成功不能证明具备求解许可。
- 已有工作重启后，用新会话准备新任务。恢复原任务要核对原进程创建时间、工程路径与原始收据。脚本不会关闭 CST。使用结束后确认该实例已无未保存工程，再正常关闭。

## Python 跑一次 WR90

在仓库根目录的虚拟环境中运行以下 Python 代码。把示例中的两个值替换成上一步的原始返回值。每次完整执行会创建新实验。若中途断开，先用已打印的运行编号恢复。

```python
import json
from pathlib import Path
from autocst.research_service import ResearchService

api = ResearchService(Path.cwd())
session = api.inspect_session(12345, "123456789000000000")
if not session["empty_session"]:
    raise RuntimeError("Use a dedicated empty CST instance")
job = json.loads(Path("examples/wr90.json").read_text(encoding="utf-8"))
job.update({key: session[key] for key in ("cst_pid", "cst_creation_time")})
experiment = api.create_experiment({
    "objective": {"kind": "wr90_te10_analytic_check"},
    "model": {"kind": "waveguide", "fixed_parameters": job["parameters"]},
    "budgets": {"max_runs": 1, "max_total_solver_seconds": 300, "max_run_solver_seconds": 300}
})
prepared = api.prepare_job(experiment["experiment_id"], job, {"reason": "Check TE10 dispersion"})
print(prepared["review"], flush=True)
run = api.submit_job(prepared["prepared_id"], "te10-baseline-1")
print(run["run_id"], flush=True)
finished = api.run_one(run["run_id"])
if finished["state"] != "completed":
    raise RuntimeError(finished["phase"])
print(api.run_results(run["run_id"])["result"]["numerical_validity"])
```

`research run-one <run_id>` 与 `api.run_one` 是同步接口，会占用调用端直至得到结果或明确的异常状态。后台模式继续用常驻 Runner 与完成事件，避免长时间占用 MCP 请求。两种模式共用进程锁，前台模式只认已指定的队首或已占用任务，不会跳过别的任务、启动下一批或自动恢复需要人工核对的任务。

如果调用端断开，先读 `research status <run_id>`。若仍有活跃 Runner，等待原任务。若 Runner 已退出，可重用同一编号执行 `run-one`。已完成、失败或取消的任务只返回记录。遇到 `needs_attention` 时检查历史和完成收据，按[恢复说明](event-recovery-review.md)核实原工程，避免重复求解。

## MATLAB 验证 RC 负载

```matlab
addpath('matlab')
report = verify_loaded_guide(12345, "123456789000000000")
```

传入本次空白实例的进程号和原始创建时间。脚本读取 `examples/lumped-waveguide-*.json`，运行一次时域仿真，检查数值结果并再次读取同一编号。调用整个示例会新建实验。单独重取旧结果可用 `autocst("research", ["results", runId])`。

## 一次实际验收

2026-12-14 用 CST 2025.2、Python 3.11.9 和 MATLAB R2025b 测试。官方发现列表为空时，用进程号直接连接成功。完成两次求解后，正常关闭了已清空的专用实例，再用 `-New` 验证了新实例启动和身份识别。

| 算例 | 单次求解结果 | 判断 |
|---|---|---|
| Python，WR90 真空波导，40 mm，8.2–12.4 GHz，401 点 | 扣除常相位后 TE10 相位均方根误差 0.3402°，最大功率平衡绝对误差 0.0003943 | 通过模板的五项解析检查 |
| MATLAB，同波导中央并联 50 Ω、0.2 pF | 401 点，10 GHz 插值透射相位 28.756°，幅值 0.78426，重复运行编号返回原时间戳 | 数值检查通过，示例的 −90° ± 5° 目标未达到 |

这些结果支持接口和本算例的数值检查。单次网格的数据不能证明收敛、其他模板的端口约定或硬件表现。工具测试另见 `python -m unittest discover -s tests`。原始工程、绝对路径与本地运行记录放在被 Git 忽略的 `.autocst/` 中。
