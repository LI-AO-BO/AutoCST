# 从端口基场预测换负载后的远场

更新时间：2026-12-16

同一个线性电磁结构可以先逐端口激励，把每个激励产生的复电场保存下来。改变负载会改变返回结构的波。将各端口电场乘上各自的复波幅再相加，就能预测新的总电场。这样可以先检查候选负载，再挑选预先登记的状态做独立加载复核。

## 读取已完成的工程

这条路径适用 CST Studio Suite 2025 的本机频域求解、单频远场监视器和单模端口。需要保存完整的端口列、激励记录、原生结果库和功率曲线。使用[专用实例](PARALLEL.md)的进程号和创建时间。下面给出一个两端口例子。把变量换成本地记录，监视器名称按工程填写。

```powershell
.\.venv\Scripts\python.exe -m integration.view_link $RunId --root $StoreRoot --pid $CstPid --creation-time $CreationFileTime --ports 2 --sources 1 2 --frequency-ghz $FrequencyGHz --monitor Pattern --step 3 --geometry
```

- `--sources` 填实际激励的全部列。只导出其中一列时再加 `--columns 1`。先核对求解日志、全网格、原生散射参数和功率曲线，互易补出的列不能代替独立激励。
- 需要空闲且未打开工程的专用窗口。程序复制已关闭的工程及其同名结果目录，在副本中读取 `Farfields\Pattern [1]` 等精确树节点。默认关闭该副本。加 `--keep-open` 可留在界面查看。程序不启动求解，不会关闭 CST 窗口。
- 结果放在本地 `.autocst/link/<review_id>/`。先看 `review.json`，它记录来源、网格和每份文件的散列值。中断时只把 `partial.json` 当作排错线索。工程文件散列不能覆盖同名目录内的全部数据库。
- 每份 `port-*.ffs` 含方位角、极角及两路复电场。解析器只接受全局坐标、单频 3.0 格式、含 0° 和 360° 接缝的整球。默认按真空中 1 m 处的峰值电场求辐射强度，单位 W/sr。球面积分与 CST 的辐射功率、输入曲线与文件头功率分别核对。没有自动通用的积分误差门限，需要报告角步长并按问题复查收敛。

## 离线复算

以下例子假定已有按端口号排列的完整复散射矩阵 `S`、正实参考阻抗 `z_ref`、末尾若干端口上的无源并联导纳 `Y`，以及全部独立激励导出的文件。单位依次为无量纲、Ω 和 S。首个外部端口入射，其他外部端口匹配。验证工程的端接、输入功率和参考面应匹配。

```python
import numpy as np
from autocst.farfield import read_ffs
from autocst.reterminate import reterminate, combine_fields, field_error

basis = [read_ffs(folder / f"port-{i+1}.ffs") for i in range(len(S))]
observed = read_ffs(validation_folder / "port-1.ffs")
basis[0].require_same_grid(observed)
loaded = reterminate(S, z_ref, Y)
incident = loaded.incident[:, 0] * np.sqrt(observed.incident_w)
predicted = combine_fields(basis, incident)
print(loaded.condition, loaded.residual, loaded.external_s)
print(observed.audit(), field_error(predicted, observed))
```

采用实参考阻抗的功率波，入射波幅单位为 √W。设负载端口反射系数为 Γ，在负载侧解 `b = S_LE a_E + S_LL Γ b`。这里 b 由结构流向负载，Γb 流回结构。保留负载间的耦合和外部端口间的原有通路。端口电压按有效值返回。复场叠加会逐列除以各自入射功率的平方根，保留相位。不能直接相加以 dB 表示的增益。

`field_error` 计算两种极化合在一起的整球相对误差，按立体角积分。总场很强时，还应单列控制引起的场差。报告的峰值只有原生采样网格的分辨率。相同网格与相同坐标原点也不能保证电源相位约定相同，应用独立加载工程复核。馈源、接收天线和结构一起贡献总场。若要单看重新辐射部分，需另设同相位、同坐标的参考场并说明减法含义。

## 两种角度步长是否支持同一结果

在同一份已求解工程的副本上，对同一个激励列用两种角度步长分别导出整球复电场。比如第一份步长为 3°，第二份为 1°。核对两份记录中的工程、网格、运行标识、激励端口和相位约定。再从仓库根目录运行下列命令，文件名换成实际路径。

