# 核对局部网格是否真正改变

更新时间：2026-12-17

总网格数增加时，端口面和窄缝仍可能沿用相同剖分。先对照同一物体的网格角点与连接关系，再判断两次求解具体检查了什么。

[mesh_overlap](../autocst/mesh_overlap.py) 只比较已经保存的三角形或四面体。不依赖求解器。输入是两个用同一长度单位和坐标系表达的角点数组，形状分别为 N × 3 × 3 和 M × 3 × 3，或 N × 4 × 3 和 M × 4 × 3。

```python
from pathlib import Path
from autocst.mesh_tables import read_mesh_tables
from autocst.mesh_overlap import mesh_overlap

def faces(folder, name):
    path = Path(folder)
    mesh = read_mesh_tables(path / "3d.slim", path / "model.gex")
    return mesh.corners(name)

# Replace these names with the two corresponding local surfaces.
a = faces("first", r"Ports\port1")
b = faces("second", r"Ports\port1")
result = mesh_overlap(a, b, tolerance=1e-7)
print(result.source_elements, result.target_elements, result.shared_elements)
print(result.shared_vertices, result.max_matched_distance, result.identical)
```

- 对体网格使用 `mesh.corners(name, volume=True)`。谐振缝和端口面分开检查。不要将重叠面的几组数据直接拼接。
- 先确认模型单位、命名、物理位置、激励方向。镜像检查时将一侧变换到另一侧的坐标系。例如关于 y = 0 反射时传入 `a * [1, -1, 1]` 和 `b`。比较函数只看几何，不改变端口的正方向。
- `tolerance` 是用模型单位表示的绝对欧氏距离。根据模型的数值精度设置，并保证它显著小于最短边。算法用空间分箱减少候选，再逐点比距离。匹配必须一一对应。不同顶点过近、同一元素重复、角点重复、维度不同及非有限输入会被拒绝。
- 忽略节点编号、元素遍历顺序和角点顺序。两个单元的所有角点匹配且构成同一组时，才计入 `shared_elements`。四边形更换对角线后，四个角点完全相同，两个三角形都已改变。没有任何共享点时最大匹配距离为 `None`。
- `identical` 只说明该区域的线性角点剖分一致。曲边修正、材料、基函数、端口阻抗及全局场仍需单独核对。镜像网格不同可以提示排查方向，无法单独证明误差由何引起。

可用 `python -B -m unittest discover -s tests -p "test_mesh_overlap.py"` 运行[合成样例](../tests/test_mesh_overlap.py)。示例不包含用户工程。
