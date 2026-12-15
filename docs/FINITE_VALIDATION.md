# 从周期单元到有限阵列的研究流程

想知道开关能否把主波束送到目标，先做三项不同的验证。周期单元给出局部两态响应。有限阵列把真实口径、馈源直射、边缘和互耦纳入同一个求解。最后用尚未提交的控制码检查能否提前选对下一步。这些操作可以由一个研究脚本串接。下面链接到各项可用工具，阵列几何和研究判据由调用方提供。

## 提交前写清要比较什么

| 研究问题 | 固定的输入 | 独立检查 |
|---|---|---|
| 周期怎样影响可调反射 | 材料、铜厚、介质厚度、测量参考面、偏振与频点 | 先用完全相同的几何和负载比较，再用相等搜索预算分别选择。保留每个状态的损耗与原生样本。 |
| 同一单元放大后能否扫描 | 入选单元、馈源极性、指令角、相对馈高、功率定义 | 在完整空间直接求解相反指令。分别测全局峰值、角度误差、竞争峰、目标功率、反射和总效率。 |
| 较小空间能节省多少资源 | 同一个开关排列与激励 | 分开改变外侧留空和内部网格。对称性成立时才试半空间，与完整空间逐项对照。 |
| 能否由已有测量选下一个动作 | 标定集合、待预测集合、损失、并列处理、保持对照 | 提交未知状态前保存预测。再核对实际差值、选择带来的改善和同一候选集内的误选代价。 |

把固定的参数、坐标单位、相位参考、代码版本和通过条件放在同一份记录里。后续出现意外现象时，为新的问题建立独立记录，保留已经看到的工况和失败原因。

## 让求解和读回各自有证据