~~~powershell
python -m autocst.angular_audit coarse.ffs fine.ffs
~~~

程序要求方位和极角各有偶数个等宽区间，细网格包含粗网格的每个采样方向。比较时保留两个复数极化分量。角度积分各用一次梯形法和复合辛普森法，按正弦权重与立体角积分。输出中的功率偏差以文件头的辐射功率为分母，正值表示场积分更高。

如果共有方向的复场吻合、两种积分法与两档角度步长也给出几乎相同的结果，但积分仍与文件头不符，应保留原偏差，继续核查场归一化、介质、近远场变换和三维网格。不要把整球数据乘以一个修正系数来满足检验。两份文件本身无法证明来自同一激励。

## 检查指定方向和远处的次峰

同一份全空间复场可以回答三个问题。目标方向实际分到多少功率，它相对另一个方向强多少，整球最强点又在哪里。两侧差值变大时，目标方向本身也可能变弱。应保留两侧各自的增益，另报主峰方向。

~~~powershell
python -m autocst.beam_peaks port-1.ffs --target 45 0 --target 45 180 --exclusion-deg 25
~~~

每个 `--target` 依次给出从 +z 量起的极角和从 +x 转向 +y 的方位角，单位为度。目标必须在原采样网格上。程序给出两个极化合计的实现增益，以入射功率为分母。目标恰好为零时，线性值为零，dBi 记为 `null`。请先核对输出中 `power` 的辐射功率积分和独立端口列。

峰值检测用相邻八点，方位角循环连接，0° 和 360° 只算一次。两个极点各对应一个方向，分别与邻近一整圈相连。极点的球坐标电场分量可随方位改变，检测使用两分量合成的强度。极点和接缝各自的重复读数相差超过整球最大增益的十万分之一就拒绝。极点保留最大值，接缝保留 0° 的值。

若一片相邻样本恰好等高，只有整片的外邻点都更低时才把它算作一个峰。每片以方位角最小、其次极角最小的点作代表。主峰并列时也按此顺序报告，`unique_sample_maximum` 为假，不能据此指定唯一指向。程序取与主峰代表点的球面夹角严格超过 `--exclusion-deg` 的其他峰中最高的一个，给出实现增益差 `margin_db`。找不到这样的峰时留空。此量受采样、排除角和近等高峰影响，不能替代对主瓣宽度或整个旁瓣区的检验。

在 Python 中也可对重组后的场做相同检查。这里的 `predicted` 与上节重组示例一样，已经按对应的实际入射功率缩放。

~~~python
from autocst.beam_peaks import analyze

directions = [(45, 0), (45, 180)]
direct = analyze(observed, targets=directions, exclusion_deg=25)
estimate = analyze(basis[0], targets=directions, exclusion_deg=25,
                   field=predicted, incident_w=observed.incident_w)
print(direct["targets"], direct["main"], direct["competitor"])
print(estimate["margin_db"], direct["margin_db"])
~~~

给出外部合成场时必须同时给出入射功率。第一项只提供频率和角度网格。合成前需另行核查各列的原点、网格、功率、相位与激励。比较两次采样时保留原始结果，尤其要看远离目标切面的次峰是否换了位置。

## 同一色尺看前后半球

如果两条主切面看起来接近，最强点可能已经离开了切面。先核实两份 FFS 来自可比的激励和边界设置，再从仓库根目录生成独立 HTML。

```powershell
.\.venv\Scripts\python.exe -m autocst.sphere_view A.ffs B.ffs compare.html --target 45 90 --exclusion-deg 25 --limits -25 15
```

