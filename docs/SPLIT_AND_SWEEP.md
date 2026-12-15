# 可加载分裂贴片、CST 原生参数扫描与双实例

更新于 2026-12-14。示例是通用工具演示，全部数值来自理想周期单元的计算或工具测试。实际设计应单独建立实验、供电范围、端口和测量记录。

## 怎样选择运行方式

| 问题 | 做法 | 核验重点 |
|---|---|---|
| 缝上的电容是否影响反射 | 固定几何，单独运行开缝、带载和正交极化三种工况 | 核实两个金属面、监测到的复阻抗和激励功率 |
| 已知一组电容要逐点算 | 用 CST 的 Par. Sweep 生成原生结果编号 | 每个编号读取实际参数组合、电压、电流和最后一次网格变化 |
| 两个任务互不依赖 | 用两个可见且空闲的本地实例，分开存储状态和项目 | 比较总用时、内存、求解重叠和复数结果 |
| 下一点需要根据上一次残差决定 | 单任务或有预算的闭环，保留每步决策 | 不提前算未来决策并回填成在线学习 |

CST 的 Optimizer 是另一个入口。选择目标、可调参数、约束和未参与寻优的验证工况后再使用。这里验证了原生参数扫描和两个独立实例，未调用原生 Optimizer。

## 单元的物理约定

示例输入见 [job](../examples/split-patch-job.json) 和 [experiment](../examples/split-patch-experiment.json)。两者用于新建研究任务时要替换会话身份，见[会话说明](SESSION.md)。

- `patch_mm` 为两片金属与中间缝隙的总 x 向跨度，`patch_y_mm` 为 y 向长度。用 `split_gap_mm` 启用分裂拓扑。不指定任何分裂字段时保留原方片模板及其历史文本。
- 在两块金属相对内侧面之间接一只居中元件。点 1 在右，点 2 在左，z 取金属厚度中点。移除元件及专用负载参数并单独登记空载模型即可测开缝对照。禁止在显式负载两端遗留并联测试端口。
- 线元件 `LumpedElement` 默认半径为零。有限宽度的 `LumpedFaceElement` 通过 `bridge_width_mm` 启用。宽度沿 y，须为正并落在面对面的金属范围内。建模时分别在两个端点沿 y 取一条边，用 `Pick.AddEdge` 定义这两条边。创建后核实元件类型、电路参数、端点中心与方向。工程历史记录请求宽度，接口未独立量出实际宽度。使用前检查三维视图和剖分。
- 模型中使用的 `split_gap_mm` 与 `bridge_width_mm` 均须在实验中声明为固定参数或有界变量。线与面的电流分布不同，比较两种模型要另立对照。单次内部阈值合格时，仍应加密网格检查局部电压和复反射，必要时单独检查空气层、模态截断及极化。小信号研究还需把变化量和独立计算间的数值差比较。
- 法向入射。`polarization_deg` 为基本模式相对 Floquet 端口 u 轴请求的角度，取 0 或 90。用 CST 模式图和正交极化对照核对方向。`floquet_modes` 允许 18 或 30。空气侧频带限制在第一衍射级次以下。功率只加两个传播模式。
- 可选 `gap_mesh_divisions` 为 2 到 20 的整数。在缝中央设置长宽等于缝宽、厚度等于金属厚度的真空网格块。调用 `Solid.SetMeshStepwidthTet` 请求最大边长为缝宽除以该数值。核对实际网格和结果变化，命令本身不能证明网格中有多少条边。
- `min_adaptation_passes` 和 `max_adaptation_passes` 默认 3、8，允许 3 到 16，维持 ΔS ≤ 0.02。对敏感结构要独立改变局部网格和最低轮数，核对复反射与局部读数。单次提前达标可能低估误差。

### 参考面

默认 CST 将 Floquet 参考面移到贴片顶部。对近场高阶模式，长距离平移可能放大数值误差。设 `deembed_in_post=1` 时，原生 S 曲线留在上方空气端口，`reflection.csv` 仅对两个法向传播模式乘以 `exp(+j 2 k₀ h)`。这里采用 `exp(+jωt)`，`k₀` 为真空波数，`h` 是空气高度，代入公式前换算到米。原生缝隙电压与电流不自动平移。涉及场乘积时还需核查源相位。不同空气高度与相同网格的独立复验都很重要。原始复曲线、参考面及其换算记录分别保存在 `curve_*.csv`、`model.json` 和启用后处理时的 `reference_planes.json` 中。

## 调用原生参数扫描

从仓库根目录运行。首条命令只输出 JSON 方案，生成的几何历史和扫描宏分开保存。检查输入后在可见的新实例里执行第二步。

