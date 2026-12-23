# 示例：模型插件

- 本插件演示"模型也可以是插件"：只贡献 `models` 与 `commands`，没有页面。
- 模型 `example_edge_seg` 的包装类在 `model.py`，下载条目在 `plugin.json` 的 `files`。
- 命令 `example_model.describe` 返回当前模型清单的 id 列表。
