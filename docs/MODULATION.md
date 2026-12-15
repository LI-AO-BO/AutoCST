# 一个端口切换负载，其他端口能看到多大差别

更新时间：2026-12-15

如果两次稳态的背景反射很大，直接减去两个幅度相近的数会丢失精度。`modulation` 从同一个完整复散射矩阵计算两个负载状态之间的相干差。它保留切换端口和网络之间的反复作用，也能单独返回只走一次往返路径的近似值。

## 输入和输出

把要切换负载的端口放在最后，其他端口保持原来的行列顺序。使用正实参考阻抗和相同频点、相位、参考面的功率波。端口 t 上的负载阻抗 Z 对应 `g = (Z−Zref)/(Z+Zref)`。两种 g 必须是有限的无源反射系数，允许开路和短路。先用[重新端接](FARFIELD.md)固定其他可调负载时，保留 t 作为最后一个外部端口。

| 量 | 含义 |
|---|---|
| `s` | N × N 复矩阵，N 至少为 2 |
| `first`、`second` | 端口 t 的两个复反射系数 |
| `ds_du` | 可选，N × N × K 复矩阵，K 个实控制量的[散射导数](SHUNT_DERIVATIVES.md) |
| `difference` | 两个端接后矩阵之差，先者减后者，形状为 (N−1, N−1) |
| `single_scatter` | 仅一次往返的近似矩阵，形状同上 |
| `derivative` | 差值的复导数，形状为 (N−1, N−1, K)，未传导数时为 `None` |
| `min_denominator` | 两个闭合分母的较小模值，低于设定下限时拒绝计算 |

## 如何复核

记入射端口为 j、观察端口为 i。波到达端口 t 经负载反射后又回到网络。求解这条回路，得到每个状态的附加项 `S_it g S_tj / (1−g S_tt)`。将两种状态相减并通分，得到

~~~text
(S_it S_tj) (g1−g2) / [(1−g1 S_tt) (1−g2 S_tt)]
~~~

仅在同一收发端口和同参考面的互易条件下，路径乘积才能写成单程传输的平方。只取分子会忽略再次返回负载的波。对控制量求导时，程序同时跟踪两段传输和 S_tt 的变化，两个 g 本身视为固定。控制若改变 g 或参考面，还需要额外的导数。

~~~python
import numpy as np
from autocst.modulation import modulation
from autocst.reterminate import reterminate

s = np.array([[.3j, .12], [.12, .25j]])
g = (.4, -.2j)
result = modulation(s, *g)
def close(x):
    y = (1-x)/(50*(1+x))
    return reterminate(s, [50, 50], [y]).external_s

np.testing.assert_allclose(result.difference, close(g[0])-close(g[1]))
print(result.difference, result.single_scatter)
~~~

若以复差的模平方作为指标，用 `2 * (difference.conj()[..., None] * derivative).real` 求它的导数。该指标描述稳态波差，不能直接给出调制边带功率、接收噪声或链路时序。

## 建议的 CST 验证顺序

1. 在同一参考面显式接入匹配负载，复核端口方向、端电压、电流和吸收功率。
2. 保存预测后再求解两个实际负载，检查每个状态的复波、功率平衡、网格和两者的差值。对同一状态单独重复，估计数值差分底限。
3. 比较控制量的双边扰动，单独报告换边界或加密网格后的差异。若负载切换改变几何、背景或其他器件，需另建模型。

[单元测试](../tests/test_modulation.py)覆盖非互易矩阵、复负载、极小差值、反馈导数和近奇异拒绝。它们只检查计算过程。显式工程仍须独立复核。