```powershell
$py = '.\.venv\Scripts\python.exe'
$scan = @('-m','autocst.native_sweep','examples/split-patch-experiment.json',
          'examples/split-patch-job.json','--parameter','load_pf','--points-pf','0.2','0.3')
& $py @scan
$session = .\Start-CstSession.ps1 -New -Visible | Out-String | ConvertFrom-Json
& $py @scan --execute --pid $session.cst_pid --creation-time $session.cst_creation_time
```

每次明确调用 `--execute` 会新建一个本地扫描，消耗 2 到 8 个参数点的仿真资源。使用空闲的主队列和空白实例。单批调用的超时按各点预留时长之和计算，无法保证 CST 按点中止。失联或超时时先查看 `.autocst/native_sweeps/<编号>/` 里的原始收据和仍在运行的窗口，不自动重发 `Start`。这条短批扫描入口与单任务 Runner 的恢复协议分开。

若同一窗口仅打开了一份要保留的空闲查看工程，在命令末尾附加 `--keep-open '<该工程的完整 .cst 路径>'`。程序会在新建前及求解前两次核对工程列表、原工程路径和空闲状态，并确认扫描工程为当前工程。原工程不会被保存或关闭。默认仍要求空白实例。观察期间保留活动工程，启动前切换标签会使这次启动中止。

1. Python 调用 `StoreDoubleParameter` 定义参数。历史中的 `LumpedElement.SetC` 或 `LumpedFaceElement.SetC` 直接引用这一变量乘以 10⁻¹²，模型重建时读回当前点的法拉值。普通单次任务仍按冻结数值建模。
2. 只允许一个监测已启用的理想电容，扫值必须互异、为正、满足声明的上下界与预算。通过 `ParameterSweep.AddParameter_ArbitraryPoints` 和 `Start` 执行频域扫描，关闭分布式计算。
3. 跳过 CST 当前结果编号 0，通过 `get_parameter_combination` 逐项核对参数与其余固定值。复阻抗与电压电流比均需匹配 `1/(jωC)`。保存每个编号的传播模式、功率、原始 V/I/Z、内部网格变化和汇总。
4. 查看 `report.json` 的逐点记录。退出码 0 表示终端量、功率和各点内部阈值均通过，2 表示扫描点的网格状态不全或超标，1 表示执行或读数失败。通过这些检查仍需独立收敛与工程适用性验证。

2026-12-14 的两点实测调用耗时 86.80 秒。0.20 和 0.30 pF 分别对应原生编号 1 和 2。首点与同设置独立求解的中心复反射差为 1.12 × 10⁻⁸。末次 ΔS 分别为 0.00692 和 0.11145。第二点虽然满足电容端口关系，仍未通过内部网格阈值。结果来自一次工具探针，示例配置只用于演示输入格式。

## 把两条参数扫描曲线留在 CST 窗口里

适用于本工具生成并完成保存的原生单电容扫描。先选定可信的本地扫描记录和一个空闲的可见 CST 窗口。下例沿用上节的 `$session` 与两个参数值，`$root` 指向含有 `.autocst` 的工程根目录。其他扫描请换成对应的 12 位编号和已求解的电容值，单位为 pF。

~~~powershell
$root = (Get-Location).Path
$sweepId = Read-Host '输入上一步输出的 sweep_id'
& $py -m integration.view_sweep $sweepId 0.20 0.30 --root $root --pid $session.cst_pid --creation-time $session.cst_creation_time --view phase --keep-open
~~~

命令复制 `sweep.cst` 和同名结果目录，在副本上按原生结果编号重新提取每个扫描点，与之前的报告和原始数据表比较。进入空窗口后按电容值选择曲线，从 Result Navigator 读回选择编号，再导出图片。副本、核验表、几何图与所选曲线放在 `.autocst/sweep_reviews/<查看编号>/`。保留窗口时，可在这里继续查看结果。省略 `--keep-open` 就在导出后关闭副本。

`--view magnitude` 显示线性幅度，`--view geometry` 只显示结构并导出几何图。相位图显示 CST 端口参考面上的同极化反射。比较两态时应使用同一参考面，取复相位的最短夹角。显示结果不会启动新的仿真，不会改变原有的网格、功率或收敛判定。不要把其他来源的未核实工程传给此命令。

## 离线核实单个频点

以下命令读取已结束的**单工况**，支持不接元件、单个并联型电阻、电容或电阻与电容并联的分裂贴片。使用 `cst.results` 离线打开原始工程，核对工程摘要、求解日志以及原先导出的曲线，读取 CST 实际激励功率和每个元件的耗散。原生扫描的各点请用对应扫描目录的 `report.json` 复核。

