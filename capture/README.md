# Windows 取样

在能正常连接变频器的原 Observer 电脑上操作。Windows 10 20H2 或更新版本和 Windows 11 自带 PktMon。

1. 退出原 Observer。解压工具包，双击 `Capture-Observer.cmd`，在管理员提示里点「是」。
2. 看到「抓包已开始」后重新打开原 Observer。选一台设备，在 **设备 → 变量列表** 看约 10 秒实时数据。取样时保持参数和设备状态不变。
3. 回到抓包窗口按 Enter。把脚本旁生成的 `Observer-Capture-*.zip` 发回，并附上机型、Observer 版本，以及看到的一个变量名称、读数和单位。窗口也会在 90 秒后自动结束抓包。

每种机型可以分别取一份样本。先取当前方便联机的一种即可。脚本自动筛选 Observer 的 UDP 8090、8091，包含设备搜索所用的广播。若 PktMon 已有其他抓包会话或筛选器，先等它结束再运行。

ZIP 会保存 `observer.pcapng`。如果 Windows 转换失败，ZIP 里会保存 `observer.etl`，也可直接发回。
