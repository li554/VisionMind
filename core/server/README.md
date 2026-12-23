# 远端推理服务端（core/server）

把模型放在有 GPU 的机器上，Qt 端只发 HTTP。客户端在「设置 → 远程服务器」里登记这台机器的地址，
模型菜单会实时从它的 `/health` 拉取可用模型 —— 服务端装了新插件，客户端刷新一次就能看到，
不需要改客户端的任何内置文件。

## 安装

```bash
pip install -r core/server/requirements-server.txt
# 模型依赖按所用插件的官方说明另行安装（本仓库不代装、不更新）
# 例如：官方 SAM / SAM2 / SAM3、onnxruntime、WeVisOne
pip install -e <WeVisOne 仓库> --no-deps    # wevision
```

### WeVisOne-VL（2B / 4B）

上游 `requirements.txt` 钉了一些 PyPI 上不存在的版本（例如 `matplotlib==3.11.0`），
直接 `pip install -r` 会整批失败。推荐**独立 conda 环境** + 只钉关键版本：

```bash
conda create -n wevisone python=3.10 -y
conda activate wevisone
pip install torch==2.11.0 torchvision==0.26.0 transformers==5.12.1 \
    numpy==2.2.6 safetensors==0.8.0 qwen_vl_utils==0.0.14 accelerate pillow scipy matplotlib
pip install -e <WeVisOne 仓库> --no-deps
# 权重（含 mask_decoder.pt，缺它会在加载时报 "missing alpha decoder sidecar"）
huggingface-cli download tencent/WeVisOne-VL-2B --local-dir weights/wevision/WeVisOne-VL-2B
```

PyPI 的 Windows torch 是 CPU 版；要用 GPU 请换官方 CUDA 轮子：
`pip install torch==2.11.0 torchvision==0.26.0 --index-url https://download.pytorch.org/whl/cu128`。
`device` 字段留空即 `auto`。

安装验证（本机实测：Windows / Python 3.10 / torch 2.11.0+cpu）：

| 项 | 结果 |
| --- | --- |
| 直接装上游 `requirements.txt` | 失败：`No matching distribution found for matplotlib==3.11.0` |
| 隔离 env 关键版本 | torch 2.11.0+cpu、transformers 5.12.1、numpy 2.2.6 |
| `pip install -e <WeVisOne 仓库> --no-deps` | 成功，`import wevisone_vl` 指向仓库目录 |
| 额外必需 | `fastapi`、`uvicorn`、`opencv-python-headless`（缺 cv2 时服务端启动即 `ModuleNotFoundError: No module named 'cv2'`） |
| 权重体积 | `tencent/WeVisOne-VL-2B` 约 4.70 GB（`model.safetensors` 4.88 GB 前）+ `mask_decoder.pt` 38 MB |

2B 模型 + CPU 实测（core.json 里一条 `wevision` 实例，单图 640×640；有 GPU 会明显更快）：

| task | query | 耗时 | 结果 |
| --- | --- | --- | --- |
| detection | stone | 15.8 s | 1 框 (131.2, 92.2, 361.0, 373.8) |
| segmentation | stone | 11.9 s | 1 框 + 1 掩码 PNG + 1 多边形（轮廓近似） |
| matting | stone | 13.3 s | 1 框 + 1 alpha 掩码 PNG |
| count_box | stone | 6.4 s | 1 框，count=1（文本含 `Total number: 1`） |

以上是统一 wrapper 接口（`contributes.models` → `predict()` → `serialize.results_to_payload`）的实测数字，
四个任务全部 HTTP 200；耗时不含首帧模型加载（另需约 15 s），换 GPU 会明显更快。

三个实测坑：

- WeVisOne 的 `InferenceResult.boxes` 只在像素解码（`<OBJ>`）时填充；`detection` / `count_box`
  这类纯文本任务只回坐标 token，wrapper 需要自己解析 `<box><x1><y1><x2><y2></box>`（归一化到 1000），
  见 `plugins/models_wevision/backend.py` 的 `_parse_boxes`。
- 目标不存在时模型返回 `<box>none</box>`，此时框/掩码为空——这是 WeRef 的拒绝语义（实测拒绝率很高），
  不是故障。先确认 query 在图里确实存在。
- `cv2.findContours` 给的是扁平坐标 `[x1, y1, x2, y2, ...]`，服务端序列化两种形态（点对列表与扁平数组）都接受；
  多边形为空时先看掩码是不是全零。

## 启动

```bash
python core/server.py --core-config core/core.json \
    --host 0.0.0.0 --port 8931 --token secret
# 等价：python -m core.server.run --core-config core/core.json ...
```

