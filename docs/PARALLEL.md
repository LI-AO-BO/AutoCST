# 在多个可见窗口分开计算一组工况

更新于 2026-12-16。这个 Python 接口面向可信的本机建模程序，适合一次提交 1 到 6 个短频域任务。原有队列和双周期单元模板保持原有行为。

## 确定一次开几个窗口

先单独运行一次预计最大的模型。从求解日志读取实际四面体数、方程求解峰值内存和墙钟时间。改变边界、空气距离、网格密度、端口数量或场监视器会改变成本，特别要检查大模型。

1. 在每个窗口用 [Start-CstSession.ps1](SESSION.md) 的 -New -Visible 入口启动空白专用会话，记录进程号和完整创建时间字符串。确认本机支持所需的并发求解。
2. 按同时运行的最大任务数估算内存。预算需覆盖每路求解、进程内存和导出临时空间，并保留系统余量。多路 CPU 配额之和不能超过操作系统报告的逻辑处理器数。求解器可用的实际物理核心可能更少。
3. 比较相同模型和网格下的完整耗时、成功且证据齐全的工况数、峰值占用和最低可用内存。只看 CPU 瞬时百分比无法判断是否提高了吞吐量。若同一批快慢相差很大，可把高内存工况分开。

## 用两个独立进程检验传播方向

在仓库根目录运行。先用已核对的 pid 和 created 替换两个会话变量。脚本使用的内存估计仅为小同轴模型示例，按本机观测更新。CST 运行时保持正常窗口。

~~~python
from pathlib import Path
from hashlib import sha256
from autocst.fixtures import coax_job
from autocst.lanes import dispatch
from autocst.research_models import render_history
from autocst.research_service import ResearchService
from autocst.port_audit import read_ports

root = Path.cwd()
requests = []
sessions = [(pid1, created1), (pid2, created2)]
for port, (pid, created) in enumerate(sessions, 1):
    job = coax_job(sources=[port], cpus=4)
    job.update(cst_pid=pid, cst_creation_time=created)
    script = render_history(job)
    print(script)
    spec = {"objective": {"kind": "coax", "input": {"source": port}},
            "model": {"kind": "history", "fixed_parameters": {},
                      "lumped_elements": job["lumped_elements"]},
            "budgets": {"max_runs": 1, "max_total_solver_seconds": 600,
                        "max_run_solver_seconds": 600}}
    requests.append({"label": f"source-{port}", "spec": spec, "job": job,
                     "history_sha256": sha256(script.encode()).hexdigest(),
                     "reason": "Check the quarter-wave phase with each port individually"})
~~~

先检查上一步的建模历史。确认来源可信、参数和负载正确、端口与参考面相同、方向相反。摘要只绑定输入，无法判断 VBA 是否适合执行。只接受本地明确选择的 history 任务，接口未暴露在 MCP 上。脚本调用与其他程序不得占用同一个实例。

~~~python
work = root / ".autocst" / "groups"
work.mkdir(parents=True, exist_ok=True)
out = work / "coax-first-pair"
result = dispatch(root, out, requests, cpus=4, per_job_gib=1.5, reserve_gib=3)
print(result)
if result["all_completed"]:
    for case, source in zip(result["cases"], (1, 2)):
        store = ResearchService(out / case["label"]).store
        column = read_ports(store, case["run"], ports=2, sources=[source], frequency_ghz=10)
        print(column["source_ports"], column["s"], column["mesh"])
~~~

## 回看与中断

- 同一仓库的并发入口按进程号加系统文件锁，检查每个会话为空且创建时间匹配。全部任务准备成功、执行历史及工具代码校验一致、剩余资源通过复查后才开始提交。每路独立保存工具源文件、运行数据库和工程目录。并发数与窗口数量相同，实际求解阶段是否重叠以各自日志为准。
- intent.json 保存计划与资源估计。submitted.json 记录全部已提交的运行编号。各路 binding.json 和 end.json 是逐个登记的启动和结束记录。resources.csv 每两秒采集整机 CPU、可用内存和磁盘余量，短时峰值可能漏采。运行前的容量检查无法预留系统资源。outcome.json 中的完成只代表工具状态，需要继续核对端口、曲线和数值误差。
- 输出目录不能复用。中断后先看 interrupted.json 和各实例记录，检查各自的研究数据库、准备状态、原进程创建时间和求解日志。可能只有部分任务已提交或正在运行。对原任务按[恢复说明](event-recovery-review.md)检查，不要直接换一个目录重复发送。
- 已在 CST Studio Suite 2025.2 上完成六个独立可见会话的短频域任务。任务越多耗时未必越短。重算网格、建模、导出和磁盘竞争都应计入。该操作只验证这台机器上的并发执行路径，不代表所有许可、机型和几何都支持相同设置。

## 核对实际重叠时间

在已写完 outcome.json 的分组上离线执行，不需要连接 CST。

~~~powershell
.\.venv\Scripts\python.exe -m autocst.throughput .autocst\groups\coax-first-pair
~~~

先看总任务数与完成数，再读整组耗时和每小时折算的完成数。计算折算值用的是整批墙钟时间，包含建模和导出。准备失败的任务保留在清单里，不贡献完成数。一次短任务的折算值不能预测长期吞吐量。

- `native_wait` 汇总本机阻塞式求解调用的时间区间。先核对调用和返回的绑定编号，再算同时在等待的路数。
- `log_span` 用通过摘要校验的求解日志，逐个读取带时区的求解开始、后处理结束时间，按原生日志的秒级分辨率计算。该时段还含建矩阵与后处理，不能把它当作每个核心的纯计算时间。某个已完成任务缺少唯一的一对时刻时，整批此项保留为空。
- `seconds_by_active` 的键为同时进行的路数，值为相应秒数。相接的两个区间按先结束再开始处理。至少两路重叠的总时长见 `parallel_s`。
- `machine` 使用整机采样。平均值为采样均值，最高值与最低内存只代表采样时刻。不要从 CPU 百分比推断全部线程持续满载，也不要用一批并发量不同、模型也不同的算例直接算加速比。

