# OVF Tool GUI App

一个基于 Python + Tkinter 的 Windows 图形界面工具，用于通过 VMware OVF Tool 将 ESXi / vCenter 中的虚拟机导出为 `OVA` 或 `OVF` 文件。

界面语言为简体中文，适合希望减少命令行操作、通过可视化方式完成虚拟机导出的场景。

## 功能特性

- 图形化配置 `ovftool.exe` 路径、服务器地址、账号、密码和默认保存目录
- 支持维护多套服务器配置方案，并在主界面快速切换
- 支持导出为 `OVA` 或 `OVF`
- 支持启用 OVF Tool 压缩参数并选择压缩等级
- 支持根据虚拟机名自动生成导出文件名
- 导出前自动校验参数，并在目标文件已存在时提示是否覆盖
- 实时显示 OVF Tool 输出日志和导出进度
- 每次导出自动写入独立日志文件
- 保留最近导出记录和虚拟机名称历史
- 可在导出完成后自动打开输出目录或日志文件

## 运行环境

- Windows
- Python 3.10 及以上
- 已安装 VMware OVF Tool

本项目不依赖第三方 Python 包，仅使用标准库和 Tkinter。

## 目录说明

当前项目为单文件主程序结构，核心文件如下：

- `ovftool_export_gui.py`：主程序，包含界面、配置管理、导出流程和日志处理
- `run_gui.cmd`：快速启动脚本
- `build_exe_fixed.cmd`：构建独立 EXE 的脚本
- `app_icon.ico`：程序图标
- `config.json`：运行时配置文件
- `logs/`：导出日志目录，运行后自动生成

## 使用方式

### 1. 从源码运行

```bash
py -3 ovftool_export_gui.py
```

或者直接双击：

```bash
run_gui.cmd
```

### 2. 构建独立 EXE

```bash
build_exe_fixed.cmd
```

构建完成后会在 `dist\OVFToolExportGUI.exe` 生成可执行文件。

## 界面使用说明

1. 启动程序后，先点击“配置”
2. 配置 `ovftool.exe` 路径、服务器 IP、账号、密码、默认保存目录和附加参数
3. 返回主界面后填写要导出的虚拟机名称
4. 选择文件命名规则、保存目录和导出格式
5. 如有需要，可启用压缩导出并设置压缩等级
6. 点击“生成命令”预览最终执行命令
7. 点击“开始导出”执行任务

## 配置说明

程序会在工作目录下维护 `config.json`，用于保存：

- 当前选中的配置方案
- 多套服务器配置
- 上一次界面填写内容
- 虚拟机名称历史
- 最近导出记录

导出日志会写入：

```text
logs/<虚拟机名>_<时间戳>.log
```

## 导出流程

程序内部的导出流程大致如下：

```text
用户输入 -> 参数校验 -> 构建 OVF Tool 命令 -> 启动后台线程执行 ->
读取输出日志 -> 解析百分比进度 -> 更新界面 -> 记录导出结果
```

## 命令格式示例

程序最终调用的命令大致类似：

```bash
ovftool.exe --noSSLVerify --compress=9 "vi://用户名:密码@服务器IP/虚拟机名" "D:\Export\demo.ova"
```

实际命令会根据你的配置和选项自动生成。

## 注意事项

- 需要提前正确安装 VMware OVF Tool
- `config.json` 当前会保存服务器账号和密码，请注意本机使用环境
- 如密码、用户名或虚拟机名包含特殊字符，程序会自动进行必要编码
- 如果附加参数中已经手动设置了 `--compress=等级`，程序不会重复追加
- 首次运行后如果没有配置 OVF Tool 路径，可在配置窗口中手动选择或自动检测

## 打包说明

`build_exe_fixed.cmd` 会自动创建 `.venv`、安装 PyInstaller，并执行类似如下命令：

```bash
PyInstaller --noconfirm --onefile --windowed --name OVFToolExportGUI ovftool_export_gui.py
```

## 许可证

当前仓库未单独提供许可证文件。如需开源发布，建议补充 `LICENSE`。
