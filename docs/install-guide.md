# VisionMind 安装与使用指南

> 适用版本：1.0.0 ｜ Windows 10 22H2+ / 64 位
> 本软件**不打包 Python 运行时**：推理依赖你环境中的 PyTorch，安装器只读取你的
> Python 环境并把私有依赖补装到程序目录的 `deps\`，**绝不修改你选择的解释器**。

---

## 1. 运行前提

| # | 要求 | 说明 |
|---|---|---|
| 1 | Windows 10 22H2+ / 64 位 | — |
| 2 | Python 3.10–3.12（64 位，含 pip） | 3.9 及以下不受支持 |
| 3 | PyTorch（推荐 2.6+）与 torchvision | 唯一的启动阻断项就是"未安装 torch / import torch 失败" |
| 4 | 磁盘约 2 GB | 程序 + 内置依赖；S1 依赖在线下载约 300 MB（CPU）/ 700 MB（GPU） |
| 5 | 联网（首次） | 下载 S1 依赖与模型；可离线手动补齐 |

自查命令（命令提示符）：

```bat
python --version
python -c "import torch; print(torch.__version__, torch.version.cuda)"
```

安装 PyTorch（按显卡选择）：

```bat
:: RTX 50 系列（sm_120，驱动 570+）必须 cu128
pip install --index-url https://download.pytorch.org/whl/cu128 torch torchvision

:: 其他 N 卡可用 cu126；仅 CPU 用 CPU 轮子
pip install --index-url https://download.pytorch.org/whl/cu126 torch torchvision
pip install --index-url https://download.pytorch.org/whl/cpu torch torchvision
```

---

## 2. 安装（VisionMind-Setup）

1. 双击 `VisionMind-Setup-1.0.0.exe`（**免管理员**，默认装到
   `%LocalAppData%\Programs\VisionMind`，可自选目录）。
2. **前置条件页**最先出现：确认上表要求，勾选"我已满足以上前提条件"后继续。
3. 选择安装目录 → 安装器复制文件 → 自动弹出**安装向导**（Tk 窗口），依次完成：
   - **选择基础 Python**（自动扫描 PATH / py 启动器 / 注册表 / conda，可手动选择）
   - **探测**（子进程输出 JSON：Python / torch / CUDA / GPU / ORT providers）
   - **判定**（仅"未安装 torch"阻断；torch < 2.6 一行提示后放行）
   - **依赖补齐**（S1 在线安装到 `deps\`；失败可重试、可跳过，跳过时相关功能置灰）
   - **收尾**（写 `userdata\config\env.json`、创建快捷方式、启动应用）
4. 应用首次启动会弹**首启动向导**（环境摘要 / 推理来源选择 / 跳转模型管理页）。

### 目录布局

```
VisionMind\
├─ VisionMind.exe          # 启动器（自检 torch，唯一阻断项）
├─ app\                    # 程序本体（bootstrap.py、core\、plugins\、resources\、weights\ 内置模型）
├─ deps\                   # 私有补齐依赖（删除该目录 = 还原依赖）
├─ userdata\               # 安装目录可写时在此；否则在 %LOCALAPPDATA%\VisionMind\userdata
│                          # 说明：项目数据默认保存到 D:\VisionMindProjects（可用 VISIONMIND_PROJECTS_DIR 覆盖）
│   └─ config\env.json     # 启动器与安装器的唯一契约
└─ docs\                   # 本文档
```

---

## 3. 便携模式（zip 包）

1. 解压 zip 到任意**可写**目录（如 `D:\Tools\VisionMind`）。
2. 首次运行 `VisionMind.exe`：因尚无 `env.json`，会弹窗提供
   **运行安装向导 / 打开日志 / 退出** —— 选择运行向导完成 Python 选择与依赖补齐。
3. 便携模式下 `userdata\` 落在程序同级目录，随目录整体迁移；目录只读时自动改用
   `%LOCALAPPDATA%\VisionMind\userdata`。
4. 快捷方式、依赖补齐流程与安装版完全一致。

---

## 4. 命令行工具 vm

安装时勾选「将 vm 命令加入用户 PATH」后，重新打开终端即可使用：

```bat
vm start              :: 启动软件
vm mcp status         :: 查看 MCP 状态
vm mcp start          :: 启动 MCP
vm mcp stop           :: 停止 MCP
vm mcp restart        :: 重启 MCP
vm mcp token          :: 打印客户端 token
```

- MCP 默认地址 `http://127.0.0.1:8792/mcp`，token 在
  `userdata\output\state\mcp_core.json`；
- `vm start` 也可在软件已安装目录直接运行 `vm.cmd`；
- 便携 zip 没有自动加 PATH，可在解压目录运行 `vm.cmd`，或手动把该目录加入 PATH。

`vm` 只随安装包发布：源码位于安装器工程 `external\installer\cli\`（打包时复制到安装目录），
仓库根不再包含 `vm.py` / `vm.cmd`。开发态启动软件直接用：

```bat
python -m core.main
```

## 5. 常见问题

### 5.1 启动器提示"未检测到 PyTorch"

- 问题：import torch 失败（唯一阻断项）。
- 办法：按第 1 节命令安装 torch 后点"**重新检测**"。
- 日志：`userdata\logs\launcher.log`（弹窗中点"否"可直接打开日志目录）。

### 5.2 提示 torch < 2.6 / GPU 构建不匹配

- 均**不阻断**：主流程可用；不满足的模型/功能会置灰并标注原因。
- RTX 50 系列遇到 "CUDA 12.1 构建" 提示时，GPU 推理自动降级 CPU；重装 cu128 版可恢复。

### 5.3 依赖补齐失败（V10）

- 向导依赖页可**重试**或**跳过**；跳过时对应功能置灰，修复入口：
  重新运行 `app\installer\wizard.py`（或重装）：

  ```bat
  python "%LocalAppData%\Programs\VisionMind\app\installer\wizard.py" --app-root "%LocalAppData%\Programs\VisionMind\app"
  ```

- 离线补齐：在有网机器上按 `app\requirements-deps.txt` 下载后拷贝，或直接把整个 `deps\`
  目录复制到安装目录。

### 5.4 解释器被删除 / 换了环境

启动器检测到 `base_python` 不存在时会弹窗，选择"运行安装向导"重选 Python 即可，
无需重装软件。

### 5.5 ABI 守卫报错（deps 内出现 torch/numpy）

删除 `deps\` 目录中的 torch / torchvision / numpy 后重试（这些必须来自你的基础环境）。

---

## 6. 卸载

开始菜单 → VisionMind → **卸载 VisionMind**。

- 卸载会移除程序文件；**`deps\`、`userdata\`（配置、输出、日志）与默认项目目录 `D:\VisionMindProjects` 保留**。
- 需要彻底清理：手动删除安装目录，以及（如在）`%LOCALAPPDATA%\VisionMind`。

---

## 7. 模型与文档

- 模型管理页（应用内侧栏"模型管理"）：下载 / 暂停 / 断点续传 / 指定本地路径 / 导入文件夹；
  状态仅 `已就绪 / 缺失 / 下载中`，大小比对只提示不阻断。
- 内置模型：MobileSAM ONNX（点选交互）；SAM2 / SAM3 等按需下载。
- 版本兼容详见 `docs\torch-compat-matrix.md`（模型–最低 torch 对照表）。