## 大模型的单次前台求解

大板先单独求解，再根据实测峰值决定是否增加并发。Windows 的可用物理内存和系统还能承诺分配的内存可能差很多。后者用 `GlobalMemoryStatusEx` 给出当前进程可用的提交余量。还要检查工程所在盘的剩余空间。把这三项和求解耗时一起记录。

`autocst.guarded_run` 适用于已确认由调用者独占的本机可见会话，每次都在新目录中创建、保存并激活独立的 `project.cst`。调用方负责准备模型、持有会话锁、核对现有工程、保存结果、检查求解日志并关闭自己的工程。对于经过 ResearchService 登记的任务，继续使用原有队列。下面的接口不插入队列，也不接管正在运行的求解。

~~~python
from autocst.guarded_run import resources, solve_new

print(resources(run_directory))
receipt = solve_new(de, project, binding, timeout_s=3600,
                    ram_gib=3., commit_gib=2., disk_gib=4.)
~~~

`binding` 必须含已核对的 `cst_pid`、`cst_creation_time` 和 `project_path` 绝对路径。保留调用前的原生状态和首次发起记录。同一窗口前一项工程的成功标记可能仍然存在，所以还要核对结果树发生了什么变化。

划分网格后，即使没有激励求解，CST 2025 也可能在 `1D Results\Materials` 下生成表面阻抗和介电参数曲线。启动前只允许该分支已有条目，将它们写入 `start_intent.json`。其余一维结果分支仍会阻止启动。完成时要求原生状态为成功，并且材料分支以外出现新的下级结果项。单独的材料曲线或一级目录不能触发成功。核对 `solver_return.json` 中的条目数量和首个路径后，还要用实际激励、网格、日志、功率和所需曲线验证求解内容。

求解时接口每轮间隔约一秒，原生调用会进一步增加间隔。达到任意限值时写入 `limit.json`，再次核对进程和工程身份，只向本次仍在运行的求解发出正常中止请求。读取 `limit_return.json` 确定中止请求是否发出及返回时是否还在运行。若身份丢失、原生接口失去响应或出现突发分配，无法保证及时中止。接口不杀进程，不自动重试。每个尝试目录都要保留。

### 选择如何启动

在调用前确定 `method`。三种入口共用一个独占的 `start_intent.json`。如果启动抛出异常，保留目录，核对当前工程、原生消息、进程和求解日志后再决定后续处理。不可在同一工程接着换一种入口重新提交。

| `method` | 调用和完成判据 |
|---|---|
| `"start_solver"` | 默认异步调用。轮询至空闲，再核对原生成功状态和新增结果。 |
| `"run_solver"` | 等待 `Model3D.run_solver` 正常返回，再核对空闲、原生状态和新增结果。 |
| `"FDSolver.Start"` | 限于高频频域求解器。固定宏保存在 `solve.vba`，要求 CST 返回整数 1，再核对空闲、原生状态和新增结果。 |

后两种入口用后台线程采样本机资源。主线程持有原生连接，后台只在触及限值时尝试连接原进程，按完整路径重新找到本次工程。不会向其他标签、其他窗口或复用相同进程号的新实例发送中止。阻塞调用期间 `resources.csv` 的 `running` 列留空，表示没有从同一连接轮询求解状态。程序返回后核对 `solver_return.json` 中的 `completed_native_wait` 和实际求解日志。中止调用返回时有可能仍在收尾。再次确认该工程空闲，才能保存现场或操作下一项。

~~~python
with de.quiet_mode_enabled():
    receipt = solve_new(de, project, binding, timeout_s=3600, method="FDSolver.Start")
~~~

示例在一次调用内使用 CST 自带的消息处理模式，然后恢复原状态。调用方需要先确认工程允许采用默认应答，并把相关消息保存下来。窗口显示、前端许可和求解许可仍由 CST 管理。若需要人工响应，应由操作员处理。

### 先测 Python 本身的提交量

如果建模脚本只做小矩阵计算，额外的数值库线程有时会预留较多内存。可在求解器空闲时用当前 Python 环境运行一次 [调度脚本内存对照](../integration/controller_memory.py)。

~~~powershell
.\.venv\Scripts\python.exe -B integration\controller_memory.py
~~~

两次测量依次在新进程中进行，不连接 CST。第一次继承当前设置，第二次仅对子进程设置 `OPENBLAS_NUM_THREADS=1`。分别在导入 NumPy 前、导入后和解一次 64 阶单位矩阵后，读取进程线程数、驻留字节和可用的私有字节计数。Windows 上的 `private_delta_mib` 是两次计算后私有字节的差额，按 MiB 显示，正值表示第二种设置预留较少。缺少计数时结果为 `null`。这项测量只涵盖 Python 和一个简单算例。它不测整机提交峰值，线程数也包括 Python 进程的其他线程。

若差额明显，在导入 NumPy 及相关库之前，只给相应的 Python 进程设置变量。可以把下面两行放在专用调度脚本的开头。

~~~python
import os
os.environ["OPENBLAS_NUM_THREADS"] = "1"
~~~

这条提示对已启动并独立连接的 CST 前端没有影响。由该脚本新建的子进程可能继承变量。其他线性代数后端可能忽略它。保留 CST 自身的求解器核数设置，复查实际耗时、物理内存、剩余提交量和结果。若大矩阵运算本身是瓶颈，要另测限制线程造成的时间代价。
