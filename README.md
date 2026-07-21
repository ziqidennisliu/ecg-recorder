# Polar H10 ECG 采集 GUI

本项目是从综合采集工程中独立整理出的 Polar H10 原始 ECG Windows 桌面程序。成品位于 `dist/Polar_GUI.exe`，无需安装 Python 即可运行。

## 1. 技术路径和原理简述

技术路径为：`Tkinter GUI → 后台线程/asyncio → Bleak → Windows WinRT BLE → Polar PMD 服务 → Polar H10`。

- Bleak 扫描名称包含 `POLAR H10` 的低功耗蓝牙设备，连接后由 `polar-python` 操作 Polar Measurement Data（PMD）服务。
- 程序请求 130 Hz、14 bit 原始 ECG 数据流。BLE 回调在后台线程中运行，通过线程安全队列把数据送回 Tkinter 主线程，避免界面阻塞。
- 每个数据包保留 Polar 设备时间戳、PC 单调时钟和 PC 墙上时钟；GUI 按 130 Hz 估算包内每个采样点的时间，并实时绘制最近 10 秒波形。
- Windows 首次使用 GATT 缓存快速连接；若缓存缺少 PMD 特征，会释放连接并进行一次不使用缓存的完整服务刷新。
- CSV 每行对应一个 ECG 采样点，包含包序号、包内序号、Polar 时间戳、估算采样时间、PC 接收时间及 `ecg_uv`。

使用前请打开 Windows 蓝牙，让 H10 佩戴在湿润胸带上以唤醒设备，并关闭 Polar Beat、手表或其他可能占用同一传感器的程序。

## 2. 项目文件结构讲解

```text
polar_gui/
├─ GUI_script/polar/
│  ├─ polar_reader.py        # BLE 扫描、连接、PMD ECG 数据流
│  ├─ polar_gui.py           # Tkinter GUI、实时曲线与 CSV 记录
│  ├─ polar_diagnostic.py    # BLE/GATT 诊断工具
│  ├─ polar_test.py          # 命令行扫描测试
│  ├─ polar_worker.py        # 综合 GUI 的 JSON worker（保留源码）
│  └─ environment.yml        # 原 Conda 环境说明
├─ packaging/
│  ├─ standalone_gui_launcher.py
│  └─ tk_runtime.py          # 冻结程序的 Tcl/Tk 运行时准备
├─ dist/Polar_GUI.exe        # 成品程序（Git 忽略二进制）
├─ run_gui.py                # 源码启动入口
├─ build_exe.ps1             # 64 位一键打包脚本
└─ requirements.txt          # Python 依赖版本
```

源码运行和重新生成 exe：

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe run_gui.py
.\build_exe.ps1
```

## 3. exe 使用方式

1. 打开 Windows 蓝牙，佩戴并唤醒 Polar H10；关闭其他连接 H10 的应用。
2. 双击 `dist/Polar_GUI.exe`，点击 `Scan`，等待约 6 秒。
3. 选择 H10，点击 `Connect + stream ECG`；看到首包提示与波形后即可采集。
4. 确认或修改 `CSV output`，点击 `Start recording` 开始保存，点击 `Stop recording` 结束保存。
5. 结束后点击 `Disconnect`。默认 CSV 位于程序启动目录下的 `data/`。
6. 若提示 PMD 服务不可用，关闭所有其他 Polar 客户端，等待数秒后重新扫描；必要时在 Windows 蓝牙设置中删除设备后重试。

Git 已配置为跟踪源码、脚本和文档；`dist/*.exe`、采集 CSV、虚拟环境及构建缓存不会纳入版本库。
