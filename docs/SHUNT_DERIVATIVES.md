# 换负载会让哪些端口响应变化

更新时间：2026-12-15

把固定线性结构的复散射矩阵和负载导纳导数代入 `shunt_jacobian`，可以一次得到所有外部端口对所有实控制量的一阶响应。适合先筛查调节方向，再按事先给定的步长独立加载求解。较大的跳变可以用[重新端接](FARFIELD.md)直接比较两端状态。

## 输入和输出

先按外部端口、负载端口的次序排列完整复矩阵。设有 E 个外部端口、L 个负载端口、K 个实控制量。每个负载为连接本端口参考导体的独立并联导纳。结构中的场耦合全部保留。多个负载可以共用一个控制量。

| 输入 | 形状 | 含义 |
|---|---|---|
| `s` | (E+L, E+L) | 固定频点的裸结构功率波散射矩阵 |
| `z_ref_ohm` | (E+L,) | 各端口正实参考阻抗，Ω |
| `y_s` | (L,) | 非负实部的负载导纳，S |
| `dy_du` | (L, K) | 导纳对实控制量的复导数，S / 控制单位 |

输出形状是 (E, E, K)。元素 `[i,j,k]` 表示控制 k 每改变一个单位，外部入射端口 j 到观察端口 i 的复传输在当前点的变化率。端口波、负载电压和显式工程必须使用相同参考面和相位约定。

## 可运行的小例子

先把匹配直通的一端接到复导纳上，再用双边差分检查另一端的反射变化。把示例矩阵换成多端口数据时，保留所有列。每次调用都使用一个频点。

~~~python
import numpy as np
from autocst.sensitivity import shunt_jacobian
from autocst.reterminate import reterminate

s = np.array([[0., 1.], [1., 0.]])
z = np.array([50., 50.])
y = np.array([.01+.02j])
dy = np.array([[.003-.001j]])
h = 1e-4
d = shunt_jacobian(s, z, y, dy)
plus = reterminate(s, z, y+h*dy[:, 0]).external_s
minus = reterminate(s, z, y-h*dy[:, 0]).external_s
np.testing.assert_allclose(d[:, :, 0], (plus-minus)/(2*h), rtol=1e-8)
~~~

## 一次只换一个负载，变化较大时怎么办

若任务是让单个可变负载同时达到反射功率与相位下限，可先做[无源两态检查](PASSIVE_PAIR.md)。这一项只需器件端口的复导纳。

使用 `independent_shunt_steps(s, z, y, proposed_s)`。新导纳向量和原向量等长，单位为 S。一次调用以同一原始状态为起点，得到 L 个单独替换的预测。各替换都保留其他负载和互耦。若要同时改多个端口，用 `reterminate` 直接解新的联合状态。把多次单独变化相加，一般会出错。

~~~python
import numpy as np
from autocst.shunt_steps import independent_shunt_steps
from autocst.reterminate import reterminate

s = np.array([[.2, .1j, .3], [.1j, .05, -.2j], [.3, -.2j, .1]])
z = [50., 60., 75.]
y = np.array([.02, .01j])
new = np.array([.013j, .025])
steps = independent_shunt_steps(s, z, y, new)
for k in range(len(y)):
    only = y.copy()
    only[k] = new[k]
    h = reterminate(s, z, only).external_s
    np.testing.assert_allclose(steps.external_s+steps.delta_s[:, :, k], h)
~~~

`external_s` 为原始端接后的外部散射矩阵。`delta_s[i,j,k]` 是只换第 k 只负载时，入射端口 j 到观察端口 i 的复响应增量。功率差可用新旧响应的模平方相减，在有限变化下应保留增量本身的模平方。`voltage_ratio[k]` 是第 k 个端口电压的复乘数。它取决于当前其余端接。局部电压恰好为零时，公式仍能给出这个乘数，但不能用两个零电压的比值测得它。

### 为什么能复用同一次求解

记负载端的散射子矩阵为 B、反射系数对角矩阵为 G、映射矩阵为 X = (I−GB)⁻¹。第 k 个反射系数改变 d，原来向该负载的出射波为 b。只替换这一行后，返回裸结构的所有负载波变化为 `X[:,k] * d * b[k] / (1 - d*(B @ X)[k,k])`。左乘外部端口与负载端口之间的传输块，就得到外部复响应的变化。该式允许非互易线性网络。计算量主要来自原始矩阵分解和矩阵乘法，输出全部外部增量需要 E × E × L 个复数。

`condition_bound` 是按行更新和无穷范数三角不等式计算的条件数上界。接近奇异或上界超出指定范围时，程序拒绝给出预测。可再用完整端接方程查明原因。输入仍需具备相同几何、参考面、频率、端口顺序和线性负载模型。可查[独立全解和联合替换反例](../tests/test_shunt_steps.py)。

## 如何复核

结构流向负载的波为 b，返回结构的波为 a。令 G 为对角反射系数矩阵，其元素为 `(1−zY)/(1+zY)`。固定外部入射波，对端接关系求导，得到 `(I−G S_LL) da = dG b`。外部输出变化为 `S_EL da`。程序将这个方程从左侧求解，复用所有控制量的公共部分。这里的代数转置不需要假设物理互易。

对于互易结构，可再检查一个独立恒等式。取 `reterminate(...).load_voltage` 返回的矩阵 V，每列为一个外部激励在单位入射功率波幅下产生的负载有效值电压，单位 V/√W。控制 k 的外部导数应当等于 `-0.5 * V.T @ np.diag(dy_du[:,k]) @ V`。这里只用转置。若损失为复残差平方和的一半，收缩输出导数时再乘残差的共轭并取实部。示例和反例见[单元测试](../tests/test_sensitivity.py)。

上述计算固定裸结构、负载参考面和参考阻抗。若控件同时改变几何、馈源、介质、其他直通分支或损失中的显式代价，需另计相应导数。器件模型、网格误差、微小差值的数值分辨率和实际硬件读出均需独立评估。用同一矩阵做差分只校验程序内部计算，实际模型还需用独立求解验证。
