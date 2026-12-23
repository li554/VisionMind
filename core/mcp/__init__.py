# SPDX-License-Identifier: MIT
"""MCP Core 服务（核心模块，不是插件）。

- `core_server.py`：独立服务入口，`python -m core.mcp.core_server`；
- `services/`：数据查询、推理、渲染与 HTTP/MCP 协议实现；
- `launcher.py`：软件内「系统配置 → AI 助手 → MCP 服务」的启停控制器。

放在 core/ 而不是 plugins/：它不通过 plugin.json 注册，不受插件启停控制，
也不该被插件面板当成可选插件展示。
"""
