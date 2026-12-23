# WeViSion 插件（统一运行契约 / 消费点）

一个「多任务模型」插件的实现骨架：模型只声明能力与适配器，所有任务收敛到
service 层的统一运行契约，再由消费点暴露给标注界面。

当前状态：**骨架**——接口齐全、清单合法、可被框架加载；没有权重，也不加载真实大模型，
因此所有推理调用都会明确回报「不可用」，而不是静默返回空结果。

## 文件

    plugins/models_wevision/
      plugin.json     插件清单（模型声明）
      provider.py     WeViSionWrapper：框架要求的模型外观（load 只检查权重）
      adapter.py      WeViSionAdapter：available() / run() / segment() / prompt_from_image()
      service.py      WeVisOneService：统一运行契约、lazy 加载、串行锁、后台线程
      consumers.py    消费点注册：wevision.count / wevision.ocr / wevision.matting
      plugin.py       插件入口：on_load 注册、on_unload 清理、幂等保护
      PLUGIN.md       给 Agent 的用法说明

## 7 类任务（9 个任务 id）

| 任务族 | 任务 id | 说明 | 需要 query/boxes/points |
| --- | --- | --- | --- |
| 检测 | detection | 开集目标检测，返回 boxes/scores/labels | 否 |
| 指代定位 | referring | 文本指代定位（GBERT 式） | query 必填 |
| 点提示 | point | 点提示定位 | points 可选 |
| 计数 | count_box / count_point | 框计数 / 点计数，返回 count | 否 |
| OCR | ocr / ocr_grounding | 文本识别 / 文本定位 | ocr_grounding 的 query 必填 |
| 分割 | segmentation | 返回 masks/boxes | boxes/points 可选 |
| 抠图 | matting | 返回 alpha masks | 否 |

任务名大小写不敏感，并接受别名（det/seg/count/grounding/alpha 等，见 service.py 的 TASK_ALIASES）。

## 统一运行契约

    WeVisOneService.run(model_id="wevision", task="detection", image=None,
                        query=None, boxes=None, points=None, dry_run=False) -> dict

返回结构固定：

    {
      "status": "ok" | "empty",
      "task": "detection",
      "boxes": [], "scores": [], "labels": [],
      "points": [], "masks": [], "texts": [],
      "count": 0,
      "raw": <后端原始输出>
    }

* image 可以是图片路径（str / os.PathLike）或已解码的 ndarray；
* 模型不可用（缺权重、缺推理库、未注册后端）时抛 WeVisOneUnavailable，
  绝不返回半成品 dict；
* 参数非法（未知 task、image 为空、referring/ocr_grounding 缺 query）抛 ValueError；
* dry_run=True 只校验参数并返回空结构，不探测后端（界面预演 / 契约自测用）；
* run_async(...) 在单线程池里跑 run() 并返回 concurrent.futures.Future；
* 串行锁保证同一时刻只有一个推理在跑，lazy 探测失败的结果会被缓存，不会反复 import/加载。

## 权重获取

按以下顺序查找（service.resolve_weight_paths / provider.load 都走同一套）：

1. ModelFactory 注册表的 weight_path_key —— core.json 的 model_paths.files 里配置的路径；
2. 模型清单条目的 catalog.files（相对 resource_root 的 target/filename）；
3. 环境变量 VISIONMIND_WEIGHTS_DIR 下的 wevision.pth / wevision.pt / wevision.safetensors。

注意：plugin.json 里 requireWeights=true，框架会清空清单里的 catalog/files，
所以默认情况下这三处都找不到权重，service 会保持「不可用」状态。

接入真实模型时：

1. 把权重放到上述任一位置；
2. 在插件里调用 service.set_backend_factory(factory)，
   factory(model_id, weight_files) 返回带 infer(task, image, query, boxes, points) 方法的对象；
3. provider.load() 改为真正构造后端，adapter/service 无需改动。

## 消费点（标注界面）

| 消费点 id | 标签 | 任务 |
| --- | --- | --- |
| promptgen | 看图生成提示词 | 图生提示词（既有，能力 prompt_gen） |
| wevision.count | WeViSion：计数 | count_box / count_point |
| wevision.ocr | WeViSion：文字识别 | ocr / ocr_grounding |
| wevision.matting | WeViSion：抠图 | matting |

执行体统一返回 {"ok": bool, "message": str, "result": dict}，异常不外抛。
required_capability 只在模型真的声明了 count/ocr/matting 时才填；框架的
MODEL_CAPABILITIES 已收录这三项与 segment_text/prompt_gen，plugin.json 声明的能力
集合就是 segment_text、prompt_gen、count、ocr、matting（不含已移除的 segment_example）。

## Agent 动作

无。WeViSion 只是模型清单里的一个类型（跟 sam2 / sam3 一样），推理走统一模型接口
（模型菜单 / annotate.* / 按能力显示的消费点）：**不提供**专属 Agent 动作，不注册
扩展菜单项，因此动作库里也不会出现「模型」分类。

## 当前限制

* 没有权重、没有推理实现：service.available() 恒为 False，所有 run() 抛 WeVisOneUnavailable；
* provider.predict() 恒返回空列表，真实推理必须走 service；
* 只有任务契约与结果归一化，没有可视化（掩码/框的绘制由标注界面负责）；
* 消费点的 scope 都是 both，未做按任务类型细分。

## 验证

    D:/miniconda3/envs/sam3/python.exe -m py_compile plugins/models_wevision/service.py
    D:/miniconda3/envs/sam3/python.exe -c "import json; json.load(open('plugins/models_wevision/plugin.json', encoding='utf-8'))"
