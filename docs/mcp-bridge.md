# MCP 服务（Core）

VisionMind 提供独立的 MCP 服务，**不依赖桌面程序运行**，用于让外部 AI 客户端查询项目数据、
调用模型标注、渲染标注预览图。

- 代码位置：`plugins/mcp_bridge/`
- 默认端点：`http://127.0.0.1:8792/mcp`
- 特点：无 Qt/主窗口依赖、模型在标注工具内部自动加载、批量一次跑完、支持中途取消

> 旧的内嵌 MCP 插件（随软件启动、8791 端口）已移除，请使用本服务。

## 1. 启动

```bash
python -m plugins.mcp_bridge.core_server \
  --host 127.0.0.1 \
  --port 8792 \
  --projects-dir D:/VisionMindProjects \
  --token <自定义 token；缺省自动生成并打印>
```

- 鉴权：请求头 `Authorization: Bearer <token>`，或 `X-API-Key: <token>`；
- 健康检查：`GET http://127.0.0.1:8792/health`；
- 服务默认只监听回环地址。

## 2. 客户端配置

通用 MCP（Streamable HTTP）：

```json
{
  "mcpServers": {
    "visionmind": {
      "url": "http://127.0.0.1:8792/mcp",
      "headers": {"Authorization": "Bearer <token>"}
    }
  }
}
```

Claude Code CLI：

```bash
claude mcp add --transport http visionmind http://127.0.0.1:8792/mcp \
  --header "Authorization: Bearer <token>"
```

## 3. 工具

### 数据查询（只读）

| 工具 | 说明 |
|---|---|
| `project_list` | 项目列表、图片数、标注文件数 |
| `project_get` | 项目详情：任务类型、类别、规则、统计、版本 |
| `dataset_summary` | 已标注/未标注、类别分布、划分分布 |
| `image_list` | 按关键字/已标注/划分分页列图片 |
| `image_get` | 图片宽高、标注数、划分 |
| `annotation_get` | 读取指定图片标注 |
| `annotation_stats` | 项目级标注统计 |
| `dataset_version_list` | 数据集版本列表 |
| `model_list` | 内置/自定义模型、角色、能力、权重状态 |

### 标注（模型自动加载 + 默认写回）

| 工具 | 模型角色 | 必需输入 |
|---|---|---|
| `annotate_text` | example（sam3 / yoloe-*） | `text` |
| `annotate_example` | example / fs_* | `examples[{image,bbox,label?}]` |
| `annotate_interactive` | interactive（SAM/SAM2/HQ-SAM/MobileSAM） | 每图 `boxes` 或 `points` |
| `annotate_plain` | plain（用户训练 YOLO） | `model`（可传本地权重） |
| `refine_annotations` | refine（vitmatte/cascadepsp） | 每图 `bbox` |

- `model` 可以是模型名，也可以是
  `{"weight_path": "...", "model_type": "sam3", "role": "example"}` 的本地权重对象；
- 批量参数：`images` 或 `selector`，一次调用跑完全部图片并返回
  `{processed, saved, failed, errors, cancelled}`；
- 默认 `save=true`、`write_mode=replace`；可设 `skip_existing`、`include_results`、
  `max_images`、`fail_fast`；
- 取消：对长调用发送 MCP `notifications/cancelled`（带 requestId），服务端在下一张图前停止。

### 渲染

`render_annotated_image`：把标注画到图上，返回 MCP 图片内容（base64）与保存路径。

```json
{
  "project": "自然图像",
  "image": "ADE_val_00000022.jpg",
  "response_mode": "auto",
  "max_width": 1600,
  "crop": {"bbox": [0, 0, 400, 365], "padding": 10},
  "style": {"show_boxes": true, "show_masks": true, "show_labels": true}
}
```

- `response_mode=auto`：返回图片 + 路径；`inline` 强制返回图片；`path` 只返回路径；
- 默认保存到 `D:\VisionMindProjects\<项目>\.renders\<图片名>_annotated.jpg`。

## 4. 示例调用

```bash
curl -s http://127.0.0.1:8792/mcp \
  -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{
        "name":"project_list","arguments":{}}}'
```

## 5. 软件内开关

软件启动时**不会自动启动** MCP。需要时在
「系统配置 → AI 助手 → MCP 服务」中点击：

- **启动 MCP 服务** / **停止 MCP 服务**：立即启动或停止独立 MCP 进程；
- **MCP 监听地址 / 端口**：修改后需停止再启动生效；
- **关闭软件时关闭 MCP**（默认开启）：关闭软件时停止由软件启动的 MCP；
  关闭该选项后 MCP 独立常驻，软件退出不影响它。

启动后 token 写入 `output/state/mcp_core.json`（运行状态目录，不纳入版本库），
客户端从该文件读取 token。若 MCP 已在运行，点击启动只会复用，不会重复拉起。

## 6. CLI（vm）

安装包提供 `vm` 命令（安装时勾选加入 PATH）：

```text
vm start              启动软件
vm mcp status         查看 MCP 状态
vm mcp start|stop     启动/停止 MCP
vm mcp restart        重启 MCP
vm mcp token          打印 token
```

`vm mcp` 与软件内的启停开关管理同一个 MCP 进程和 token 文件；
从 CLI 启动的 MCP 是独立进程，不受软件退出开关影响，需要用 `vm mcp stop` 停止。

## 7. 安全

- 只监听 `127.0.0.1`；
- 使用 Bearer token 鉴权，token 由启动参数或环境变量提供，不写入仓库；
- 数据写入通过项目目录完成，建议先确认项目路径再调用写操作。