```powershell
& $py -m integration.check_split_cell $runId --frequency-ghz 10
# 双实例任务的 --root 指向含有 .autocst 的单路目录
& $py -m integration.check_split_cell $runId --frequency-ghz 10 --root ".autocst\paired\$pairId\a"
```

- 只在正入射、理想地板、无损介质、首个衍射级次截止频率以下使用。核对 Zmax 仅激励模式 1，以及所有要求的输出模态编号。编号齐全不能确认模场的绝对方向，也不能证明模态截断充分。
- 复数以 `[实部, 虚部]` 存储。端口波和顶面反射分别记录。对已在 CST 内去嵌的结果不重复平移。要求各曲线在指定频率 1 kHz 以内仅有一个样点，拒绝插值。电压和电流保留 CST 原生峰值约定，未按额外功率重新归一化。
- 分开比较 `V/I`、原生阻抗与请求负载，分别记录相对误差。用 `0.5 Re(V I*)` 复核元件耗散，再核对同极化反射、交叉极化反射和元件耗散占实际入射功率的比例之和。默认工具回归容差依次为 10⁻⁴、10⁻⁴、1 µW 和入射功率的 1%。小信号研究要用更严格、针对本任务的分辨力测试。
- 输出分别列出端口与功率检查、模态编号和内部自适应状态。单项不合格仍保留诊断值。计算脚本遇到无效输入、单位不符或不完整的数据会报错。报告中的 `passed` 仅表示这些检查通过，不能替代独立加密或实测。

## 四个已算工况能否分清两种负载

两种负载 A、B 各用两档独立局部网格计算。每个输入由包含 `.autocst` 的目录与原始运行编号组成。以下命令只读取已经关闭的工程，分别对复反射、同极化功率占比给出结论。示例中的 5 是对信号与数值差之比的要求，具体数值应由实验预先确定。

```powershell
& $py -m integration.compare_cells --frequency-ghz 10 --required-ratio 5 `
    --coarse $root1A $id1A $root1B $id1B `
    --fine   $root2A $id2A $root2B $id2B
```

1. 提供四个不同的单工况编号。两档网格中的 A、B 顺序、端接导纳、几何、频率与激励功率必须一致。唯一允许变化的网格参数是局部缝宽请求划分数。每一档内只允许负载发生变化。
2. 取两档网格上 A 到 B 的较小绝对变化作为信号。取 A 和 B 在同一状态下跨网格的较大绝对差作为本次估计的数值底。两者同时偏移时，直接比较两档中的差分可能会低估风险。
3. 只有相应比值严格大于阈值、四个原始任务的端口和数值检查均通过，才把该量的 `eligible` 设为真。数值底恰好为零时输出 `unresolved_floor`，继续做独立复验。退出码 0 仅指复反射通过这一比较，2 表示未通过或分辨力未定。功率通过无法代替复反射通过。
4. 上述命令只涉及两个网格设置。后续若由观测选动作，保留观测编号、选择规则及作出决定的时间，再计算未见的两侧响应和保持对照。

### 用额外工程检查重复性和边界位置

额外选项可以单独使用。下例一共读取八个已关闭的独立工程。第一档网格上将两个状态各重算一次，再对状态 A 分别加高空气层、增大保留模态数。每个对照只能改变指定的一项。空气高度与模态数均需明确记录在两份输入中。

```powershell
& $py -m integration.compare_cells --frequency-ghz 10 --required-ratio 5 `
    --coarse $root1A $id1A $root1B $id1B `
    --fine   $root2A $id2A $root2B $id2B `
    --repeat $root3A $id3A $root3B $id3B `
    --air    $root4A $id4A --modes $root5A $id5A
```

输出的 `mesh_only_ratio` 保留原始双网格结果。`ratio` 的分母增加所有已提供的重复和边界对照后取最大值。任一来源核验失败都会阻止 `eligible`。没有提供的对照不会自动补齐，可以从 `control_ids` 查看实际覆盖范围。

`changes` 逐项给出复反射、同极化功率与短弧相位差。任一反射幅度不超过 0.1 时省去相位。对保存原生端口相位并在后处理中移动参考面的工程，电压和电流按入射单程相位换算到贴片顶面，反射按往返相位换算。直接让 CST 移动参考面的旧例缺少独立的局部相位标定，因此局部相对变化填 `null`。这些附加读数需按实验规定的精度与噪声底另行判断，程序只给出所选反射量相对于已提供数值对照的分辨力。

## 从查看副本检查模场和表面电流

