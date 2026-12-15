# 用 CST Design Studio 复查同一端口的多支路电流

更新时间：2026-12-15

当一处缝隙需要两条支路时，三维求解器拒绝完全重合的面元件。可以保留一个缝隙端口，先从三维工程提取完整复散射矩阵，再把电路接到 Design Studio 的同一个节点上。这样能从电路求解器分别读到三个探针的电流，并用三维单负载结果核对端口响应。

## 接线和适用范围

本例使用三个参考阻抗均为实数 50 Ω 的功率波端口。端口 1、2 面向外部，端口 3 是连接负载的端口。以频率 f 处完整的 3 × 3 散射矩阵为输入，行是输出，列是入射。需要相同的参考面、相位与端点方向。三个端口的单位激励要全部求出，不用对称性补列。

~~~text
外部端口 1 ──┌───────────┐       ┌── RJ ── LJ ── CJ ──┐
              │  三端口    │       │                    │
外部端口 2 ──│  复矩阵    │── 3 ──┼── RT ──────────────┤
              └───────────┘       └── CT ──────────────┘
                                                        地
~~~

RJ、LJ、CJ 依次串接。RT 和 CT 各自从端口 3 接地。三个电流探针位于 RJ、RT、CT 的入口，正向为流入器件。图中地表示负载端口的参考导体。两个端点有浮动共模或参考互连也影响场时，需要单独建模。

## 运行顺序

[`design_studio.py`](../autocst/design_studio.py) 只生成输入、宏和读取函数。下面的第一段在普通 Python 中生成可审查的文件。示例使用一个非互易的合成矩阵，方便查出端口顺序和转置错误。新建一个空目录存储每次计算。

~~~python
from pathlib import Path
import numpy as np
from autocst.design_studio import snapshot_s3p, circuit_macros

folder = Path("schematic-example").resolve()
folder.mkdir(exist_ok=False)
s = np.array([[.08, .07j, .22], [.28, -.11j, .19], [.09j, .21, .17]])
file = folder / "network.s3p"
file.write_text(snapshot_s3p(s, 3.), encoding="ascii")
steps = circuit_macros(file, 3., series_ohm=65, series_nh=1.1,
                       series_pf=.42, parallel_ohm=910, parallel_pf=.083)
for stage, code in steps.items():
    (folder / (stage+".bas")).write_text(code, encoding="utf8")
~~~

第二段需要本机 CST，先检查脚本和已绑定的[空闲专用会话](SESSION.md)。仅在新建空白 Design Studio 工程运行。假设 `de` 为用户选定、按进程号和创建时间核对过的 DesignEnvironment 实例。同一会话不得并行提交其他任务。

~~~python
import cst.results
from autocst.design_studio import read_circuit

if de.list_open_projects():
    raise RuntimeError("Select an empty session")
project = de.new_ds()
dest = folder / "check.cst"
project.save(str(dest), include_results=False, allow_overwrite=False)
for stage in ("setup", "wave", "branch"):
    project.schematic.execute_vba_code(steps[stage], timeout=120)
project.save(include_results=True)
project.close()
saved = cst.results.ProjectFile(str(dest))
data = read_circuit(saved.get_schematic(), 3.)
print(data["s"], data["gap_v_per_sqrt_w"], data["i_per_sqrt_w"])
~~~

异常时保留工程和对应步骤，先检查任务是否还在运行。不要自动重启同一个任务。两个任务各自有日志，执行下一步前可单独保存上一步的 `Result/DS/Model.log`。当前接口针对单个新工程的原生结果号 0。并行任务和既有工程需另行核对绑定关系。

## 如何看结果

- **Wave** 在两端均匹配时计算四个复散射参数，另读两端的参考阻抗。CST 日志会提示该任务忽略探针。电流由下一项单独求解。
- **Branch** 是交流小信号电路任务，端口 1 用 1 V 电压源，端口 2 用 50 Ω 终端。分别读回两个端口和三个探针的电压、电流。两个任务的激励归一化不同，不能把 1 V 当成单位入射功率。
- **换算** 以实际读回的端口电压和流入网络的电流计算入射波 `a = (V + 50 I) / (2 √50)`。用同一复数 a 除三个支路电流和缝隙电压，得到单位入射波对应的响应。结果的电流次序为 RJ、RT、CT。按有效值计算，乘以实际入射功率的平方根就得到相应的 A 和 V。
- **复核** 先查端口 2 的终端与两种任务的前向复波，再核对三个探针的节点电压。将电流相加与完整导纳乘电压作比较，用[重新端接](FARFIELD.md)独立核对矩阵，并尽量补做显式三维单负载对照。可用异向传输不同的合成例检验行列顺序。[离线测试](../tests/test_design_studio.py)

## 只有一个物理频点

本机 CST 2025.2 的任务拒绝了起止频率相同的范围。只给一个 Touchstone 样点又无法通过展开区间的检查。因此程序在 f 的两侧各放一个相距 0.01% 的占位行，三行复矩阵相同。只取中间真实频点，检查数值、单位与结果编号。两端占位不代表电磁频率响应，不能据此推断带宽、群延迟或瞬态。源数据文件请与原生工程一起保存。

这里得到的是以单频三维结果为输入的电路重算。探针记录属于 Design Studio 电路，不能作为重合器件在三维网格内独立生成的场或电流。
