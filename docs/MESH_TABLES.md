# 从保存的网格核对端子和空气域

先确认工程、求解记录和网格来自同一工况，再读项目保存目录下的 `Result/3d.slim` 和 `Result/model.gex`。前者记录顶点、三角形和四面体，后者把编号映射回形状。某个开关是否位于预定的缝上，要看对应端面三角形的实际坐标。只数网格总量不能回答这个问题。

~~~python
from pathlib import Path
import numpy as np
from autocst.mesh_tables import read_mesh_tables

def inspect_surface(result_dir, shape_name):
    root = Path(result_dir)
    mesh = read_mesh_tables(root / "3d.slim", root / "model.gex")
    triangles = mesh.corners(shape_name)
    vertices = triangles.reshape(-1, 3)
    sides = triangles[:, 1:] - triangles[:, :1]
    area = .5 * np.linalg.norm(np.cross(sides[:, 0], sides[:, 1]), axis=1).sum()
    return dict(material=mesh.shapes[shape_name].material,
                bounds=(vertices.min(axis=0), vertices.max(axis=0)),
                count=len(triangles), area=float(area))
~~~

- 名称用 `mesh.shapes` 中的完整路径，保留组件层次。材料用 GEX 中记录的名称，若是生成的内部别名还需和历史中的材料定义核对。原始坐标沿用模型单位，面积是其平方。上例针对平面，曲面高阶修正不包含在三角形顶点里。
- 获取实体内部的四面体用 `mesh.corners(name, volume=True)`。导体可能只有表面网格。两个相邻形状可以共用界面，同一个形状也可能同时记录正向和反向的编号。程序在一个形状内按编号去重。跨形状求面积时仍要单独处理重叠。
- 通过 `mesh.missing_groups(name)` 检查有声明但没有对应三角形的编号。默认读取遇到缺失会报错。若已核实对称面截断的预期影响，使用 `allow_partial=True` 只读实际存在的部分，保留缺失清单。所有表面都缺失时仍拒绝返回结果。不要把对称面外的端子算作实测。
- 开边界模型可分别核对内部空气区域与最外层网格的包围盒。最外层可能含吸收层。仅凭坐标不能证明该边界已收敛，还应改变留空距离并复核场、功率和指向。
- 读取器支持已核对列名和顺序的 `SLIM binary_little_endian 1.4:0` 头及前四张表，不解析后续曲率表和场解。请单独保存两份文件的 SHA-256、几何身份和材料证据。只有几何匹配时，还不能说明已经求解成功。

[读取器](../autocst/mesh_tables.py) · [独立构造的二进制样例与错误检查](../tests/test_mesh_tables.py)
