# 同一 CST 窗口下的双工程并行

更新时间：2026-12-17

先在同一个专用 CST Design Environment 窗口中准备两份独立工程，再通过各自的 Model3D 句柄异步启动。两个标签页能同时显示“运行中”，仍需核对求解进程是否都在消耗 CPU 时间、两份日志是否持续更新，以及每个工程能否独立保存和读回。

[Python 接口](../autocst/paired_projects.py)供管理独立 ResearchSession 的本地脚本使用。已有持久队列保持原来的执行方式。不要将同一组运行目录同时交给独立脚本与队列 Runner。

## 使用步骤

1. 先核算两个工程同时增长的内存、系统提交余量、磁盘与许可证。使用专用空窗口。按使用者要求决定窗口是否最小化。不要复用带有个人工程的窗口。
2. 按[研究工作流](RESEARCH_WORKFLOW.md)校验每份任务，指定同一个进程号及其创建时间，分配两个全新的运行目录。对两个 ResearchSession 分别调用 `prepare()` 后再启动。调用者保留每个工程的输入、资源监视、停止条件与运行身份。监视频域四面体工作进程可选用 `psutil`。
3. 准备好 `left` 和 `right` 之后，在调用者现有的资源监视循环中使用下列操作。每轮采样要早于关闭任何项目。

```python
from autocst.paired_projects import start_pair, sample_pair, overlap_seconds

# Run once for two verified and independently prepared ResearchSession objects.
start_pair(left, right)
samples = []

# Inside the existing bounded supervisory loop, for example every two seconds.
samples.append(sample_pair(left, right))
states = [left.poll(), right.poll()]

# After the final sample, inspect both independent completion receipts.
observed_seconds = overlap_seconds(samples)
```

4. 只有各自返回成功和新结果证据、完成保存及读回后，才记录该工程已完成。由调用者对两项结果分别执行 `finish()` 和所需的物理校验。两项完成时间可能不同。不要用当前活动标签页来定位工程。
5. 如果第二次提交失败，先检查两份启动意图、确认记录和实时状态。保留第一项的现场。接口不重试启动，也不结束进程。若只能串行，按资源和许可条件使用两个专用窗口及新的独立运行目录。

## 如何读并行证据

默认仅统计满足下列条件的相邻采样间隔。两项在前后两次取样时均为运行中，窗口进程号和创建时间不变，已绑定工程没有变化，间隔不超过 5 秒，两个相同的独立频域四面体工作进程各自的 CPU 时间增加超过 0.1 秒。采样间隔按真实经过的时间累计。多核计算时，一个工作进程的 CPU 时间增量可以超过墙钟间隔。

此估计无法证明每个瞬间的并行度，也不能给出加速比。只有一个进程、进程号复用、采样丢失或增加了其他工作进程时，可能没有可计入的间隔。此时检查工程日志和许可证队列。其他求解器需提供匹配的工作进程采样器。每次记录包含本地路径，外发前移除与读者无关的信息。

`python -B -m unittest discover -s tests -p test_paired_projects.py` 使用模拟对象检查绑定、重复启动保护、部分失败与并行计时。真实并行能力还取决于本机版本、求解器、许可和资源。