1. **从材料开始。** 用[有损材料和原生扫描](LOSSY_PCB_SWEEP.md)读取每个状态的复波、负载端电压和功率分项。保留原生运行号、实际网格及频率。把[两态初值](FARFIELD.md#给指定方向选一组二进制初值)与最终三维增益分开记录。
2. **给每个窗口分配独立任务。** 绑定进程、创建时间和工程路径。在新目录试算一案，记录建模、求解与导出各自耗时。看[整机提交余量和内存峰值](PARALLEL.md#大模型的单次前台求解)再决定并行数。观察超时只说明还没拿到完成证据。保存停止请求与实际返回值，核清旧任务再重试。
3. **读回求解后的模型。** 对照[网格中的端面](MESH_TABLES.md)、馈口阻抗、端子顺序、元件电压电流和激励日志。单独核对馈口功率账及两种极化的整球积分。改变导出角度步长可查求积误差，改变空间网格才有助于检查离散敏感性。
4. **检验方向。** [检查整个球面](FARFIELD.md#检查指定方向和远处的次峰)上的主峰与远处竞争峰。用[目标附近的锥内功率](FARFIELD.md#实际有多少辐射进入目标方向附近)补充单角度读数。逐项报告求解、读回、数值检查、方向和跨网格稳定性。只通过部分检查的结果可以保留作诊断。

## 用镜像位置检查局部电压

结构、材料、边界和开关排列都关于某平面对称，而且源在镜像后只差一个符号时，对应阵元的电压有确定的符号关系。先从实际端面坐标确认配对，再独立指定源和测量箭头在镜像下的符号。下面给出沿 x 测量、激励也沿 x 的两个端子关于 x = 0 互换的例子。

~~~python
from autocst.mirror_check import terminal_mirror_residual, field_mirror_residual

value = terminal_mirror_residual(
    [1+.2j, 1+.2j], partner=[1, 0], orientation=[-1, -1], source_sign=-1)
assert value == 0.

def check_sphere(pattern):
    return field_mirror_residual(pattern, normal="x", source_sign=-1)
~~~

- 编号从 0 起。镜像两次应回到原位置和原极性。关于 x = 0 镜像，沿 x 的源和测量箭头都反号。两个负号相乘，预期这两个电压相等。相同的源与箭头关于 y = 0 镜像时则都取正号。
- 程序计算实际复量与预期镜像之差的一半，再用原来复量的范数归一化。零表示采样结果满足这条对称关系。电压向量的比值不能解释为功率。远场使用完整球面、立体角权重以及两个横向极化，测量原点必须位于镜像面上。不能把缩域后按对称性补出的数据当作独立参照。
- 功率账吻合时，局部电压仍可能对网格敏感。可检查负载面的网格、缝周围的四面体、激励相位、求解阶次与端子顺序。比较两个阶次时要确认实际网格是否一致，分别保存请求与求解日志。

## 从复场检查切换预测

先用[单独切换各负载得到的标定](SHUNT_DERIVATIVES.md#先逐个换负载再预测联合变化)预测联合动作，保留保持原状和独立增量相加的对照。根据[馈口波和相干场](FARFIELD.md#两种指令的复场哪些部分相同)核对同相位参考。与未知联合状态的独立结果比较复电压、复远场、馈口反射、目标增益和实际选择。两次完整观测还能做[事后互易核对](SHUNT_DERIVATIVES.md#同时换多个负载后怎样独立核对两次求解)。实际执行与闭环学习另需真实读出、控制写入和下一次测量。

### 预测很准时，怎样检查换网格后是否还会选同一个动作

若总场中大部分在换码前后不变，总场误差很小，变化部分仍可能反向。先用基准网格的两个状态验证估计，再用另一档网格直接复算这两个物理状态。每档各用自己的初始状态作参照，保留相同的端口、功率、坐标、相位原点和目标。比较时不做相位拟合。若基准或复算没有通过原有数值检查，保留原始误差并标为诊断。

下面的合成例子里，每行是一个方向，两列是两个复电场分量。预测和复算在大背景上产生同样大小、相反相位的增量。三行使用示意权重。

~~~python
import numpy as np
from autocst.field_step import field_step, gain_choice

base = np.full((3, 2), 100.0, dtype=complex)
check = field_step(base, base + 1j, base, base - 1j, weights=[1, 2, 1])
assert check.final_relative_error < 0.021
assert abs(check.change_relative_error - 2.0) < 1.e-12
assert abs(check.in_phase_cosine + 1.0) < 1.e-12

# Independent target readings in dBi. Baselines differ across the two grids.
decision = gain_choice(-4.0, -2.0, 5.0, 4.5)
assert decision.take_step and not decision.checked_take_step
assert decision.realized_change_db == -0.5 and decision.regret_db == 0.5
~~~

- `field_step` 用复增量之差的加权范数除以复算增量的加权范数。另报增量范数比和两者的实内积余弦。余弦为 −1 表示反向，为 0 则可能是相差四分之一周期。分母为零的指标返回 `None`。终态误差另外以复算终态为参照。
- 读取完整球面时，核对两种极化的分量方向和相位。展平为每个角点一行，对每行使用对应的立体角。方位角 0° 与 360° 只保留一列。原生激励若有不同，先在同一参考面[还原入射复波](FARFIELD.md#两种指令的复场哪些部分相同)，再统一归一化。若端子读数已经位于同一坐标和电压方向，也可以每个端子一行，用相等权重核对复电压变化。
- `gain_choice` 比较同一方向上以 dBi 表示的实现增益。前两个数为原状态和候选预测，后两个数为复算的原状态和候选读数。只有预测改善严格超过 `tie_db` 才切换。实际改善和相对两种动作中更好者的损失均取复算值，单位为 dB。选对这个单点仍需检查主波束、竞争峰和代价。两档网格之间的偏差无法单独确定硬件误差。

[变化量和二选一核对](../autocst/field_step.py) · [合成反例](../tests/test_field_step.py)

## 五个目标都能照亮，怎样验证波束跟着指令移动

先冻结每个目标使用的编码。固定馈源、频率、材料、功率分母和网格，在同一组工程中求解每套码。记录全局最强点的位置，并把每个目标方向的线性实现增益全部留下。这样既能看主峰是否依次移动，也能回答若始终保持同一个编码，平均会损失多少。两者有不同的判据。

下面用三个目标和四套合成编码举例。前三套各照亮一个指定方向，最后一套固定为宽波束。代码中的网格标记只用于这个例子。实际项目中应填入独立读回的网格摘要。

~~~python
from autocst.beam_table import command_gains, peak_order

beam = peak_order([-20, 0, 20], [(17, 180), (0, 0), (16, 0)],
                  azimuth_deg=0, unique=[True, True, True])
assert beam.ordered
gain = command_gains([[9, 2, 1], [2, 9, 2], [1, 2, 9], [5, 5, 5]],
                     assigned=[0, 1, 2], controls=[3], numerical=[True]*4,
                     mesh_ids=["example-grid"]*4)
assert gain.best_fixed == (3,)
assert round(gain.over_fixed_db, 2) == 2.55
~~~

- `peak_order` 以板前方为 +z。按指令角从负到正的顺序传入实算主峰的极角和方位角，角度都以度为单位。把主峰投影到指定竖直面，检查每次最强点是否唯一、位于板前且投影角严格递增。另报整球角度偏差、相邻峰三维角距和最近的目标列。峰值并列时该次仍要记录。峰位依次移动不能单独证明能分辨相邻波束。
- `command_gains` 的每一行对应一套码，每列对应一次单独照射的目标。填入非负线性值。若输入为 dBi，先用 `10 ** (gain_dbi / 10)` 转换。预定策略为每一列指定一行。固定参照在所有行中找一行全程保持，也可另给一组简单对照。如允许每一列事后独立选最强的一行，可得到同一张表内的上限。列间等权，先平均线性值，再计算 dB 比值。
- 所有行列编号从 0 开始。保留并列项，`tie` 是线性增益的绝对容差。任一行没有满足原定数值要求或实际网格不同，`checked` 就为假。完整的误差数据仍可用于复查。零增益参与取对数时对应的 dB 比值为 `None`。另行检查适用的方向误差、竞争峰、开放边界和网格敏感性，并在系统层计入切换和读出代价。

[指令表核算](../autocst/beam_table.py) · [峰位乱序与固定码反例](../tests/test_beam_table.py)

## 怎样处理迭代停滞警告

CST 的迭代求解器可能在中途报告收敛变慢。保存出现警告的迭代次数和当时的残差。继续监控内存、磁盘、时间和原生状态，按预设条件决定是否停止。即便随后收敛，保留警告也有助于估计计算代价。下面是一段合成日志，演示中途预警后最终达到容差的情况。

~~~python
from autocst.fd_convergence import inspect_iterations, iteration_warnings

line = "Detected possible stagnation of the iterative solver (1.2e-3 after 30 iterations.)"
assert iteration_warnings(line)[0].iteration == 30
log = f"""Calculation 1 of 1 (Frequency: 2 GHz)
{line}
Stimulation port : 1
Accuracy : 5.6e-7
Iterations : 190
Total Solver Time : 8 s
Postprocessing finished.
"""
pending = inspect_iterations(log, limit=1e-6)
assert pending.meets_limit and not pending.checked
finished = inspect_iterations(log, limit=1e-6, native_success=True)
assert finished.checked and finished.warnings[0].residual == 1.2e-3
~~~

- 运行中可用 `iteration_warnings` 读取同一份英文日志的快照。读到重复输出时，用最新快照替换上一份。若把 `output.txt`、消息树与 `Model.log` 拼接在一起，可能重复计算同一警告。
- 结束后，用与本次工程对应的完整 `Model.log` 调用 `inspect_iterations`。该接口限定 CST 2025 英文频域迭代日志、单频、单激励和一组方程结果。多次计算或多组精度读数需要按真实任务分别核对。传入预先确定的残差上限，使用绑定求解器的实际返回值设置 `native_success`。状态未知时留空。示例中假定已取得原生成功状态。
- `meets_limit` 只看方程的 `Accuracy`。没有这一项会返回 `None`。`checked` 还要求原生成功、单次计算与端口记录、迭代数、总求解时间和后处理结束等标志齐全。仍要检查工程与日志摘要、软件错误消息、网格、能量、对称性和实际结果树。方程解达到容差时，网格离散误差依然可能很大。

[方程日志核对](../autocst/fd_convergence.py) · [停滞后收敛、未达限值和不完整日志测试](../tests/test_fd_convergence.py)

## 相反指令可以只算一边吗

在决定省掉一侧之前，先把两条指令各做一次全域求解。核实导体、馈源、负载、控制位、外边界、材料和极化确实构成镜像。再确定每个实测端子的对应位置和电压方向。实际结构不对称时，差异可能来自结构本身。这个检查与一套控制码自身的对称性检查回答不同的问题。

下面假设两次求解的馈源都沿 x，镜面为 x = 0。把第二次结果反映到第一次的坐标系时，源箭头反号，沿 x 的电压箭头也反号。两次反号相消。方位极化的基矢仍需随镜像反号。程序保留两种极化和复相位，按输入的入射相位和各自文件中的入射功率归一，不拟合全局相位。

~~~python
from autocst.mirror_pair import compare_reflected_pair

# 合成的三端子对应关系。实际索引由两次导出的端子坐标建立。
check = compare_reflected_pair(
    field_left, field_right, volts_left, volts_right,
    partner=[2, 1, 0], orientation=[-1, -1, -1],
    normal="x", source_sign=-1,
    phase_first_deg=phase_left, phase_second_deg=phase_right,
)
print(check.voltage_residual, check.field_residual)
~~~

每个指标取两次对应读数之差的一半的范数，除以两次范数的均方根。远场采用整球立体角加权，电压采用向量二范数。零表示对应读数重合，一表示等幅反相。两者都是幅度比。它们不表示功率损失或校准精度。另报目标方向增益、三维峰位、最强竞争峰和功率复核结果。如果镜像前后的决策不同，应保留两侧的全域验证。即使完全重合，也可能两侧共有同一种建模误差。

[两次求解的镜像核对](../autocst/mirror_pair.py) · [解析偶极子与端子重排测试](../tests/test_mirror_pair.py)

建议把可复用的程序、接口说明与合成测试公开维护。项目几何、工程文件、运行数据、设备信息和访问凭据按各自的授权范围保存。

[镜像检查](../autocst/mirror_check.py) · [解析源和端子测试](../tests/test_mirror_check.py) · [实验记录与恢复](RESEARCH_WORKFLOW.md)
