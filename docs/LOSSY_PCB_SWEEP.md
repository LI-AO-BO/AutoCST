# 用材料库做有损单元的原生参数扫描

更新时间：2026-12-15

## 适用范围

这个选项用于 `python -m autocst.native_sweep` 的结构化开缝单元。仍由 CST 的 Parameter Sweep 改变一只理想电容，保持几何不动。新增的损耗来自基板和两层铜，实际开关、焊盘、铜粗糙度、焊料或粘合层要另行建模。单次研究任务和已有的无损扫描保留各自原来的行为。

在已安装 CST Studio Suite 2025 的电脑上，本地程序从安装目录的 `Library/Materials` 读取以下三个材料文件的全频电磁参数段。检查材料类型、介电常数、电导率与损耗模型后，使用固定的历史模板重建电磁材料，并在扫描前逐个检查实体的材料归属。文件摘要进入 `recipe.json`。不执行材料文件内的任意脚本，也不转录热、力学或工艺属性。

| 对象 | 库条目 | 高频数据 |
|---|---|---|
| 介质 | Rogers RT-duroid 5880 (lossy) | 相对介电常数 2.2，恒定损耗角正切 0.0009，参考 10 GHz |
| 贴片与连续地 | Copper (annealed) | 有损金属，电导率 5.8 × 10⁷ S/m |
| 背景和可选局部网格辅助体 | Air | 相对介电常数 1.00059，相对磁导率 1 |

板厚由输入给定。地板外侧沿用电边界，适用于厚度远大于趋肤深度、背面透射可以忽略的连续地。该模型不能验证透射式单元、镂空地或有限板边缘漏辐射。

## 从现有示例开始

在本地建立两个独立输入。复制 [job](../examples/split-patch-job.json) 和 [experiment](../examples/split-patch-experiment.json) 到工作目录的 `pcb-job.json` 和 `pcb-spec.json`。在 job 顶层加入 `"library_stack": "rt5880-cu-air"`。在 job 的 `parameters` 和 spec 的 `model.fixed_parameters` 同时加入以下字段。选择与实际开缝一致的面宽，示例的缝为 0.4 mm。示例的进程号只是占位值，可以从 job 中删除。实际执行使用命令行的进程号与创建时间。

```json
{
  "deembed_in_post": 1,
  "gap_mesh_divisions": 8,
  "bridge_width_mm": 0.4
}
```

先在仓库根目录检查扫描配方。这个命令只构造输入。

```powershell
$python = '.\.venv\Scripts\python.exe'
& $python -m autocst.native_sweep pcb-spec.json pcb-job.json --parameter load_pf --points-pf 0.2 0.3
```

核对材料、扫描边界、预算和激励后，如需本机求解，按[会话说明](SESSION.md)获取一个独立的可见实例。在同一个命令后追加 `--pid $session.cst_pid --creation-time $session.cst_creation_time --execute`。保留唯一一个已保存、空闲的在用工程时还需提供它的完整路径给 `--keep-open`。旧窗口不允许有正在运行的求解任务。受控扫描会额外新建工程。

## 怎样读功率账

逐个原生运行编号读取同极化和交叉极化复反射、缝上电压电流、阻抗、入射功率、返回功率、接受功率及各类耗散。空气层的双程传播相位由实测频率、端口距离和 Air 折射率计算，参考面移到顶铜上表面。使用正时间因子约定。只适用于正入射、仅两个基模可传播的频带。

- 反射的功率占比等于两种极化的复反射模平方之和。返回功率另从原生树读取，核对两者是否相符。
- 将金属、介质和集中元件耗散相加，与接受功率对照。材料分项用来交叉检查，重复相加会把耗散算两遍。理想电容的有功耗散应接近零。
- `points.csv` 中的 `p_*_w` 是瓦，`max_balance_error` 是同一频点各项残差相对入射功率的最大值。默认允许 1% 误差。即使功率账平衡，单元本身仍可能损耗太大，必须另设反射功率要求。
- `terminal_and_power_checks`、`all_adaptive_thresholds_met` 和跨网格复验各自独立。扫描中的状态由原生参数与运行编号对应。不得用空白、默认编号或插值替代未完成的点。

用 `python -m unittest discover -s tests -p test_library_stack.py` 可以验证材料解析、含损耗的功率账、重复计数、负耗散和参考面计算。这组测试使用合成数据，不会启动 CST。
