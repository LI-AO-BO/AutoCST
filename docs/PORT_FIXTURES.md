# 从端口校准到独立换向求解

更新于 2026-12-15。以下例子使用 Windows 上的 CST Studio Suite 2025、Python 3.11 和本仓库的研究接口。

先算一段真空同轴线。它的电长度等于四分之一波长，在正时谐约定下，理想传输相位为 −90°。从两个方向分别激励，核对日志、参考阻抗和复传输。再把中心导体断开，比较三端口外接负载与直接放入面元件的两个几何模型。间隙有自己的边缘场，理想串联电容公式只适合检查量级和符号。

## 生成和检查输入

在仓库根目录用刚刚核对过的[专用会话](SESSION.md)。保留创建时间字符串。以下代码段依次执行，第一段只生成历史。

~~~python
from pathlib import Path
from autocst.fixtures import coax_job
from autocst.research_models import render_history
from autocst.research_service import ResearchService
from autocst.port_audit import read_ports

api = ResearchService(Path.cwd())
job = coax_job(center_ghz=10, sources=[1], cpus=4)
print(render_history(job))
~~~

默认内导体半径 0.5 mm，外导体内半径按真空 50 Ω 公式计算。背景为理想电导体。波导端口在结构两端，参考面延伸为零。单模假设须结合频率、尺寸和求解器日志复核。native 参考阻抗来自各端口的实际曲线。高于截止的其他模式或复数参考阻抗需要另建分析。

## 提交一个已检查的任务

每次调用下段会创建一个新实验。将两个变量设为当前空会话的实值。要复核已有工程，直接使用原运行编号调用最后一段。

~~~python
def submit(job, pid, created):
    session = api.inspect_session(pid, created)
    if not session["empty_session"]:
        raise RuntimeError("Choose a dedicated empty session")
    spec = {"objective": {"kind": "coax_calibration"},
            "model": {"kind": "history", "fixed_parameters": job["parameters"],
                      "lumped_elements": job["lumped_elements"]},
            "budgets": {"max_runs": 1, "max_total_solver_seconds": 600,
                        "max_run_solver_seconds": 600}}
    experiment = api.create_experiment(spec)
    prepared = api.prepare_job(experiment["experiment_id"],
                               dict(job, cst_pid=pid, cst_creation_time=created),
                               {"reason": "Check the selected port and mesh"})
    print(prepared["review"], flush=True)
    record = api.submit_job(prepared["prepared_id"], "single")
    print(record["run_id"], flush=True)
    outcome = api.run_one(record["run_id"])
    if outcome["state"] != "completed":
        raise RuntimeError(outcome["phase"])
    return record["run_id"]

run_id = submit(job, pid, created)
~~~

~~~python
sample = read_ports(api.store, run_id, ports=2, sources=[1], frequency_ghz=10)
print(sample["s"], sample["z_ref_ohm"], sample["mesh"], sample["power_w"])
~~~

- 换向时另建 sources=[2] 的任务，分别检查两条链路的激励日志。保存的单频结果至少要有原生求解成功、工程关闭和后处理完成记录。单次多列求解可以提取网络，独立换向验证仍用分开的工程。
- 加载时用 coax_job(gap_mm=.1, width_y_mm=.3, cap_pf=.25, sources=[1])。读取时在 read_ports 加上 monitors=["SeriesCap"]，核对电压与电流之比、返回方向、耗散和实际入射功率。第一个端点在负 z 侧，第二个在正 z 侧。用同一方向读两次。
- 裸口用 coax_job(gap_mm=.1, width_y_mm=.3)，此时第三端口代替电容。读取时设 ports=3, sources=[1,2,3]。用外接反射系数端接时要保留负载口的重复反射和外端口的全部散射。
- 结构化 history 任务允许每个元件分别声明数值型 face_width_y_mm。两端的 y 坐标相同，边沿全局 y 方向展开。属性回读核对中心坐标和元件值。端点与金属相接、边宽以及电流分布仍需检查。既有周期模板使用自己的 bridge_width_mm。
- read_ports 只读取已保存工程的活动结果，要求目标频率唯一、量纲明确、实际源与历史对应，并用归档摘要复查先前导出的曲线。网格比较使用完整 3d.slim 文件的 SHA-256 和求解器最终单元数。当前仅识别本机观察到的二进制 1.4:0 头。文件不同不等于几何一定不同，文件相同也不能证明空间离散误差足够小。需要另一档独立剖分。
- 离散端口的日志可以只有端口号。工具保留空模式号，并核对已生成的离散端口声明。波导端口仍需模式 1。本例只覆盖本仓库生成的单模编号端口和英文结果树。

本机已在 CST 2025.2 中分开完成均匀线两端激励、两档网格下的三端口与三种电容状态，以及带独立离散馈口的单频求解。上述经历只给出接口的适用范围。其他几何、频率、边界和器件模型均需独立验证。
