# 已归档的 CST 场文件和网格怎样节省空间

更新时间：2026-12-18

[场数据核对工具](../autocst/field_storage.py)先检查清单、文件身份和 SHA-256。默认只读。确认工程已关闭、证据已归档、校验已完成且没有其他写入者时，可以为清单里的普通场文件启用 Windows NTFS 透明压缩。文件名和读取路径保持不变。请保留原始归档。

## 从已核对的结果中选择文件

1. 协调程序先核对求解已结束、输出完整、复数数据可读、日志和输入已封存。若项目失败、被中断或仍在写入，先保留现场。
2. 从可信归档中取得每个文件的完整 SHA-256。清单包含 `state` 和 `files` 两项。前者只有在完成上述检查后才写为 `closed_verified`。后者将逐个相对路径映射到由 64 个小写十六进制字符表示的 SHA-256 摘要。工具不会从一个状态字符串推断 CST 已经关闭。
3. 选择一个受信任、固定的本地目录作为根目录。清单路径使用正斜杠，限定为英文字母、数字、空格、下划线、连字符和点组成的常见路径。默认模式只接受小写扩展名 `.ffs` 和文件名 `FieldSetFile.fsf`。工程文件、网格、活动缓存和目录都不能使用这份场清单。

下面是结构示意。把占位文字换为对应归档的 SHA-256。清单和输出记录保留在本机。

```json
{
  "state": "closed_verified",
  "files": {
    "case1/port1.ffs": "<verified sha256>",
    "case1/case1/Result/FieldSetFile.fsf": "<verified sha256>"
  }
}
```

## 先预览，再选择是否执行

在 AutoCST 仓库根目录运行预览。每一行显示文件路径、逻辑字节数、文件摘要以及同一个清单摘要 `manifest_sha256`。先检查清单与所有文件是否确属本次范围。

```powershell
python -B -m autocst.field_storage .\archive .\closed.json
```

在固定本地 NTFS 卷上确认执行时，将预览得到的清单摘要传入下列命令。预览之后改动清单需要重新核对。

```powershell
python -B -m autocst.field_storage .\archive .\closed.json --apply-sha256 "替换为预览的清单摘要"
```

执行前逐项校验完整列表，拒绝越界路径、重复对象、重解析点、多重硬链接、空文件及摘要不符。执行时逐个取得[独占文件句柄](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-createfilew)，在同一句柄上先验证、再请求[文件系统压缩](https://learn.microsoft.com/en-us/windows/win32/api/winioctl/ni-winioctl-fsctl_set_compression)，最后重新读取全部字节。已有压缩的文件仍要校验。请勿在有人能够同时替换路径的目录中运行。

若中途失败，前面完成的文件可能已经压缩。保留已输出的逐行记录，排查占用、空间或摘要变化，核对后可用同一清单继续。工具不删除文件。需要恢复未压缩存储时，预留展开空间，按[微软的 compact 命令说明](https://learn.microsoft.com/en-us/windows-server/administration/windows-commands/compact)逐一对明确文件使用 `/U`，完成后再做只读核对。

## 只处理已封存的网格

需要单独节省网格占用时，先核对工程已关闭，原生求解成功、结果回读完成，归档中保存的网格摘要与本机文件逐项一致。把结项时记录的 SHA-256 写入另一份清单。这个选项只改变 NTFS 的存储方式，不重画网格。它不允许其他后缀为 `.slim` 的文件，也不接受场文件。

```json
{
  "state": "closed_mesh_verified",
  "files": {
    "case1/case1/Result/3d.slim": "<archived mesh sha256>"
  }
}
```

预览和执行两次都要指定 `--mesh-only`。场清单与网格清单不能互用。网格所在的工程目录必须在指定根目录之下。

```powershell
python -B -m autocst.field_storage .\archive .\meshes.json --mesh-only
python -B -m autocst.field_storage .\archive .\meshes.json --mesh-only --apply-sha256 "替换为网格清单的预览摘要"
```

## 同一个工程还保留其他网格文件时

先使用已验证的项目清单检查主网格、工程文件和结果记录，逐项确认本机工程已关闭。需要节省更多空间时，可将下列四个文件中实际存在且已核对的项目放到单独的清单。每个路径必须在对应工程的 `Result` 下。

- `3do.slim`
- `Mesh_Input.Entities2Mesh.tet`
- `sat.tet`
- `tetquality.tet`

新清单的 `state` 使用 `closed_mesh_support_verified`。如果历史归档中只登记了主网格的摘要，先对配套文件逐一计算独立摘要并在本机保存。该摘要只支持验证压缩前后的字节一致性，不能追溯证明文件从结项至今一直未变。程序不会从主网格路径自动寻找或改动配套文件。主网格、配套文件和场数据各自检查，禁止混用不同清单和执行摘要。

```powershell
python -B -m autocst.field_storage .\archive .\support.json --mesh-support
python -B -m autocst.field_storage .\archive .\support.json --mesh-support --apply-sha256 "替换为本清单预览摘要"
```

## 保存方向图时

部分工程在 `Result` 下按端口保存方向图。例如 `farfield (#0000)_1(1).feh` 和 `TotalFarfield_37.fme`。先按前述流程核对工程和原始结果，单独保存精确的路径及摘要，使用 `closed_pattern_verified` 清单。只允许这两种格式，端口号限 1 至 999。监视器编号固定为 `#0000`，模式固定为 1。括号和井号仅在这一文件名的对应位置有效，不允许在目录中使用。其他场数据和数据库保持原状。

```powershell
python -B -m autocst.field_storage .\archive .\patterns.json --pattern-results
python -B -m autocst.field_storage .\archive .\patterns.json --pattern-results --apply-sha256 "替换为本清单预览摘要"
```

## 如何评估效果

输出的 `size` 是原始字节数。压缩收益取决于内容，可能很小。单个文件实际节约量与整卷可用空间变化受不同因素影响。应在下批提交前重新测量磁盘可用量、预计增长、物理内存与提交余量。[同一窗口的双工程调度](PAIRED_PROJECTS.md)仍按各自的资源预算执行。

`python -B -m unittest discover -s tests -p test_field_storage.py -v` 使用临时文件检查路径约束、内容一致性、占用保护与重复执行。真实压缩测试需要支持 NTFS 的 Windows 本机环境。测试不会启动 CST。
