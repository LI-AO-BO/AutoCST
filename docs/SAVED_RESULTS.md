# 直接查 CST 结果树，复核 RC 负载

更新于 2026-12-14。先按[专用会话](SESSION.md)完成一个算例。下面的读取命令使用 CST 安装包自带的 `cst.results.ProjectFile(..., allow_interactive=False).get_3d()`。查询一个已关工程无需启动设计环境或重新求解。

## 先看路径和坐标，再取复数

```powershell
$python = '.\.venv\Scripts\python.exe'
$runId = '替换为已完成的带载波导运行编号'
& $python -m autocst research result-tree $runId --contains 'Power Stimulated'
& $python -m autocst research read-curve $runId '1D Results\Power\Excitation [1]\Power Stimulated' --native-run-id 0 --limit 401
& $python -m integration.check_loaded_guide $runId
```

```matlab
t = autocst("research", ["result-tree", runId, "--contains", "Power Stimulated"]);
y = autocst("research", ["read-curve", runId, string(t.items(1).treepath), "--limit", "401"]);
disp([y.sample_count, mean(y.real)])
```

| 操作 | Python 的 ResearchService | MCP | 约束 |
|---|---|---|---|
| 查结果树 | `result_tree(run_id, contains)` | `cst_result_tree` | 字面子串过滤，每页最多 100 项，每项列出前 100 个原生编号 |
| 取复曲线 | `read_curve(run_id, treepath, native_run_id)` | `cst_read_curve` | 精确路径，默认原生编号 0，每页最多 2048 点，返回 `x, real, imag` 与坐标轴标签 |

两者都支持从零计数的 `offset` 和每页条数 `limit`。同一 AutoCST 实验运行编号 `run_id` 下，一个树节点可能有多个 CST 原生编号。编号 0 和 1 不自动构成两次独立实验。分页限制的是返回大小，原生库仍读取完整曲线。

仅查询本地运行库中已完成、或导出待处理且具备成功保存与关闭收据的工程。读取会检查工程路径、文件 SHA-256、新求解成功证据、精确结果标识、样本长度及有限性。`matches_original_export=true` 表示全曲线按原 CSV 格式计算出的哈希与轴标签均匹配原始导出记录。新补读的曲线返回 `null`，其哈希可留作后续比较。工程主文件哈希不能覆盖所有外部结果文件。补读不会修改运行结论、替换旧曲线或清除待处理状态。

## 首次校准

RC 波导例子里，`Currents` 和 `Voltages` 下都有频率曲线和 `Signals` 时域曲线。频域检查要求 GHz、V、A、Ω、W 的原生轴标签相符，所有频点相差不超过 1 kHz。1 kHz 用于兼容此算例在 GHz 轴上的浮点存储差异。此处不靠插值拼齐不同网格。

对单模双端口、单个并联 RC 的真空 PEC 波导，读取 `Power Stimulated` 作为实际入射功率。逐点比较电压电流比、CST 阻抗和并联 RC 理论值。再比较峰值相量下的平均功率 `0.5 Re(V I*)` 与元件损耗。最后核对 `1 − |S11|² − |S21|²` 和元件损耗除以入射功率的结果。多模式、有其他损耗或其他端口时须补齐所有功率通道。

2026-12-14 在 CST 2025.2 的 401 点带载示例中，回读的全部 9 条原导出曲线匹配。另取的激励功率为 0.5 W。MATLAB R2025b 独立经 CLI 读到相同功率。以下限值取自首次观察后的软件回归设置，后续新模型需重新校准相量约定。

| 检查量的最大绝对值 | 本次观察 | 回归限值 |
|---|---:|---:|
| 电压电流比与原生阻抗之差 | 2.01 × 10⁻¹⁴ Ω | 10⁻⁶ Ω |
| 电压电流比相对理想并联 RC 的偏差 | 0.09296% | 1% |
| 峰值相量计算的平均功率与原生元件损耗之差 | 1.39 × 10⁻¹⁷ W | 10⁻⁶ W |
| 双端口功率余量与归一化元件损耗之差 | 0.06926% | 1% |

## 观察建模，并检验断开重连

用 `.\Start-CstSession.ps1 -New -Visible` 显示普通 CST 窗口。研究任务可选设顶层整数 `"preview_seconds": 15`。建模后会选中 Components 并缩放到结构，保留 15 秒观察时间，再启动求解。默认 0，最大 60 秒。观察时勿手动编辑、保存或关闭运行工程，避免改变已经冻结的输入。导出时会关闭本次运行工程，保留 CST 主程序和原有工程。

以下命令消耗一次真实频域求解，要求全新空白实例与空闲队列。它提交公开的 10 mm 方贴片样例，重发同一提交键，启动独立单任务进程，断开第一个 MCP 客户端，再通过新连接读取工程。

```powershell
& $python -m integration.verify_foreground --pid $session.cst_pid --creation-time $session.cst_creation_time
```

首次验收的短探针曾在提交前超时。改为独立标准输入和 25 秒上限后复测成功，未单独确定超时成因。客户端断开时执行进程仍在运行，重连后 21 个反射样点与原始导出一致。CST 日志记录单个 Zmax 模式 1 激励，6 次自适应，1779 到 17623 个网格单元，末次 ΔS 为 0.00519。10 GHz 同极化反射相位为 −135.182°，未达到示例的 −90° 目标。首次运行未含之后加入的观察停留。客户端重连不等于杀掉求解进程后仍能恢复，自适应停止也不等于独立网格收敛。
