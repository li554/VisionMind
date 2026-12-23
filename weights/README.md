# 模型权重目录（weights/）

VisionMind **不随源码仓库、安装包或更新包分发任何模型权重**。本目录默认只有本说明；运行时权重由用户在有合法授权的前提下按需下载到本机，仅用于本机推理。

> VisionMind 自有代码和适配器为 MIT；**权重与其上游推理库不适用 MIT**。下载或使用前请阅读各模型的许可证。

## 1. 官方 SAM / SAM 2 / SAM 3（PyTorch 可选路径）

这三条路径直接使用 Meta 官方 Python 推理接口，不再是 Ultralytics 格式；需要 Python 3.10+ 且按官方仓库说明安装对应包。程序不安装、不升级这些包，也不代用户接受 SAM License。

| 模型 | 需安装的官方包 | 权重保存位置（默认，相对项目/用户数据根） | 大小（约） | Meta 官方获取入口 |
| --- | --- | --- | --- | --- |
| `sam_b`（SAM ViT-B） | `segment-anything`（官方源码，Apache-2.0） | `weights/sam/sam_vit_b_01ec64.pth` | 375 MB | [官方直链](https://dl.fbaipublicfiles.com/segment_anything/sam_vit_b_01ec64.pth) · [项目](https://github.com/facebookresearch/segment-anything) |
| `sam_l`（SAM ViT-L） | `segment-anything`（Apache-2.0） | `weights/sam/sam_vit_l_0b3195.pth` | 1.25 GB | [官方直链](https://dl.fbaipublicfiles.com/segment_anything/sam_vit_l_0b3195.pth) |
| `sam_h`（SAM ViT-H） | `segment-anything`（Apache-2.0） | `weights/sam/sam_vit_h_4b8939.pth` | 2.56 GB | [官方直链](https://dl.fbaipublicfiles.com/segment_anything/sam_vit_h_4b8939.pth) |
| `sam2_b`（SAM 2.1 Hiera Base+） | `sam2`（官方源码，Apache-2.0） | `weights/sam2/sam2.1_hiera_base_plus.pt` | 324 MB | [官方直链](https://dl.fbaipublicfiles.com/segment_anything_2/092824/sam2.1_hiera_base_plus.pt) · [项目](https://github.com/facebookresearch/sam2) |
| `sam2_l`（SAM 2.1 Hiera Large） | `sam2`（Apache-2.0） | `weights/sam2/sam2.1_hiera_large.pt` | 898 MB | [官方直链](https://dl.fbaipublicfiles.com/segment_anything_2/092824/sam2.1_hiera_large.pt) |
| `sam3` | `sam3`（官方源码，**SAM License**） | `weights/sam3/sam3.pt` | 以官方页面为准 | [官方项目](https://github.com/facebookresearch/sam3) · [需授权的权重](https://huggingface.co/facebook/sam3) |

- **SAM 3 权重不会自动下载。** 请在 Hugging Face 的 `facebook/sam3` 页面自行阅读并接受 SAM License、申请访问、下载 `sam3.pt`，然后放到上表路径或用设置中的模型路径指向它。官方 `sam3` 源码包请按其仓库说明单独安装；程序仅在模型推理时导入，启动和浏览不需要它。
- SAM 1 / SAM 2 的官方包同样需要用户自行安装；各模型的本地文件缺失或依赖未安装时，应用会提示并禁用对应推理，不影响手动标注和其余功能。
- `plugin.json` 中的下载链接是条目元数据；部分界面/模型管理可展示或按用户操作从官方链接获取权重，这只表示下载便利，不改变许可，也不表示权重属于本项目。发布包内没有权重副本。

配置键：`sam_b_path` / `sam_l_path` / `sam_vit_h_path`、`sam2_b_path` / `sam2_l_path`，以及 `sam3_path`。默认值见 `core/core.json` 的 `model_paths`，可在「设置 → 模型路径」中修改。

## 2. ONNX 交互式分割（可选，零权重随包分发）

`models_sam_onnx` 和 `models_sam2` 的 ONNX 条目只包含适配代码。ONNX Runtime 是推理运行库，不等于权重授权；请按下表从发布来源或官方导出脚本获取，并核对相应上游权重许可。

| 模型 | 默认目标路径（`weights/` 下） | 来源 |
| --- | --- | --- |
| `mobilesam_onnx` | `sam/onnx/mobile_sam.encoder.onnx`；`sam/onnx/sam_vit_h_4b8939.decoder.onnx` | 插件清单登记的公开发布件；或见 MobileSAM 官方导出脚本 |
| `sam_onnx_b` / `sam_onnx_l` | `sam/onnx/<encoder>.onnx` + `<decoder>.onnx` | 官方 SAM 项目导出，或公开导出件 |
| `sam2_onnx_b` / `sam2_onnx_l` | `sam2/onnx/sam2.1_hiera_base_plus.*` 或 `sam2.1_hiera_large.*` 的 `encoder.onnx` / `decoder.onnx` | 官方 SAM 2 项目导出，或公开导出件 |

精确文件名、大小及下载地址以 `plugins/models_sam_onnx/plugin.json` 与 `plugins/models_sam2/plugin.json` 中的 `contributes.models[].catalog.files` 为准。这些条目适用各自权重的上游许可；第三方发布页的托管行为不改变原模型权重的许可。

## 3. 标注细化（可选）

- `vitmatte`：目录 `weights/refine/vitmatte-small-composition-1k/`，模型来源为 [Hugging Face `hustvl/vitmatte-small-composition-1k`](https://huggingface.co/hustvl/vitmatte-small-composition-1k)（MIT）。可选 `model.safetensors`、`config.json`、`preprocessor_config.json`，以及自行导出的 `onnx/model_quantized.onnx` / `model.onnx`。同样不随安装包分发。
- `cascadepsp`：权重目录 `weights/refine/model`（无扩展名，约 271 MB），由可选 `segmentation-refinement` 包或用户从 [CascadePSP 官方发布页](https://github.com/hkchengrex/CascadePSP/releases/tag/v1.0) 获取；该第三方包的依赖与权重许可以其上游为准。
- `hybrid`：不新增权重，只复用本地官方 `sam2_l`（需已安装官方 `sam2`）。

## 4. 开发与发布约定

- 不要把个人下载的权重提交到 Git，也不要放进安装包/便携包/插件包；发布前运行权重清单扫描确认没有二进制权重或镜像。
- 程序仅在本机读取你选择/放置的权重；用户可随时从模型管理移除或替换，移除权重不应删除项目、标注数据或配置。
- 截至本版本，`models_yolo_trained`、Ultralytics 格式的 `sam_b.pt` / `sam_l.pt` / `sam2.1_*.pt` 加载器及旧 `ultralytics_compat` 补丁均已移除；若本机还留有旧权重文件，可自行备份后删除，程序不再加载它们。
- 权重下载页面若显示许可条款、访问申请或地域限制，请以官方页面当前内容为准。SAM / SAM 2 为 Apache-2.0，SAM 3 为自定义 SAM License，三者均不是 MIT。完整第三方说明见根目录 [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md)。
