# 示例：任务插件

- 本插件演示"任务也可以是插件"：只贡献 `taskTypes` 与 `commands`，没有页面。
- 新增任务类型 `cls_plugin`（图像分类），默认导出 `coco`，校验器在 `validators.py`。
- 任务类型会出现在"系统配置 → 任务类型"下拉与 Agent 工具面中。