- `--core-config` 指向**本地那份 core.json**（客户端同一份文件）；不给就沿用本机那份，给了只读取、不写回；
- `--plugins-dir` 默认仓库 `plugins/`（读各 `plugin.json` 的 `contributes.models`）；
- 令牌也可用环境变量 `VISIONMIND_REMOTE_TOKEN`（与客户端同名）。不给 token 表示不鉴权（仅建议本机使用）。

## 模型来源：插件清单 + 本机 core.json

服务端**没有自己的模型配置**。一个模型由两半组成，两半都在客户端那边定义：

| 一半 | 在哪 | 举例 |
| --- | --- | --- |
| 类型 | 插件 `plugin.json` 的 `contributes.models[]` | `sam_b`、`sam3`、`vitmatte`、`wevision` |
| 实例（权重） | core.json 的 `custom_models.instances`（界面「添加自定义模型」写的） | `my_sam` → 类型 `sam_b` + `weights/sam/sam_vit_b_01ec64.pth` |

```json
{
  "custom_models": {
    "instances": [
      {"name": "my_sam", "type": "sam_b",
       "weight_path": "weights/sam/sam_vit_b_01ec64.pth", "roles": [], "tasks": []},
      {"name": "wevision_2b", "type": "wevision",
       "weight_path": "weights/wevision/WeVisOne-VL-2B", "roles": [], "tasks": []}
    ]
  }
}
```

- `name` 就是请求里的 `model_id`（客户端与服务端共用）；`type` 是清单里的模型类型 id；
- `roles` / `tasks` 留空表示继承类型声明；
- 所以「加一个模型」= 插件里声明类型 + 界面加一个实例，**服务端不用改代码**；
- 只声明类型、没有实例的 `requireWeights` 类型会列进 `/health` 的 `details` 且 `ready=false`，
  请求它返回 501，文案就是客户端那句「模型类型 X 需要指定权重文件：请先在「添加自定义模型」里为它添加一个实例」；
- 服务端只列出**自己装得上**的模型：依赖缺失时该类型不出现在 `details.ready=true` 里，
  客户端也就不会用它。

| 类型（示例） | 服务端需要装 | 支持任务 |
|---|---|---|
| `stub`（内置） | 无 | detect / segment / obb / kpt / count_box（假结果） |
| `sam_b` / `sam_l` / `sam_h` | torch + 官方 `segment-anything` | det / seg |
| `sam2_b` / `sam2_l` / `sam2.1_*` | torch + 官方 `sam2` | det / seg / obb |
| `sam_onnx_b` / `mobilesam_onnx` / `sam2_onnx_b` … | onnxruntime | det / seg（SAM2 ONNX 含 obb） |
| `sam3` | torch + 官方 `sam3` | det / seg / obb |
| `vitmatte` / `hybrid` / `cascadepsp` | torch（ViTMatte 含 transformers，可选 onnxruntime） | seg |
| `wevision` | wevisone_vl（需权重） | detect / obb(近似) / referring / segment / matting / point / ocr / ocr_grounding / count_* |

服务端进程里得装得上该类型的依赖（`torch` / `onnxruntime` / 官方 `sam3` / `wevisone_vl` 等）。
旧的 `yolo_trained` 自训练 YOLO 类型及 `models_yolo_trained` 插件已移除，不再加载。
装不了的机器就别让它跑这个模型 —— 把装了依赖的那台的地址加进客户端的服务器列表即可。


## 接口

`GET /health` → `{"status":"ok","version":"1.3.0","auth":true,"models":["my_sam", ...],"details":[{...}],"plugins":["models_sam", ...],"loaded":["my_sam"]}`

`POST /v1/run`（Header 可带 `Authorization: Bearer <token>`）

```json
{"model_id": "my_sam", "task": "segment", "image": "<base64 png>",
 "prompts": {"boxes": [], "points": [], "texts": [], "conf": 0.25}}
```

响应：

```json
{"model_id":"my_sam","task":"segment","boxes":[[x1,y1,x2,y2]],"scores":[0.9],
 "classes":[0],"points":[[x,y]],"masks":["<base64 灰度 png>"],
 "polygons":[[[x,y],...]],"texts":["..."],"count":2,"elapsed_ms":42.1}
```

坐标是原图像素；`masks` 是灰度 PNG。

## 客户端怎么连过来

服务端和客户端读**同一份** `plugin.json` 的 `contributes.models`，但归属不再靠清单声明：
服务端装了什么、权重在不在，它自己在 `/health` 里报；客户端只登记「到哪里问」。

本机自己就能跑服务端时不用手填地址：「设置 → 远程服务器」→「启动本机服务器」会用
`python core/server.py --core-config <本机 core.json> --plugins-dir <仓库 plugins>` 起一个子进程，
等 `/health` 通过后自动把地址加进列表并刷新；旁边的「停止本机服务器」关掉它（软件退出时
也会停由本次软件启动的进程）。