只读一维数据时采用上面的离线复核。需要图形界面时，先给分裂单元实验的 `model.fixed_parameters` 和任务的 `parameters` 各加 `"center_field_monitors": 1`。几何历史会生成中心频率的三维电场和磁场监视器。磁场监视器也给出表面电流。三维数据占用额外的存储空间，优先在选中的单工况使用。求解后再核实结果树。未打开这些监视器的已存工程仍可查看几何和端口模式。

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py -m integration.view_cell $runId --pid $session.cst_pid --creation-time $session.cst_creation_time --ports --view mode
# 有场监视器的独立单元工况
& $py -m integration.view_cell $runId --root ".autocst\paired\$pairId\a" --pid $session.cst_pid --creation-time $session.cst_creation_time --ports --view current --export-current
```

调用前确认使用空闲的指定实例。每次在工具仓库的 `.autocst/view/<查看编号>/` 新建一个副本，包含 `project.cst` 和对应的 `project/` 子目录。将窗口留在所选视图，已有标签保持打开。原工程摘要和已归档的一维曲线单独检查，单一工程文件的摘要不能覆盖整个三维数据库。`review.json` 记录实际结果树和导出的数据摘要，`displayed.json` 只在选中视图后写入。

- `--view` 可选 `geometry`、`mode`、`electric`、`magnetic` 或 `current`。后面三种要求对应的三维结果文件夹内只有一个监视器结果。仅支持此模板及已验证的 CST 英文树名。找不到唯一视图时先查 `review.json`，不猜测文件名。
- `--ports` 在 Zmax 端口的 In 文件夹逐一选择 e1、h1、e2、h2，用 `ASCIIExport` 导出笛卡尔复矢量，检查单位、采样面、坐标范围和重复点。正入射时根据实际数据给出主电场轴与平均复场。用负 z 方向坡印廷通量的面积积分复核基模归一化功率，积分采用非均匀梯形权重和峰值相量的 1/2 系数。两个正交基模逐一检查，求解仍只激励模式 1。回归容差为相对功率、非主轴分量和均匀性偏差各小于 0.001。绝对符号看导出的复场，不能只看模式名。
- `--export-current` 保存 CST 导出的 `surface_current.txt`，包括以毫米为单位的位置、以 A/m 为单位的三个复矢量分量及以平方毫米为单位的面积。三角面采样一般不构成规则网格。不要把上下表面、侧壁、地板和端口面一起求和。面场投影未经独立校准，不能代替端口电流。先检查原生元件阻抗与耗散。

2026-12-14 的独立双极化测试均能显示表面电流，导出 9 × 9 端口场格点。入射功率积分相对原生激励读数的最大差低于 10⁻⁷。两次测试在添加监视器前后的中心复反射差都低于 10⁻¹²。这些数值只描述这两次工具测试。

## 在两个可见实例上运行新工况

下面的 PowerShell 示例用一对独立的研究目录比较两个极化。在最后一行执行前，先检查上一行打印的方案。`psutil` 仅用于双实例的资源检查。使用本机允许的并发许可和两个专用窗口，保持窗口可见。工具不根据一个瞬时 CPU 百分数自动增加并发数。

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py -m pip install 'psutil>=5.9,<8'
$key = "pol-" + [guid]::NewGuid().ToString('N')
$folder = New-Item -ItemType Directory -Path ".autocst\$key"
$spec = Get-Content -Raw examples/split-patch-experiment.json | ConvertFrom-Json
$job = Get-Content -Raw examples/split-patch-job.json | ConvertFrom-Json
$spec.model.fixed_parameters | Add-Member NoteProperty bridge_width_mm 0.5
$job.parameters | Add-Member NoteProperty bridge_width_mm 0.5
$job.PSObject.Properties.Remove('cst_pid')
$spec | ConvertTo-Json -Depth 12 | Set-Content "$folder\spec.json" -Encoding utf8
foreach ($pol in 0,90) {
    $job.parameters.polarization_deg = $pol
    $job | ConvertTo-Json -Depth 12 | Set-Content "$folder\job-$pol.json" -Encoding utf8
}
$a = .\Start-CstSession.ps1 -New -Visible | Out-String | ConvertFrom-Json
$b = .\Start-CstSession.ps1 -New -Visible | Out-String | ConvertFrom-Json
$pair = @('-m','autocst.paired','--key',$key,'--reason','Compare the two polarizations',
          '--lane',"$folder\spec.json","$folder\job-0.json",$a.cst_pid,$a.cst_creation_time,
          '--lane',"$folder\spec.json","$folder\job-90.json",$b.cst_pid,$b.cst_creation_time)
& $py @pair
& $py @pair --execute
```

