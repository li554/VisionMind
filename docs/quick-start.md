# VisionMind 快速上手（用户向）

本页面向使用软件的最终用户：安装、首次启动、日常配置、日志与反馈、备份、校验与卸载。
开发者 / 贡献者测试见 [自动化测试指南](testing-guide.md)；安装器细节见 [安装与使用指南](install-guide.md)。

## 1. 安装与首次启动

- **安装包（Windows 10 22H2+ / 64 位）**：双击 `VisionMind-Setup-<版本>.exe`，按安装向导选择基础 Python
  并补齐私有依赖（只写入安装目录的 `deps\`，不会修改你选择的解释器）。
- **源码 / 开发环境**：在仓库根目录执行 `python -m core.main`（需 Python 3.10+ 与 PySide6、PyTorch 等依赖）。
- 首次启动出现**引导向导**，共三步：
  1. **环境摘要**：展示 Python / PyTorch / CUDA 等检测结果；
  2. **推理来源**：默认「本地推理」；可改选「云端辅助推理」（仅文本/示例推理请求走你自己的服务，
     普通模型与交互式标注仍在本机执行）；
  3. **完成**：保存选择并可用勾选框跳转「模型管理」页下载 / 导入模型权重。

向导选择写入 `runtime_state\first_run.json`（开发态与安装版一致，默认 `%LOCALAPPDATA%\VisionMind\runtime_state\`）。
**更换推理来源**：关闭软件，删除该文件后重新启动，向导会再次出现。

> 云端辅助推理需要配置 `VISIONMIND_CLOUD_API_BASE`（可写入数据根下的 `.env`），按服务端要求可配
> `VISIONMIND_CLOUD_API_TOKEN`。未配置或服务不可达时界面会明确报错，不会静默回退到本地。
> 「云端·需连接」只是未配置 / 未连通的状态提示；请先确认 endpoint 与服务可连通。

## 2. 安装后做什么

1. **模型管理**：下载 / 导入所需模型权重；权重不随安装包捆绑，模型各自有独立版本与许可。
2. **设置 → 远程服务器**（可选）：登记其他机器上的推理服务并刷新其模型列表。
3. **设置 → AI 助手**：配置 LLM 接口与 API Key（仅保存在本机配置中）。
4. **项目大厅**：新建项目并导入图片数据集，进入标注界面手动框选或使用 AI 辅助标注。
5. 点击标题栏 **AI** 按钮打开对话侧栏；点击标题栏 **?** 按钮打开「关于 / 帮助」对话框：
   显示软件版本、离线快速上手、复制诊断信息、打开日志目录、反馈问题（GitHub Issues）、
   检查更新（仅用浏览器打开官方发布页，不下载或执行远程代码）。
6. 插件：**设置 → 插件管理**。测试插件 `testing` 默认关闭；开发示例 / 测试插件默认从普通插件列表隐藏
   （已启用的会标注「开发示例 / 开发测试」），开发者如需查看全部可设 `VISIONMIND_DEV_PLUGINS=1` 后重启。

## 3. 日志、诊断与反馈

- 运行日志/崩溃文件位于 `logs\`（开发态与安装版一致，默认 `%LOCALAPPDATA%\VisionMind\logs\`）。
  - `app.log`：常规运行日志（按大小滚动，如 8 MB × 5 份）；
  - `crash\`：未捕获异常与崩溃转储。
- 标题栏 **? →「复制诊断信息」** 或错误弹窗上的同名按钮：复制软件版本、平台、Python/PySide6 版本、
  目录摘要与附加错误信息。密钥、令牌、Bearer、URL 内嵌凭据与路径中的用户名会自动隐藏，但粘贴到公开
  Issue 前仍请自行检查一遍。
- 反馈渠道：GitHub Issues（仓库地址见 README；离线环境可在「关于」对话框复制诊断信息后到
  https://github.com/li554/VisionMind/issues 提交）。请附上复现步骤、诊断信息与相关日志片段。

## 4. 备份与恢复

- **备份**：退出软件后，整体复制用户数据目录（默认 `%LOCALAPPDATA%\VisionMind`，含 `settings\` 用户设置、`flow_configs\` 流程配置、`plugins\` 用户插件、`agent_sessions\` 对话记录、`logs\` 日志、`runtime_state\` 运行状态等）以及用户主目录下的
  `VisionMindProjects\` 项目数据（若在配置界面改过「项目根目录」，复制该目录）到安全位置。
- **恢复**：退出软件，将备份的用户数据目录与 `VisionMindProjects\` 放回原位置（便携版在安装目录，安装版/开发态默认在 `%LOCALAPPDATA%\VisionMind`）。
- 模型权重较大，位于独立的 `weights\` / 缓存目录，可按需另行备份，不必随每次备份复制。
- 卸载默认不会删除用户数据目录、`deps\` 或项目数据；需要彻底清理时请先备份再手动删除。

## 5. 校验安装包 / 备份（可选）

发布页若附带 `SHA256SUMS.txt`（或对应校验值），下载后在 PowerShell 中核对：

```powershell
Get-FileHash -Algorithm SHA256 .\VisionMind-Setup-<版本>.exe
# 将输出与发布页公布的 SHA256 值逐字比对（忽略大小写）
```

- 校验值只作完整性核对；**没有公开校验值时不要相信第三方转发的哈希**，请从官方发布页获取。
- 备份完整性可用同一命令对备份压缩包计算 SHA256 并留存记录。

## 6. 卸载

- **安装版**：开始菜单 → VisionMind → **卸载 VisionMind**；卸载器只移除程序文件，保留 `deps\`、用户数据与项目数据。
- **便携版**：删除解压目录即可；如需清理配置，再删除 `%LOCALAPPDATA%\VisionMind`（若存在）。
- 需要彻底清理时，在确认备份后手动删除安装目录、`%LOCALAPPDATA%\VisionMind` 与旧版遗留的
  `D:\VisionMindProjects`（旧目录不会自动迁移或删除）。

## 7. 测试与 CI（开发者）

- 本地运行相关无头单测（示例）：

  ```powershell
  $env:QT_QPA_PLATFORM = "offscreen"
  python -u tests/run_all.py            # 全部 L1 单测
  python tests/common/test_version_consistency.py
  python tests/plugin/test_about_dialog.py
  ```

- 仓库包含静态检查（SPDX / QML 规则 / 死代码扫描等）与 L1 单测的 GitHub Actions 工作流；
  CI 是否通过以仓库 Actions 页面的实际运行结果为准，不使用静态的「build passing」徽章。
- 完整客户端回放 / Agent 场景需要模型权重、GPU 或外部服务，不在免费 CI 上运行；请在本机按
  [自动化测试指南](testing-guide.md) 执行。测试不会调用远端模型收费服务，除非你自己配置了相应环境变量。