- 端口：默认 `127.0.0.1:8931`，可用环境变量 `VISIONMIND_LOCAL_SERVER_HOST` /
  `VISIONMIND_LOCAL_SERVER_PORT` 改；
- token：自动生成并写进 `state_dir()/local_inference.json`，同时放进
  `VISIONMIND_REMOTE_TOKEN` 供客户端取 Bearer；
- 日志：`logs_dir()/local_inference.log`，启动失败时卡片提示会带日志尾部几行。

- 界面「设置 → 远程服务器」→「添加服务器」：填名称（如「实验室 4090」）与地址
  （如 `http://192.168.137.1:8931`），令牌只填**环境变量名**（默认 `VISIONMIND_REMOTE_TOKEN`），
  明文不落盘；
- 地址默认必须使用 HTTPS；本机回环地址例外，可信内网确实要用 HTTP 时需在服务器配置里显式设置 `allow_insecure=true`；
- 「刷新」请求 `GET /health`，只有**本次运行刷新成功**才把服务端标为在线并展示其模型；仅存在于磁盘的上次目录会标成「离线」，不能当作在线模型使用；
- 远端模型集中显示在「模型管理器」的「云端推理」卡片列表，不混入本地模型列表；条目显示名称、角色/任务与地址，切换后推理走 `POST /v1/run`，不需要下载权重到客户端；
- 服务端装了新插件、新权重，客户端刷新一次就出现，**不用升级客户端、不用改 core.json**；
- 服务端连不上时保留上次目录用于查看并明确标「离线」，再次刷新成功前不会出现在可用的在线模型列表里。

模型在客户端内部的 id 是 `remote:<服务器id>:<模型id>`（例如 `remote:lab:wevision_2b`），
服务器 id 由名称生成（小写，非法字符换成 `-`；重名自动加 `-2`）。

| 数据 | 位置 |
| --- | --- |
| 服务器列表 | `state_dir()/remote_servers.json`（只有名称、地址、令牌变量名、启用位） |
| 模型目录缓存 | `cache_dir()/remote_models.json`（每台一段，含 `checked_at` 与离线标记） |

- wrapper 只要实现客户端的 `ModelInterface`（`load` / `predict` / `release`）—— 服务端和客户端
  共用同一份代码，没有第二套 `Backend` 基类，也不需要 `serverClass`；
- 启动加载：`python core/server.py --core-config core/core.json --plugins-dir plugins`
  （或环境变量 `VISIONMIND_SERVER_PLUGINS_DIR`）。只校验清单、惰性加载，**不执行插件 `on_load`**；
- `GET /health` 三个字段分工：`models` 是可用的 `model_id`，`plugins` 是谁提供的，
  `loaded` 是已经真正加载进内存的实例（第一次推理之后才出现）。

清单里即使写了 `backend` 也不再生效：服务端打印一行废弃提示后按 `local` 处理，
客户端完全忽略该字段 —— 一台机器跑不跑某个模型，由那台机器装没装依赖决定。


## 错误码

| 码 | 含义 |
|---|---|
| 401 | token 缺失或错误 |
| 404 | `model_id` 未在模型表中 |
| 413/422 | 图片过大、base64 非法、解不出图片、任务不支持（`matting` / `refine` / `ocr` 等模型专属任务不受清单 `tasks` 限制）、缺少 SAM 提示 |
| 501 | 后端不可用：需要权重但没有实例、缺依赖（官方 SAM/SAM2/SAM3、onnxruntime、WeVisOne 等）或模型工厂拒绝创建 |
| 500 | 推理内部异常（detail 已截断到 300 字符） |

## 客户端接入（agent / 脚本）

界面上是「添加服务器 → 刷新」，等价动作：

```
remote.server_add name=实验室4090 url=http://192.168.137.1:8931
remote.refresh
remote.models role=text
remote.server_list
remote.server_remove server_id=lab
```

- 地址必须带 `http(s)://`，重复地址/重名会被拒绝；
- `remote.models` 列出 `remote:...` 形式的 id 与菜单标签，`role` / `task` 可过滤；
- 令牌只从环境变量读，改完环境变量要重启客户端进程；
- 这 5 条动作由核心注册（`core/service/remote_server_service.py`，动作库归属「核心 → 平台能力」），
  与标注插件是否启用无关；服务器状态和模型缓存也都在核心（`core/backend/remote_servers.py`）。

## 已知边界

- 单进程、每模型一把锁串行推理；没有请求队列、批处理、多卡调度；
- 不做用户体系（只有单个共享 token）；
- 不自动下载权重；
- `wevision` 后端在未安装依赖时明确返回 501，不会静默降级。