每路仅限一个结构化频域单元任务，至多 600 秒，模板各设 4 个 CPU。入口检查至少 8 个逻辑处理器和 8 GiB 可用内存。两次会话探测核实进程身份，随后每路还会检查打开的工程有无运行中的求解。两个工作进程使用分开的原生事件、数据库和本地目录。主队列繁忙时不启动这对任务。大模型要另测内存需求，启动检查无法预知峰值。

需要在资源紧张时自动改为依次运行，可在最后一行附加 `--allow-serial`。只有达到双路条件才会并发。否则至少需要 4 个逻辑处理器和 5 GiB 可用内存，运行每个任务前重新检查。`pair.json` 与返回值的 `lane_workers` 为 1 表示依次运行，为 2 表示启用两路。实际重叠仍以日志为准。资源不足时保留已有记录，检查未启动的一路。以上是短算例的工具门限，使用更大的网格前需重新评估内存需求。

`--key` 标识一对任务。重复执行**最后一行**仅查看原任务，不会重新提交。相同键搭配不同输入会被拒绝。重新执行创建 `$key` 的行将产生新的试验。计算期间保留前台 Python 进程。结果在 `.autocst/paired/<编号>/{a,b}/.autocst/research_runs/`。查看 `pair.json` 的两个运行编号和 `outcome.json` 的各路检查与用时。若中断或任一路失败，先检查两个实例和原来的记录，避免重复计费。该入口不提供跨进程崩溃后的自动双路续算。

### 并排查看两路求解进度

使用同一配对键可以在另一个终端提前生成本机进度页。它只读取已有文件，不会调用 CST、分配许可、连接窗口、发起或重启计算。页面会显示最近读到的网格轮次、单元数、频点序号和终态。需要观察三维建模时仍用前面的可见会话和模型预览。

```powershell
$pairId = & $py -c "import hashlib, sys; print(hashlib.sha256(sys.argv[1].encode()).hexdigest()[:16])" $key
& $py -m integration.watch_pairs $pairId --watch-seconds 1200
```

在本机打开命令输出的 `index.html`。最多可连续提供 8 个配对编号。页面每 5 秒重读本地文件，全部配对都有终态记录或超过观察时间后，工具写下静态页面并退出。省略时长则只写一次。没有网络监听端口。输出在 `.autocst/pair_views`，与原始工程分开。若手动中断观察，可以用同一命令去掉时长再生成静态版本。

日志可能延迟写入。轮次和频点序号分别计数，不能用来推算剩余时间。进度页只复述配对任务的数值检查，达到终态可能包含失败。停止观察不会取消求解。对反射与局部场的科学判断仍要回到原工程与独立对照。

## 复核两个可见实例的加速效果

从两个已有且内部数值检查通过的短周期单元记录中，复用各自的参数和建模历史。两条命令使用当前用户已获准的本机求解资源。按本机许可证条款和内存余量决定是否运行。此基准不修改全局权限、许可设置或常驻队列的串行规则。

```powershell
& $py -m pip install 'psutil>=5.9,<8'
$a = .\Start-CstSession.ps1 -New -Visible | Out-String | ConvertFrom-Json
$b = .\Start-CstSession.ps1 -New -Visible | Out-String | ConvertFrom-Json
& $py -m integration.dual_benchmark --lane $runA $a.cst_pid $a.cst_creation_time --lane $runB $b.cst_pid $b.cst_creation_time
```

基准每路仅重算一个已完成的 `metasurface` 任务。每路模板的 CPU 上限为 4，单任务时限至多 600 秒。入口检查至少 8 个逻辑处理器和 8 GiB 可用内存，实际内存峰值依模型而变。两路在 `.autocst/dual/<编号>/{a,b}` 使用独立实现快照、数据库、运行锁和工程。出现问题时用对应目录的 `--root` 检查原任务，不在主队列重发。离线读取见[结果说明](SAVED_RESULTS.md)。

本机一次小模型配对试算中，两个 3 频点工况各保留 9 秒观察时间。相同入队到终态口径下，串行合计 97.31 秒，同时运行用时 55.54 秒，约 1.75 倍。两路原生阻塞调用重叠 12.94 秒，按求解器日志从第一轮细化到结束计算交叠约 6 秒。最低可用内存 10.72 GiB。两路分别与原串行结果的最终网格数量相同，复反射最大绝对差 2.54 × 10⁻⁷。网格数量相同不能证明剖分完全一致。此数字包含建模、预览与导出，无法推算其他规模或并发数的加速比。
