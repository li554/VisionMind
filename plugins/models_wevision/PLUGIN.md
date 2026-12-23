# WeViSion 示范插件

## 给插件维护者

- 模型 wevision 在 plugin.json 里声明了能力（segment_text、prompt_gen、
  count、ocr、matting）并指向适配器 @adapter.py:WeViSionAdapter。`segment_text`
  由 adapter.segment(text=...) 透传为后端 query；**不支持示例输入**（segment_example
  已移除，示例标注模式会退化为普通分割）。
- 插件在 on_load 里注册四个消费点：promptgen（图生提示词）、wevision.count、
  wevision.ocr、wevision.matting；卸载时按 owner 清理，重复加载不会产生重复项。
  消费点按模型能力 availability 显示，不与某个模型绑定。
- 所有任务都收敛到 service.py 的统一运行契约，适配器与消费点都只是薄壳。
- 本插件在 core/plugins.json 中默认启用（models_wevision: true），但不随附权重，
  需外接权重后才出现在模型菜单。

## 给 Agent 的用法

WeViSion 是**一个普通模型类型**，跟 sam2 / sam3 完全一样：选模型 → 按任务调用统一的
标注/推理入口。它只是支持的任务更多（检测、指代定位、计数、OCR、分割、抠图），
没有专属 action，没有单独的 action 分类，也不往标注界面的「扩展」菜单注册菜单项。
排查「模型没出现在菜单」时看插件加载日志，或用
`core.model_api.capabilities_of("wevision")` 查看能力声明。

任务映射（service 内部使用，界面侧按模型声明的 tasks / 能力自动出现）：

| 任务 id | 说明 | 输出 |
| --- | --- | --- |
| detection | 开集检测 | boxes / scores / labels |
| referring | 文本指代定位（需 query） | boxes |
| point | 点提示定位 | points |
| count_box / count_point | 框计数 / 点计数 | count |
| ocr / ocr_grounding | 文本识别 / 文本定位（后者需 query） | texts（+boxes） |
| segmentation | 分割 | masks / boxes |
| matting | 抠图 | masks（alpha） |

不可用时（缺权重 / 缺推理后端）模型不会出现在菜单的可用列表里，或推理返回
{"ok": false, "status": "unavailable"}，此时直接告诉用户「插件已装好但没有权重」。
matting / segmentation 的 masks 是后端原始对象（可能是 numpy 数组），不要尝试序列化成
JSON 再传回。