用浏览器打开 `compare.html`。A、B 的顺序与命令相同。点“指定方向”、两组的主峰或竞争峰，可以在同一角度查看两组实现增益和差值。点击图面按极角、方位角各自最近的原生采样读数。滑块逐个选取实际网格点。前后两面用同一套 x、y 朝向。圆心是该面的法线，半径表示偏离该法线的角度。算辐射功率比例请用[立体角积分](#实际有多少辐射进入目标方向附近)。

- `--target` 可省略。顺序为极角、方位角，单位度，需落在原始采样上。竞争峰与主峰的夹角须大于 `--exclusion-deg`。并列主峰会给出点数并标出其中一处。
- 两份数据需有相同频率、参考原点和球面网格，包含极角 90°。每份使用自己的入射功率。默认外部介质为真空，均匀无损介质可用 `--epsilon-r` 和 `--mu-r` 指定。角度图存储总实现增益，精度 0.01 dB，零功率保留为负无穷。色尺上下限只影响颜色。各自选点舍入后再相减，与原值之差最多相差 0.01 dB。主峰、竞争峰和积分偏差使用舍入前的数据。
- 只读取本地输入文件，拒绝覆盖已存在的输出。页面无需启动 CST 或本地服务。页面包含两张增益图、频率、参考原点、功率、角度、来源摘要和方向指标。生成后仍须按项目约定保管。对外发布前核对授权。公开程序不需要提供个人仿真数据。

[读图程序](../autocst/sphere_view.py) · [单页模板](../autocst/sphere_view.html) · [合成数据测试](../tests/test_sphere_view.py)

## 外部介质与功率

默认按真空、距原点 1 m 的峰值相量归一化。若求解区域外部采用均匀、无损、各向同性介质，按工程背景的相对介电常数和相对磁导率计算波阻抗。介质板的参数只描述板内传播，不能代替外部介质的参数。FFS 文件中的功率和场值保持原样。

~~~python
medium = dict(epsilon_r=1.00059, mu_r=1.)
audit = observed.audit(**medium)
peaks = analyze(observed, targets=directions, exclusion_deg=25, **medium)
print(audit["wave_impedance_ohm"], audit["relative_integral_error"])
~~~

命令行提供 `--epsilon-r` 和 `--mu-r`。两个参数均须为正实数。每个方向的辐射强度等于两极化电场幅值平方之和除以两倍波阻抗。整球积分与 CST 报告的辐射功率独立比较，不用报告值反推外部波阻抗。保持实际采样角度，分别记录积分误差与目标方向增益。此换算不适用于有损、各向异性或不均匀外部介质，也不适用于有效值场。

## 给指定方向选一组二进制初值

已知各单元在目标方向同一极化上的两个复数贡献时，沿某个参考相位把各贡献投影到一条直线上，每个单元取投影较大的一态。参考相位旋转一圈，每个单元至多改变选择两次。程序逐段检查复数和的模，找出独立叠加模型下的最大值。例子里的数值只演示接口。

~~~python
from autocst.binary_beam import choose_binary

fields = [(1j, -1j), (1, -.8), (-.2+.6j, .3-.6j)]
bits, total = choose_binary(fields, direct=.1+.2j)
print(bits, abs(total))
~~~

每对贡献都应包含照明、反射与观察方向的相位，并保持公共参考面和相同的幅度标定。已知且不随编码改变的直达场可用 `direct` 传入。没有这项时，优化的仅为散射场。复数和的平方缺少功率标定时不能解释为增益。同步控制的单元可先把两态各自求和，从而合并成一对。对 N 个控制量，当前实现最多检查 2N 个区间和一个全零对照，每个区间重新求和，计算量为 O(N²)，额外空间为 O(N)。

该初值只优化一个方向、一个极化并假定每个单元的贡献独立。将编码应用到有限板上后，互耦、边缘和馈源失配都可能改变结果。请用加载后的独立全波工程检查双极化、主峰、竞争峰和端口功率。测试覆盖小数组合穷举、固定直达项、平行贡献和退化情况。

## 实际有多少辐射进入目标方向附近

峰值描述最亮的一个角度。需要让一片角域都有能量时，可先固定目标方向和半角，再积分这个圆锥内的功率。即使主峰偏离目标，积分范围仍保持不变。

~~~python
from autocst.farfield import read_ffs
from autocst.beam_sector import sector_power

pattern = read_ffs("port-1.ffs")
result = sector_power(pattern, theta_deg=30, phi_deg=0, half_angle_deg=15)
print(result.cap_w, result.incident_fraction)
print(result.center_rule_w, result.radiation_error, result.area_error_sr)
~~~

使用 0° 至 180° 极角和 0° 至 360° 方位角的均匀整球，两个方向的步长可以不同。极角从 +z 量起，方位角从 +x 朝 +y。半角大于 0° 且不超过 180°。默认真空，其他均匀、各向同性、无损背景须传入相对介电常数 `epsilon_r` 和相对磁导率 `mu_r`，并与整个场导出保持一致。两路极化以同一参考计算辐射强度。

- 每个样本代表其相邻角格内的恒定辐射强度。用余弦极角积分格子与球冠重叠的立体角，边界格按交叠面积计权。接缝的 360° 记录只用于检查，不重复累加。
- `cap_w` 是锥内功率，单位 W。`incident_fraction` 用文件头的入射功率作分母。`center_rule_w` 只判断格心是否在锥内，边界格心按一半计。比较这两个值和不同角步长，检查结果对边缘处理及采样的敏感性。
- `sphere_w` 用同一批角格对整球求和。`radiation_error` 为它对文件头辐射功率的相对偏差绝对值。`seam_intensity_relative` 为两列接缝强度的最大差除以峰值。程序保留这些差异，未按文件头重标定场。
- `area_error_sr` 单独核对几何权重和理论球冠立体角，单位 sr。即使面积准确，窄波束或粗网格也可能漏采真实场的起伏。需要另查原生功率、场接缝、角度分辨率和空间网格。锥内功率描述辐射分布，接收机取到多少还与距离、极化和接收孔径有关。

[解析例子与反例](../tests/test_beam_sector.py)覆盖极点、跨越方位角接缝、非网格中心、互补球冠、介质阻抗和错误功率表头。

## 两种指令的复场哪些部分相同

对同一个端口、同一参考面施加已知入射波，改变负载状态后导出第二套复场。两次都需要同一频率、相位原点、极化基和采样网格。将每套峰值电场除以对应的复入射功率波，保留两个横向极化分量，再逐点取半和、半差。用两个指令平均辐射中的半差份额，描述这对指令能在多大程度上改变场。

可先把馈口的峰值复电压、指向结构内部的峰值复电流、正实参考阻抗传入 `a, b = port_waves(v, i, z)`。该函数位于 `autocst.field_pair`。两项单位均为 √W。用 `abs(a)**2` 对照入射功率，入射非零时用 `b/a` 对照同一参考面的反射系数。把 `math.degrees(cmath.phase(a))` 作为该次入射相位。电流极性倒置会交换入射波、出射波。

~~~python
from autocst.field_pair import field_pair
from autocst.farfield import read_ffs

p, q = read_ffs("state-a.ffs"), read_ffs("state-b.ffs")
record = field_pair(p, q, phase_first_deg=0., phase_second_deg=0.,
                    theta_deg=30., phi_deg=0., half_angle_deg=15.)
print(record.difference_share, record.closure_error)
~~~

示例假定两次端口入射相位均为零且外部为真空。介质改变时，两个工况要使用相同的 `epsilon_r` 和 `mu_r`。省略角度参数时积分整球。相位来自激励设置，文件中仅给出入射功率，无法据此判断相位。用事后拟合的相位转动一套数据会改变分解结果。

- `first` 和 `second` 是选定角域内辐射功率与各自入射功率之比。用前一节介绍的立体角交叠面积计权。
- `half_sum` 与 `half_difference` 是半和场、半差场按同样方法得到的功率比例。两者之和等于前两个比例的平均值。加上相干交叉项 `cross` 得到第一组，减去交叉项得到第二组。`closure_error` 保留这两次核算中的最大绝对误差。
- `difference_share` 是半差功率除以半和与半差功率之和。当该角域中两组场都为零时返回 `None`。两场相同则为零，大小相等且处处反相则为一。后一种情况两次辐射强度完全相同，说明改变相位和改变功率分布是两件事。

半和场里可能同时含有馈源辐射、共同散射与边缘场。半差场也会包含负载变化引起的馈源电流变化。要辨认具体物理来源，需另有相应的对照工程。两次积分吻合只检验分解过程，原生辐射功率和网格收敛仍要分别复核。[已知功率与异常输入测试](../tests/test_field_pair.py)涵盖相位、极化、功率、角域边缘和复场接缝。

## 检查范围

已在本机多端口工程中读取各列，核对频率、功率与复电场重组，测试数据留在本地。单元测试覆盖文件异常、坐标变化、功率列混用、耦合负载、解析直通与相干相消。测试不代替网格、边界、器件和实物验证。几何、材料、偏置引线或端口位置变化时，要评估是否需要新的全波基场。
