# VisionMind 第三方软件与模型声明 / Third-Party Notices

VisionMind 自有代码采用 [MIT License](LICENSE)。本文件说明随附第三方组件与**可单独安装/下载**的组件；它们各自保留上游许可证，不因本项目采用 MIT 而改变。

## 随应用运行的主要第三方软件

| 组件 | 用途 | 上游许可证 | 获取条款/源码 |
| --- | --- | --- | --- |
| Qt for Python（PySide6） | Qt 6 桌面界面 | LGPL-3.0（亦提供 GPL 与商业许可） | https://doc.qt.io/qtforpython-6/licenses.html |
| Qt 6（Shiboken / Qt 库） | QML 与界面运行时 | LGPL-3.0 / GPLv3 / 商业 | https://www.qt.io/licensing/ |
| OpenCV（opencv-python） | 图像处理 | OpenCV Apache-2.0；opencv-python 封装 MIT | https://github.com/opencv/opencv/blob/4.x/LICENSE ；https://github.com/opencv/opencv-python/blob/main/LICENSE-3RD-PARTY.txt |
| NumPy | 数值计算 | BSD-3-Clause | https://numpy.org/doc/stable/license.html |
| Pillow | 图像读写 | MIT-CMU（HPND） | https://python-pillow.org/ |
| ONNX Runtime | ONNX 模型推理 | MIT | https://github.com/microsoft/onnxruntime/blob/main/LICENSE |
| PyTorch | 官方 SAM 系列模型运行时（可选） | BSD-3-Clause | https://github.com/pytorch/pytorch/blob/main/LICENSE |
| HTTP/服务依赖（FastAPI、Starlette、Uvicorn 等） | 本地服务（可选） | MIT / BSD / Apache-2.0 | 以安装包元数据与上游许可为准 |

**PySide6 / Qt 是 LGPL-3.0 组件，不是 MIT 组件。** 分发安装包时应保留其版权和许可文本、允许用户替换 Qt 动态库，并遵守 LGPL-3.0 对反向工程条款的限制；本仓库不使用商业版 Qt 或额外 Qt 插件。详情见随附安装包中的 `THIRD_PARTY_NOTICES.md`、`LICENSE` 与 Qt 许可资源。

## 官方模型推理包（不随 VisionMind 分发）

| 包 / 模型 | 用途 | 许可证 | 项目与权重入口 |
| --- | --- | --- | --- |
| `segment-anything`（Meta SAM）及官方 ViT-B/L/H | SAM 1 交互式分割 | Apache-2.0 | https://github.com/facebookresearch/segment-anything |
| `sam2`（Meta SAM 2）及 SAM 2.1 Hiera Base+/Large | 交互式/多掩码分割 | Apache-2.0 | https://github.com/facebookresearch/sam2 |
| `sam3`（Meta SAM 3）及 `sam3.pt` | 文本/几何提示分割 | **SAM License**（自定义） | https://github.com/facebookresearch/sam3 ；https://huggingface.co/facebook/sam3 |

VisionMind 的插件仅适配这些官方库的公开 Python 接口。**本仓库和安装包不捆绑、不镜像托管，也不自动下载 SAM 1 / SAM 2 / SAM 3 的推理权重**；软件只提供 Meta 官方页面/直链，由用户自行确认许可并下载。SAM 3 的权重需要用户遵守 SAM License，包括其使用范围、可接受使用与再分发条件；MIT 仅适用于 VisionMind 自有代码，不授予任何模型权重或上游实现的权利。

中性推理后端 `onnxruntime` 随依赖安装，本身不能替代具体模型的权重许可。插件目录中的 ONNX 模型条目各自遵循权重上游许可；用户自行准备的权重不因转换格式而改变原许可。

## 可选模型插件

- `models_wevision`：可选，依赖未随安装器分发的 `WeVisOne` 上游包，遵循其上游许可证；不安装时不提供该插件推理。
- `models_sam` / `models_sam2` / `models_sam_onnx` 的 ONNX 条目：只包含推理适配代码，无权重；请核对每个下载页的权重许可。
- 其余 `example_model`、`models_refine` 为 MIT 自有适配代码，实际可选依赖/权重各自遵循上游条款。

## 设计参考与致谢（非捆绑代码）

- [CoreCoder](https://github.com/he-yufeng/CoreCoder)（MIT）：内置 Agent 的 LLM 工具调用与上下文管理模式参考。
- [DeepSeek Harness](https://github.com/deepseek-ai/deepseek-harness)（MIT）：Agent 侧栏的视觉与交互参考。
- [X-AnyLabeling](https://github.com/CVHub520/X-AnyLabeling)：仅作为社区工具与部分公开权重索引的参考；其代码没有复制进本项目，X-AnyLabeling 自身的 GPL-3.0 不自动适用于独立下载的权重或 VisionMind。

如发现声明遗漏或上游许可有更新，请以对应版本的上游许可文本为准并提交 issue。
