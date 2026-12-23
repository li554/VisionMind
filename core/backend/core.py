# SPDX-License-Identifier: MIT
import numpy as np
import os
import cv2
import gc
import torch
import sys
import threading
from typing import List, Dict, Any, Optional
import time
from .path_resolver import get_path, get_dir, get_url, get_all_download_urls, get_weights_dir
from .utils import merge_multi_contours

from .models import ModelInterface, coerce_model_outputs
from .models.registry import canonical_role, get_registry
from core.common.task_registry import canonical_task_id
from .model_instances import (
    instance_store,
    resolve_type_for_category,
    roles_of,
    type_entry,
)
from .model_runtime import runtime as model_runtime
from .inference_backends import ensure_builtin_backends, inference_backends
from .remote_model import RemoteModel, RemoteModelClient, RemoteModelError
from .remote_servers import parse_remote_id, remote_servers


def _to_numpy(value):
    """把结果字段统一成 numpy（兼容 torch tensor / 列表 / None）。"""
    if value is None:
        return None
    if hasattr(value, "detach"):
        return value.detach().cpu().numpy()
    return np.asarray(value)


def _registered_role_ids() -> List[str]:
    """已注册的模型角色 id（内置四类 + 插件注册的新角色）。"""
    try:
        from core import model_api
        return [spec.id for spec in model_api.list_roles()]
    except Exception:  # noqa: BLE001
        return ["interactive", "example", "refine", "plain"]

# Global instances for lazy loading
_interactive_predictor = None
_example_predictor = None
_models = {}  # Store all loaded models here: {model_type: model_object}


class ModelFactory:
    """模型工厂：注册表里的"类型" + 用户添加的"实例"共同决定可创建对象。"""
    # 最近一次添加实例失败的原因。上层（add_custom_model / 启动恢复）
    # 用它把"未知类型"翻译成可操作提示，而不是只回一句"未知的模型类别"。
    last_custom_error: Optional[str] = None

    # 最近一次 create() 失败的原因（未知类型 / 缺权重 / 缺依赖包 / 下载失败）。
    # get_model() 会把它写进 segmentor.last_error，界面据此弹「缺依赖 + 安装命令」。
    last_error: str = ""

    # 键用任务注册表的规范 id（det/seg）：旧长名由 get_training_models 归一。
    TRAINING_MODELS = {
        "det": [
            "yolo11n.pt", "yolo11s.pt", "yolo11m.pt", "yolo11l.pt", "yolo11x.pt",
            "yolov8n.pt", "yolov8s.pt", "yolov8m.pt", "yolov8l.pt", "yolov8x.pt",
            "yolo26n.pt", "yolo26s.pt"
        ],
        "seg": [
            "yolo11n-seg.pt", "yolo11s-seg.pt", "yolo11m-seg.pt", "yolo11l-seg.pt", "yolo11x-seg.pt",
            "yolov8n-seg.pt", "yolov8s-seg.pt", "yolov8m-seg.pt", "yolov8l-seg.pt", "yolov8x-seg.pt",
            "yolo26n-seg.pt", "yolo26s-seg.pt"
        ],
        "obb": [
            "yolo11n-obb.pt", "yolo11s-obb.pt", "yolo11m-obb.pt", "yolo11l-obb.pt", "yolo11x-obb.pt",
            "yolov8n-obb.pt", "yolov8s-obb.pt", "yolov8m-obb.pt", "yolov8l-obb.pt", "yolov8x-obb.pt",
            "yolo26n-obb.pt", "yolo26s-obb.pt"
        ]
    }

    @classmethod
    def _models_for_role(cls, role_id: str, task_type: Optional[str] = None) -> List[str]:
        """某角色下的可用型号：有内置权重的类型 + 用户添加的实例。

        实例的 tasks 非空时覆盖类型声明；过滤按任务进行（task_type=None 不过滤）。
        """
        role_id = canonical_role(role_id)
        ids: List[str] = []
        for mt, info in get_registry().items():
            if role_id not in roles_of(info):
                continue
            if info.get("require_weights") and not cls._has_builtin_weights(info):
                continue  # 需要用户外接权重，只能通过实例出现；自带权重的类型照常可用
            if task_type and not cls._task_matches(info.get("tasks") or [], task_type):
                continue
            ids.append(mt)
        for rec in instance_store.by_role(role_id):
            if type_entry(rec.get("type", "")) is None:
                continue  # 类型对应的插件未启用
            if task_type and not cls._task_matches(instance_store.tasks_for(rec["name"]), task_type):
                continue
            ids.append(rec["name"])
        return ids

    @staticmethod
    def _task_matches(tasks: List[str], task_type: str) -> bool:
        if not tasks:
            return True  # 未声明任务 = 全部任务可用
        # 两侧都归一：声明端可能写旧长名，调用方也可能从旧 settings 拿到长名。
        wanted = canonical_task_id(task_type)
        return bool(wanted) and wanted in {canonical_task_id(t) for t in tasks}

    @classmethod
    def _categories_for_role(cls, role_id: str) -> List[str]:
        cats = {info.get("category") for mt, info in get_registry().items()
                if role_id in roles_of(info) and info.get("category")}
        for rec in instance_store.by_role(role_id):
            type_info = type_entry(rec.get("type", ""))
            if type_info and type_info.get("category"):
                cats.add(type_info["category"])
        return sorted(c for c in cats if c)

    @classmethod
    def get_interactive_models(cls, task_type: Optional[str] = None) -> List[str]:
        """获取所有可用的交互式模型名称列表（含实例）"""
        return cls._models_for_role("interactive", task_type)

    @classmethod
    def get_auto_models(cls, task_type: Optional[str] = None) -> List[str]:
        """获取所有可用的自动标注模型名称列表（含实例）"""
        return cls._models_for_role("example", task_type)

    @classmethod
    def get_interactive_categories(cls) -> List[str]:
        """获取交互式模型可用类别"""
        return cls._categories_for_role("interactive")

    @classmethod
    def get_auto_categories(cls) -> List[str]:
        """获取自动标注模型可用类别"""
        return cls._categories_for_role("example")

    @classmethod
    def get_refine_models(cls, task_type: Optional[str] = None) -> List[str]:
        """获取所有可用的细化模型名称列表（含实例）"""
        return cls._models_for_role("refine", task_type)

    @classmethod
    def get_refine_categories(cls) -> List[str]:
        """获取细化模型可用类别"""
        return cls._categories_for_role("refine")

    @classmethod
    def get_plain_models(cls, task_type: Optional[str] = None) -> List[str]:
        """获取所有可用的普通模型名称列表（含实例）"""
        return cls._models_for_role("plain", task_type)

    @classmethod
    def get_plain_categories(cls) -> List[str]:
        """获取普通模型可用类别（含 requireWeights 类型与实例）"""
        return cls._categories_for_role("plain")

    @classmethod
    def get_models_by_role(cls, role_id: str, task_type: Optional[str] = None) -> List[str]:
        """任意角色（含插件注册的新角色）下的可用型号。"""
        return cls._models_for_role(role_id, task_type)

    @classmethod
    def available_categories(cls, role_id: Optional[str] = None) -> Dict[str, List[str]]:
        """按角色返回可用类别（角色来自内置 + 插件注册，类别来自类型与实例）。

        role_id 给定则只返回该角色；否则返回所有已注册角色。兼容旧调用：
        额外带一个 "auto" 键（与 "example" 等价）。
        """
        role_ids = [role_id] if role_id else list(_registered_role_ids())
        out = {rid: cls._categories_for_role(rid) for rid in role_ids}
        if "example" in out:
            out.setdefault("auto", out["example"])
        return out

    @classmethod
    def _unknown_category_message(cls, category: str) -> str:
        cats = cls.available_categories()
        parts = "；".join(f"{role}={cats[role] or '无'}" for role in cats)
        return (f"[ModelFactory] 未知模型类别: {category}；可用类别: {parts}。"
                f"类别来自模型插件与已添加的模型实例；"
                f"请确认对应的 models_* 插件已启用。")

    @classmethod
    def is_plain_model(cls, model_type: str) -> bool:
        """判断模型名称是否为普通模型（类型或实例的 roles 含 plain）"""
        rec = instance_store.get(model_type)
        if rec:
            return "plain" in instance_store.roles_for(model_type)
        info = get_registry().get(model_type)
        return bool(info and "plain" in roles_of(info))

    # 模型家族 → 注册类别。用于把"名字长得像 SAM"的权重归回它真正的家族：
        # sam3 系列的微调权重（sam3_ftt.pt / sam3_finetune.pth）常被当成交互式
        # 点选模型，实际 SAM3 是文本/示例提示推理模型（注册表里 role=example）。
        # 顺序即优先级，"sam3" 必须排在 "sam2"/"sam" 之前。
        # 自训练 YOLO 的旧 .pt 加载器已因 Ultralytics AGPL 依赖移除。

    FAMILY_HINTS = (
        ("sam3", "sam3"),
        ("sam2_onnx", "sam2_onnx"),
        ("sam2", "sam2"),
        ("mobilesam", "sam_onnx"),
        ("sam_onnx", "sam_onnx"),
        ("vitmatte", "refine"),
        ("cascadepsp", "refine"),
        ("hybrid", "refine"),
        ("sam", "sam"),
    )

    @classmethod
    def role_for_category(cls, category: str) -> Optional[str]:
        """由类别反查它在注册表里的角色（interactive/example/plain/refine）。

        注册表是唯一事实源；同一类别的所有模型类型角色相同。未知类别返回 None。
        """
        if not category:
            return None
        # 角色 id 统一由 canonical_role 归一（auto/example 是同一个角色）。
        roles = {canonical_role(info["role"])
                 for info in get_registry().values()
                 if info["category"] == category}
        if not roles:
            for rec in instance_store.list():
                info = type_entry(rec.get("type", ""))
                if info and info.get("category") == category:
                    roles.update(roles_of(info))
        roles.discard(None)
        return roles.pop() if len(roles) == 1 else None

    @classmethod
    def category_for_model_name(cls, model_type: str) -> Optional[str]:
        """按模型名推测它属于哪个注册类别（家族归属），无法判断时返回 None。"""
        if not model_type:
            return None
        name = str(model_type).lower()
        # 注册表声明优先：模型（内置/插件）可登记自己的家族 token，长 token 优先
        # 匹配（"sam3" 要先于 "sam" 命中），不再依赖下面的内置家族表。
        declared = []
        for info in get_registry().values():
            category = info.get("category") or ""
            for token in (info.get("family_tokens") or []):
                if token and category:
                    declared.append((str(token).lower(), category))
        declared.sort(key=lambda item: len(item[0]), reverse=True)
        for token, category in declared:
            if token in name:
                return category
        # 兜底：未声明 familyTokens 的旧插件/内置类型仍按内置家族表归属
        for token, category in cls.FAMILY_HINTS:
            if token in name:
                return category
        return None

    @classmethod
    def register_custom_model(cls, model_type: str, category: str, weight_path: str,
                              role: str = "example", task_type: Optional[str] = None):
        """旧接口：按类别为某个类型添加一个模型实例（内部转 instance_store.add）。

        成功返回 True；失败原因写入 last_custom_error 并打印。
        """
        type_id = resolve_type_for_category(category)
        if not type_id:
            cls.last_custom_error = cls._unknown_category_message(category)
            print(cls.last_custom_error)
            return False
        roles = [canonical_role(role)] if role else None
        ok, msg = instance_store.add(
            model_type, type_id, weight_path,
            roles=roles,
            tasks=[task_type] if task_type else None,
        )
        if not ok:
            cls.last_custom_error = msg
            print(f"[ModelFactory] 添加模型实例失败: {msg}")
            return False
        cls.last_custom_error = None
        print(f"[ModelFactory] 已注册自定义模型: {model_type} (类型={type_id}, 角色={roles[0] if roles else '继承'})")
        return True

    @classmethod
    def unregister_custom_model(cls, model_type: str, role: str = "example"):
        """旧接口：删除模型实例。"""
        ok, msg = instance_store.remove(model_type)
        if ok:
            print(f"[ModelFactory] 已注销自定义模型: {model_type}")
        else:
            print(f"[ModelFactory] {msg}")

    @classmethod
    def get_custom_model_info(cls, model_type: str) -> Optional[Dict]:
        """获取模型实例信息"""
        rec = instance_store.get(model_type)
        if not rec:
            return None
        return {
            "name": rec["name"],
            "weight_path": rec.get("weight_path", ""),
            "type": rec.get("type", ""),
            "roles": instance_store.roles_for(rec["name"]),
            "tasks": instance_store.tasks_for(rec["name"]),
        }

    @classmethod
    def get_training_models(cls, task_type: str = "det") -> List[str]:
        """获取指定任务类型的可训练模型列表（兼容 detection/segmentation 旧名）。"""
        return cls.TRAINING_MODELS.get(canonical_task_id(task_type), [])

    @classmethod
    def get_default_img_size(cls, model_type: str) -> int:
        """获取模型默认图像大小"""
        info = get_registry().get(model_type)
        return info["img_size"] if info else 1024

    @staticmethod
    def _builtin_weight_path(info: dict) -> str:
        """插件清单里 weights 声明的内置权重（相对仓库根）。

        返回实际存在的绝对路径；未声明或路径不存在时返回空串。
        目录（HuggingFace 权重目录）与单文件都算存在。
        """
        raw = str((info or {}).get("weights") or "").strip()
        if not raw:
            return ""
        if not os.path.isabs(raw):
            try:
                from core.common.app_paths import resource_root
                raw = os.path.join(resource_root(), raw)
            except Exception:  # noqa: BLE001
                raw = os.path.abspath(raw)
        return raw if os.path.exists(raw) else ""

    @classmethod
    def _has_builtin_weights(cls, info: dict) -> bool:
        """类型是否自带权重（清单 weights 指向的路径存在）。"""
        return bool(cls._builtin_weight_path(info))

    @classmethod
    def _get_weight_path(cls, model_type: str) -> str:
        """获取模型权重路径（从注册表 weight_path_key 或清单 weights 解析）"""
        info = get_registry().get(model_type)
        if not info:
            return ""
        key = info.get("weight_path_key")
        if key:
            if "," in key:
                keys = [k.strip() for k in key.split(",")]
                paths = [get_path(k) for k in keys]
                resolved = ",".join(p for p in paths if p)
            else:
                resolved = get_path(key)
            if resolved:
                return resolved
        # 未配置路径键时回落清单声明的内置权重（插件自带权重的类型）
        return cls._builtin_weight_path(info)

    @staticmethod
    def _instantiate(info: dict, model_type: str) -> ModelInterface:
        """按注册表条目实例化 wrapper 并写入元信息。"""
        wrapper_cls = info["wrapper_class"]
        wrapper = wrapper_cls(model_type) if info.get("needs_model_type") else wrapper_cls()
        wrapper.model_type = model_type
        wrapper.type = info.get("role", "plain")
        wrapper.img_size = info.get("img_size", 1024)
        return wrapper

    @classmethod
    def _create_remote(cls, model_type: str) -> Optional[ModelInterface]:
        """remote:<server_id>:<model_id> -> RemoteModel；不是远端 id 返回 None。"""
        parsed = parse_remote_id(model_type)
        if not parsed:
            return None
        server_id, real_id = parsed
        server = remote_servers.get(server_id)
        if not server:
            print(f"[ModelFactory] 远端模型 {model_type} 所属服务器 {server_id!r} 未登记："
                  f"请先在设置里添加服务器并刷新")
            return None
        detail = remote_servers.detail(model_type) or {}
        try:
            client = RemoteModelClient(
                server["base_url"],
                token=remote_servers.token_for(server) or None,
                allow_insecure=bool(server.get("allow_insecure", False)))
            model = RemoteModel(client, real_id,
                                img_size=int(detail.get("img_size") or 640), task="")
            model.model_type = model_type
            roles = detail.get("roles") or ["plain"]
            model.type = roles[0]
            model.img_size = int(detail.get("img_size") or 640)
            if not model.load(""):
                return None
        except RemoteModelError as exc:
            cls.last_error = str(exc)
            print(f"[ModelFactory] {cls.last_error}")
            return None
        return model

    @classmethod
    def create(cls, model_type: str, weight_path: str = None) -> Optional[ModelInterface]:
        """创建并加载模型：模型实例优先（用户指定权重），其次是类型自带权重。"""
        from .utils import download_file

        cls.last_error = ""

        # 0. 远端模型：客户端只登记服务器，不安装对方的插件；id 形如 remote:<server>:<model>
        remote = cls._create_remote(model_type)
        if remote is not None:
            return remote

        inst = instance_store.get(model_type)
        if inst is not None:
            # 1. 用户实例：类型决定 wrapper，实例决定权重
            info = type_entry(inst.get("type", ""))
            if not info:
                cls.last_error = (f"模型实例 {model_type} 的类型 "
                                  f"{inst.get('type')!r} 未注册：请启用对应的 models_* 插件")
                print(f"[ModelFactory] {cls.last_error}")
                return None
            if weight_path is None:
                weight_path = inst.get("weight_path", "")
        else:
            # 2. 类型本身（必须有内置权重）
            info = get_registry().get(model_type)
            if not info:
                cls.last_error = f"未知模型类型: {model_type}（请启用对应的 models_* 插件）"
                print(f"[ModelFactory] {cls.last_error}")
                return None
            if info.get("require_weights"):
                builtin = cls._builtin_weight_path(info)
                if not builtin:
                    cls.last_error = (f"模型类型 {model_type} 需要指定权重文件："
                                      f"请先在「添加自定义模型」里为它添加一个实例")
                    print(f"[ModelFactory] {cls.last_error}")
                    return None
                if weight_path is None:
                    weight_path = builtin
            elif weight_path is None:
                weight_path = cls._get_weight_path(model_type)

        # 3. 推理后端：插件注册的自定义后端可接管本地权重加载（清单里的 backend 已废弃）。
        #    内置 local 后端只是"不接管"，让流程继续走下面的 wrapper 构造。
        ensure_builtin_backends()
        backend = (info.get("backend") or "local").strip().lower()
        if backend == "remote":
            # 旧契约：清单里声明 backend=remote 让客户端转发。现在改为「客户端维护服务器列表 +
            # remote:<server_id>:<model_id>」，清单不再需要任何 backend 声明。
            print("[ModelFactory] 清单里的 backend=remote 已废弃：请在设置里登记服务器，"
                  "模型列表会实时从服务器拉取")
            backend = "local"
        if backend != "local":
            backend_model = inference_backends.build(backend, info, model_type, weight_path)
            if backend_model is not None:
                return backend_model
            if inference_backends.get(backend) is None:
                print(f"[ModelFactory] 未知推理后端 {backend!r}"
                      f"（可用: {inference_backends.ids()}），回落本地权重")

        try:
            wrapper = cls._instantiate(info, model_type)
            if wrapper.load(weight_path):
                cls.last_error = ""
                return wrapper
        except Exception as exc:  # noqa: BLE001
            # 缺运行时依赖（torch / onnxruntime 等）时构造就会抛 ImportError；
            # 记下来交给界面提示，不再让异常堆栈直接冒到工作线程回调里。
            cls.last_error = str(exc)
            return None
        cls.last_error = getattr(wrapper, "last_error", "") or f"模型 {model_type} 加载失败"

        # 4. Auto-download（按文件名查 core.json -> download_urls）
        print(f"[ModelFactory] 模型加载失败，尝试自动下载: {model_type}")

        def _maybe_download(path: str) -> bool:
            """下载单个缺失的权重文件；返回 True 表示文件已就绪。"""
            filename = os.path.basename(path)
            if os.path.exists(path):
                return True
            url = get_all_download_urls().get(filename)
            if not url:
                print(f"[ModelFactory] 未找到 {filename} 的下载地址，请手动下载（见 weights/README.md）")
                return False
            os.makedirs(os.path.dirname(path), exist_ok=True)
            if not download_file(url, path):
                print(f"[ModelFactory] 模型下载失败: {filename}")
                return False
            return True

        if weight_path and "," in weight_path:
            parts = [p.strip() for p in weight_path.split(",") if p.strip()]
            if not all(_maybe_download(p) for p in parts):
                cls.last_error = f"模型权重文件缺失且无法自动下载：{weight_path}"
                return None
        elif weight_path:
            if not _maybe_download(weight_path):
                cls.last_error = f"模型权重文件缺失且无法自动下载：{weight_path}"
                return None

        if wrapper.load(weight_path):
            cls.last_error = ""
            return wrapper

        cls.last_error = getattr(wrapper, "last_error", "") or (
            f"模型加载失败: {model_type} -> {weight_path}")
        print(f"[ModelFactory] 模型加载失败: {model_type} -> {weight_path}")
        return None


_REFINER_CACHE_ENV = "VISIONMIND_REFINER_CACHE_LIMIT"


def _resolve_refiner_cache_limit(explicit: Optional[int] = None) -> int:
    """解析精修模型常驻上限：显式参数 > 环境变量 > 默认 1。

    0 表示不常驻（每次用完立即释放），仅在频繁精修大模型时才需要调大。
    """
    if explicit is not None:
        try:
            return max(0, int(explicit))
        except (TypeError, ValueError):
            pass
    raw = (os.environ.get(_REFINER_CACHE_ENV) or "").strip()
    if raw:
        try:
            return max(0, int(raw))
        except ValueError:
            print(f"[core] 环境变量 {_REFINER_CACHE_ENV}={raw!r} 无效，使用默认值 1")
    return 1


_MODEL_CACHE_ENV = "VISIONMIND_MODEL_CACHE_LIMIT"


def _resolve_model_cache_limit(explicit: Optional[int] = None) -> int:
    """解析普通模型常驻上限：显式参数 > 环境变量 > 默认 2。

    交互式分割器切换模型时会整组释放（见 get_model 第 3 步），这个上限主要
    给 ExamplePredictor 之类的多模型容器兜底：否则模型越换越多，显存只涨不降。
    0 表示不限制（改造前的旧行为）。
    """
    if explicit is not None:
        try:
            return max(0, int(explicit))
        except (TypeError, ValueError):
            pass
    raw = (os.environ.get(_MODEL_CACHE_ENV) or "").strip()
    if raw:
        try:
            return max(0, int(raw))
        except ValueError:
            print(f"[core] 环境变量 {_MODEL_CACHE_ENV}={raw!r} 无效，使用默认值 2")
    return 2


class BaseSegmentor:
    """通用分割容器基类"""

    def __init__(self, category: str, max_cached_refiners: Optional[int] = None,
                 max_cached_models: Optional[int] = None):
        self.category = category
        # 最近一次 get_model 失败的原因；ModelManager 读取后拼进界面提示。
        self.last_error: str = ""
        self.models: Dict[str, ModelInterface] = {}
        self._external_models: Dict[str, ModelInterface] = {}
        # 普通模型缓存：LRU 顺序，末尾为最近使用
        self._model_order: List[str] = []
        self._max_cached_models = _resolve_model_cache_limit(max_cached_models)
        # 精修模型缓存：按 refine_method 复用，避免每次预测都重新加载权重
        self._refiner_lock = threading.Lock()
        self._refiner_order: List[str] = []  # LRU 顺序，末尾为最近使用
        self._max_cached_refiners = _resolve_refiner_cache_limit(max_cached_refiners)

    def register_model(self, model_type: str, wrapper: ModelInterface):
        """支持外部手动注册模型实例"""
        self._external_models[model_type] = wrapper
        print(f"[{self.category}] 成功注册外部模型: {model_type}")

    def _store_model(self, model_type: str, wrapper: ModelInterface):
        """写入普通模型缓存，并按上限淘汰最久未用的条目。

        精修模型（"_refiner_" 前缀）走 _refiner_order 自己的 LRU，不参与这里。
        """
        self.models[model_type] = wrapper
        if model_type in self._model_order:
            self._model_order.remove(model_type)
        self._model_order.append(model_type)
        limit = self._max_cached_models
        if limit <= 0:
            return
        while len(self._model_order) > limit:
            oldest = self._model_order.pop(0)
            victim = self.models.pop(oldest, None)
            if victim is None:
                continue
            print(f"[{self.category}] 模型缓存超过上限 {limit}，释放最久未用: {oldest}")
            self._release_wrapper(oldest, victim)

    def _release_wrapper(self, model_type: str, wrapper: ModelInterface) -> None:
        """按共享表账本释放一个模型：没人再持有同一对象时才真释放显存。

        model_runtime 里同一 model_id 可能被别的 purpose（标注适配器、Agent
        action）持有；此时直接 model.release() 会让对方拿到已释放的实例。
        """
        others = []
        try:
            model_runtime.release(model_type, "segmentor")
            snap = model_runtime.snapshot().get(model_type) or {}
            others = [p for p in (snap.get("refs") or {}) if p != "segmentor"]
        except Exception as e:  # noqa: BLE001
            print(f"[{self.category}] 核对模型账本失败 {model_type}: {e}")
        if others:
            print(f"[{self.category}] {model_type} 仍被 {others} 持有，只退引用不释放")
            try:
                model_runtime.trim()
            except Exception:  # noqa: BLE001
                pass
            return
        try:
            wrapper.release()
        except Exception as e:  # noqa: BLE001
            print(f"[{self.category}] 释放模型 {model_type} 失败: {e}")
        try:
            model_runtime.trim()
        except Exception:  # noqa: BLE001
            pass

    def release_model(self, model_type: str) -> bool:
        """释放单个普通模型（切换模型时精准回收，不用整组清空）。"""
        wrapper = self.models.pop(model_type, None)
        if model_type in self._model_order:
            self._model_order.remove(model_type)
        if wrapper is None:
            return False
        self._release_wrapper(model_type, wrapper)
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
        return True

    def get_model(self, model_type: str, weight_path: str = None) -> Optional[ModelInterface]:
        """
        获取模型实例

        Args:
            model_type: 模型类型名称
            weight_path: 可选的权重路径，用于加载用户训练的模型

        Returns:
            ModelInterface 实例或 None
        """
        print(f"[{self.category}] get_model 被调用: model_type={model_type}, weight_path={weight_path}")
        # 失败原因供界面提示使用；每次进入先清空，避免上一次的残留误导。
        self.last_error = ""
        # 1. 优先从外部注册的模型中获取
        if model_type in self._external_models:
            print(f"[{self.category}] 从外部注册模型中获取: {model_type}")
            return self._external_models[model_type]

        # 2. 如果请求的模型已经在缓存中，直接返回
        if model_type in self.models:
            print(f"[{self.category}] 从缓存中获取模型: {model_type}")
            # 命中即刷新 LRU 位置
            if model_type in self._model_order:
                self._model_order.remove(model_type)
                self._model_order.append(model_type)
            return self.models[model_type]

        # 3. 如果是交互式分割器，切换模型时释放之前的模型以节省显存
        if self.category == "InteractivePredictor":
            print(f"[{self.category}] 切换模型到 {model_type}，正在释放旧模型...")
            self.release_models()

        # Double check cache after release (should be empty, but just in case logic changes)
        if model_type in self.models:
            return self.models[model_type]

        # 4. 提供了 weight_path：按名称家族找到对应类型，用它的 wrapper 直接加载
        if weight_path and os.path.exists(weight_path):
            category = ModelFactory.category_for_model_name(model_type)
            type_id = resolve_type_for_category(category) if category else None
            info = type_entry(type_id) if type_id else None
            if info is not None:
                loader_cls = info["wrapper_class"]
                print(f"[{self.category}] 通过 {loader_cls.__name__} 加载权重, weight_path={weight_path}")
                try:
                    wrapper = (loader_cls(model_type) if info.get("needs_model_type")
                               else loader_cls())
                    wrapper.model_type = model_type
                    wrapper.type = info.get("role", "plain")
                    wrapper.img_size = info.get("img_size", 1024)
                    if wrapper.load(weight_path):
                        self._store_model(model_type, wrapper)
                        self.last_error = ""
                        print(f"[{self.category}] {loader_cls.__name__} 加载成功")
                        return wrapper
                    self.last_error = (getattr(wrapper, "last_error", "")
                                       or f"无法加载模型权重: {weight_path}")
                except Exception as exc:  # noqa: BLE001
                    self.last_error = str(exc)
                print(f"[{self.category}] 无法加载模型权重: {weight_path}")

        # 5. 尝试通过工厂动态创建（走共享表：同一 model_id 进程内只加载一份）
        print(f"[{self.category}] 尝试通过工厂创建模型: {model_type}")
        wrapper = model_runtime.acquire(
            model_type, "segmentor", factory=lambda: ModelFactory.create(model_type))
        if wrapper:
            self._store_model(model_type, wrapper)
            print(f"[{self.category}] 工厂创建模型成功: {model_type}")
            return wrapper

        self.last_error = getattr(ModelFactory, "last_error", "") or f"无法获取模型: {model_type}"
        print(f"[{self.category}] 无法获取模型: {model_type}（{self.last_error}）")
        return None

    def _acquire_refiner(self, refine_method: str):
        """获取精修模型实例（按 refine_method 缓存复用）。

        返回值 (refiner, ephemeral)：
            refiner 为模型实例或 None；ephemeral=True 表示未进入缓存
            （常驻上限为 0），调用方用完必须调用 _release_refiner 释放。
        """
        key = f"_refiner_{refine_method}"
        with self._refiner_lock:
            cached = self.models.get(key)
            if cached is not None:
                # 命中缓存：刷新 LRU 位置
                if key in self._refiner_order:
                    self._refiner_order.remove(key)
                self._refiner_order.append(key)
                return cached, False

            refine_model_type = "vitmatte" if refine_method == "vitmatte" else "cascadepsp"
            refiner = ModelFactory.create(refine_model_type)
            if not refiner:
                return None, False

            if self._max_cached_refiners <= 0:
                # 不常驻：交给调用方用完即释放
                return refiner, True

            self.models[key] = refiner
            self._refiner_order.append(key)
            self._evict_refiners_locked()
            return refiner, False

    def _evict_refiners_locked(self):
        """按 LRU 淘汰超出常驻上限的精修模型（调用方需持有 _refiner_lock）。"""
        while len(self._refiner_order) > self._max_cached_refiners:
            key = self._refiner_order.pop(0)
            model = self.models.pop(key, None)
            if model is None:
                continue
            try:
                model.release()
                print(f"[{self.category}] 精修模型超出常驻上限，已释放: {key}")
            except Exception as e:
                print(f"[{self.category}] 释放精修模型 {key} 失败: {e}")

    def _release_refiner(self, refine_method: str, refiner: ModelInterface):
        """释放未进入缓存的临时精修模型。"""
        key = f"_refiner_{refine_method}"
        with self._refiner_lock:
            if self.models.get(key) is refiner:
                self.models.pop(key, None)
                if key in self._refiner_order:
                    self._refiner_order.remove(key)
        try:
            refiner.release()
        except Exception as e:
            print(f"[{self.category}] 释放精修模型 {key} 失败: {e}")

    def _smooth_mask_contours(self, mask: np.ndarray, epsilon: float = 0.001) -> List[np.ndarray]:
        """
        使用道格拉斯 - 普克算法将掩码轮廓转换为多边形
        
        参数:
            mask: 二值掩码 (H, W), 值域 0-255
            epsilon: 轮廓简化系数 (0.0001-0.01), 越小保留细节越多，越大边缘越平滑
        
        返回:
            简化后的多边形列表，每个多边形形状为 (N, 2)
        """
        # 确保是 uint8 类型
        mask = mask.astype(np.uint8)

        # 提取轮廓
        contours, _ = cv2.findContours(
            mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE
        )

        # 使用道格拉斯 - 普克算法简化轮廓
        approx_contours = []
        for contour in contours:
            # epsilon = 系数 * 轮廓周长
            epsilon_len = epsilon * cv2.arcLength(contour, True)
            approx = cv2.approxPolyDP(contour, epsilon_len, True)
            approx_contours.append(approx)

        # 过滤异常大的轮廓 (>90% 图像面积)
        if len(approx_contours) > 1:
            image_size = mask.shape[0] * mask.shape[1]
            areas = [cv2.contourArea(contour) for contour in approx_contours]
            filtered = [
                contour for contour, area in zip(approx_contours, areas)
                if area < image_size * 0.9
            ]
            if filtered:
                approx_contours = filtered

        # 过滤异常小的轮廓 (< 平均面积的 20%)
        if len(approx_contours) > 1:
            areas = [cv2.contourArea(contour) for contour in approx_contours]
            avg_area = np.mean(areas)
            filtered = [
                contour for contour, area in zip(approx_contours, areas)
                if area > avg_area * 0.2
            ]
            if filtered:
                approx_contours = filtered

        # 使用 merge_multi_contours 合并多个轮廓为一个多边形
        merged_poly = merge_multi_contours(approx_contours)

        # 返回单个多边形数组
        return merged_poly

    def predict(self, image, model_type: str, refine: bool = True, smooth: bool = False, smooth_epsilon: float = 0.001,
                img_size: int = 640, **kwargs):
        """执行预测"""
        # 从 kwargs 中提取 weight_path，如果存在则传递给 get_model
        weight_path = kwargs.pop('weight_path', None)
        print(f"[{self.category}] predict 被调用: model_type={model_type}, weight_path={weight_path}, smooth={smooth}")
        wrapper = self.get_model(model_type, weight_path=weight_path)
        if not wrapper:
            print(f"[{self.category}] 无法加载模型: {model_type}")
            return []

        print(f"[{self.category}] 调用 wrapper.predict, 图像形状: {image.shape}")
        results = wrapper.predict(image, img_size=img_size, **kwargs)
        # 统一输出容器：兼容第三方结果（如 Ultralytics Results），核心下游只认 ModelOutput
        results = coerce_model_outputs(results, model_id=model_type, image=image)
        print(f"[{self.category}] wrapper.predict 返回 {len(results)} 个结果")

        if refine and results:
            refine_method = kwargs.get('refine_method', 'vitmatte')
            if refine_method != "hybrid":
                # 精修模型按 refine_method 缓存复用，避免每次预测重复加载权重
                refiner, ephemeral = self._acquire_refiner(refine_method)
                if refiner:
                    try:
                        for output in results:
                            masks = _to_numpy(output.payload.get("masks"))
                            if masks is None or len(masks) == 0:
                                continue
                            mask_list = [(masks[i] * 255).astype(np.uint8) for i in range(masks.shape[0])]
                            refined_results = refiner.predict(
                                image, masks=mask_list,
                                fast=kwargs.get('fast', False),
                                L=kwargs.get('L', 900 if refine_method == 'vitmatte' else 320),
                                use_roi=kwargs.get('use_roi', True),
                                margin=kwargs.get('margin', 0.15),
                                trimap_thickness=kwargs.get('trimap_thickness', 20),
                            )
                            if refined_results:
                                new_masks = _to_numpy(refined_results[0].payload.get("masks"))
                                if new_masks is not None:
                                    output.payload["masks"] = new_masks
                    finally:
                        # 常驻上限为 0 时，临时实例用完立即释放
                        if ephemeral:
                            self._release_refiner(refine_method, refiner)

        # 将掩码转换为多边形 (无论是否平滑都执行此操作)
        if results:
            for output in results:
                masks = _to_numpy(output.payload.get("masks"))
                if masks is None or len(masks) == 0:
                    continue

                img_region = kwargs.get('region', None)
                region_offset_x, region_offset_y = 0, 0
                if img_region is not None and len(img_region) > 0:
                    rx1, ry1, rw, rh = img_region
                    masks = masks[:, ry1:ry1+rh, rx1:rx1+rw]
                    region_offset_x, region_offset_y = rx1, ry1

                # 根据新的掩码更新 boxes，并过滤掉全零的 mask
                boxes_xyxy = _to_numpy(output.payload.get("boxes"))
                scores = _to_numpy(output.payload.get("scores"))
                classes = _to_numpy(output.payload.get("classes"))
                if boxes_xyxy is not None:
                    valid_indices = []
                    new_boxes = []
                    for i in range(masks.shape[0]):
                        mask = masks[i]
                        # 找到掩码的非零像素
                        y_indices, x_indices = np.where(mask > 0)
                        if len(y_indices) > 0 and len(x_indices) > 0:
                            mx1, my1 = x_indices.min(), y_indices.min()
                            mx2, my2 = x_indices.max(), y_indices.max()
                            # 加回 region 偏移，转换回原图坐标
                            mx1 += region_offset_x
                            my1 += region_offset_y
                            mx2 += region_offset_x
                            my2 += region_offset_y
                            new_boxes.append([mx1, my1, mx2, my2])
                            valid_indices.append(i)
                        # 如果掩码为空（全零），跳过，不保留

                    # 只保留有效的 mask 和 boxes
                    if valid_indices:
                        masks = masks[valid_indices]
                        output.payload["masks"] = masks
                        output.payload["boxes"] = np.asarray(new_boxes, dtype=np.float32).reshape(-1, 4)
                        if scores is not None and len(scores) == len(boxes_xyxy):
                            output.payload["scores"] = scores[valid_indices]
                        if classes is not None and len(classes) == len(boxes_xyxy):
                            output.payload["classes"] = classes[valid_indices]
                    else:
                        # 如果没有有效的 mask，清空 masks 和 boxes
                        output.payload["masks"] = None
                        output.payload["boxes"] = None

                all_polygons = []

                for i in range(masks.shape[0]):
                    # 转换为 0-255 uint8
                    mask = (masks[i] * 255).astype(np.uint8)
                    # 提取多边形
                    if smooth:
                        # 使用平滑处理
                        polygon = self._smooth_mask_contours(mask, epsilon=smooth_epsilon)
                    else:
                        # 不使用平滑，直接提取轮廓并合并
                        mask_uint8 = mask.astype(np.uint8)
                        contours, _ = cv2.findContours(mask_uint8, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

                        polygon = merge_multi_contours(contours)

                    all_polygons.append([polygon] if len(polygon) > 0 else [])

                # 将多边形数据附加到结果对象上
                output.payload["polygons"] = all_polygons

        return results

    def release_models(self):
        """释放所有加载的模型（含缓存的精修模型）"""
        with self._refiner_lock:
            # Store keys to avoid runtime error during iteration if dictionary changes
            model_types = list(self.models.keys())
            for model_type in model_types:
                wrapper = self.models.get(model_type)
                if wrapper is None:
                    continue
                if model_type.startswith("_refiner_"):
                    # 精修模型不经共享表，直接释放
                    try:
                        wrapper.release()
                    except Exception as e:  # noqa: BLE001
                        print(f"[{self.category}] Error releasing model {model_type}: {e}")
                    continue
                self._release_wrapper(model_type, wrapper)
            self.models.clear()
            self._model_order.clear()
            model_runtime.trim()
            # 清空精修模型 LRU 记录，避免下次复用到已释放的实例
            self._refiner_order.clear()

        # Don't release external models here as they might be managed elsewhere or needed later?
        # Actually, for InteractivePredictor, we want to clear everything to save VRAM.
        # But let's be careful with external references.
        # The user intent is usually to switch models within the same session.
        # If we registered it externally, we should probably keep it? 
        # But 'release_models' implies cleaning up resources.
        # Let's release external ones too, as they consume VRAM.
        ext_types = list(self._external_models.keys())
        for model_type in ext_types:
            try:
                self._external_models[model_type].release()
            except Exception as e:
                print(f"[{self.category}] Error releasing external model {model_type}: {e}")
        self._external_models.clear()

        # 强制回收并清理缓存
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()

        print(f"[{self.category}] 所有模型已释放。")


def default_model_for(role: str) -> str:
    """角色默认模型型号（设置 → 内置默认 → 空）；型号不写死在推理入口签名里。"""
    from core.backend.defaults import role_default_model
    return role_default_model(role)


class InteractivePredictor(BaseSegmentor):
    def __init__(self):
        super().__init__("InteractivePredictor")

    def predict(self, image, bboxes=None, points=None, labels=None, texts=None, conf=0.5, model_type=None,
                refine=True, smooth=False, smooth_epsilon=0.001, **kwargs):
        model_type = model_type or default_model_for("interactive")
        return super().predict(image, model_type, refine=refine, smooth=smooth, smooth_epsilon=smooth_epsilon,
                               bboxes=bboxes, points=points, labels=labels, texts=texts, conf=conf, **kwargs)


class ExamplePredictor(BaseSegmentor):
    def __init__(self):
        super().__init__("ExamplePredictor")

    def predict(self, image, bboxes=None, points=None, labels=None, texts=None, conf=0.5, model_type=None,
                geom_label=None, refine=True, smooth=False, smooth_epsilon=0.001, img_size=640, **kwargs):
        """执行预测"""
        model_type = model_type or default_model_for("example")
        return super().predict(image, model_type, refine=refine, smooth=smooth, smooth_epsilon=smooth_epsilon,
                               bboxes=bboxes, points=points, labels=labels, texts=texts, conf=conf,
                               geom_label=geom_label, img_size=img_size, **kwargs)


# Global Wrapper Functions
def get_interactive_predictor():
    global _interactive_predictor
    if _interactive_predictor is None:
        _interactive_predictor = InteractivePredictor()
    return _interactive_predictor


def get_example_predictor():
    global _example_predictor
    if _example_predictor is None:
        _example_predictor = ExamplePredictor()
    return _example_predictor


def load_models():
    """兼容性函数：按 core.json 的 preload_models 列表预加载模型，并加载自定义模型。

    注意：必须在 PluginManager.load_all() 之后调用——模型类别来自模型插件的
    贡献点，插件尚未加载时自定义模型会全部注册失败。
    """
    from core.common.settings import settings

    # 先加载自定义模型到工厂
    _load_custom_models_from_config()

    # 预加载列表由配置驱动（无默认内置预加载），逐项容错，单项失败不阻断启动
    preload_list = settings.get("preload_models", []) or []
    if not preload_list:
        return

    print(f"[core] 正在预加载配置模型: {preload_list}")
    from .models import get_registry
    registry = get_registry()
    for model_type in preload_list:
        try:
            # 交互式与示例分割器各自持有缓存，按角色决定归属（含用户实例）
            rec = instance_store.get(model_type)
            if rec is not None:
                roles = instance_store.roles_for(model_type)
                role = roles[0] if roles else "plain"
            else:
                role = registry.get(model_type, {}).get("role", "interactive")
            if role in ("example", "auto"):
                get_example_predictor().get_model(model_type)
            else:
                get_interactive_predictor().get_model(model_type)
            time.sleep(1.0)
        except Exception as e:
            print(f"[core] 预加载模型 {model_type} 失败: {e}")
    print("[core] 配置模型预加载完成。")


# 已经提示过的恢复失败项，避免启动时 annotation 插件与 main.py 各喊一遍。
_reported_custom_failures: set = set()


def report_custom_model_failures(failed) -> None:
    """打印尚未提示过的自定义模型恢复失败项（幂等，可多处调用）。"""
    fresh = [it for it in (failed or [])
             if (it.get("role"), it.get("name")) not in _reported_custom_failures]
    if not fresh:
        return
    for it in fresh:
        _reported_custom_failures.add((it.get("role"), it.get("name")))
    detail = "；".join(
        f"{it.get('role') or 'plain'}/{it.get('name')}"
        f"({it.get('type') or it.get('category') or '?'})" for it in fresh)
    print(f"[CustomModel] {len(fresh)} 个自定义模型恢复失败: {detail}；"
          f"请启用对应的 models_* 模型插件后重启")


# 已经提示过的孤儿实例（类型未注册），避免启动与插件卸载各喊一遍。
_reported_orphans: set = set()


def report_orphan_instances(owner=None, types=None) -> int:
    """打印类型未注册（对应模型插件未启用/已卸载）的实例，返回新提示条数。

    实例记录不会随插件卸载被删除（那是用户填的权重路径），但会从模型下拉里
    消失，用户容易以为数据丢了。这里显式说明"记录还在"以及怎么清理。
    幂等：同一条实例只喊一次。
    """
    orphans = instance_store.orphans()
    if owner is not None or types is not None:
        wanted = set(t for t in (types or []) if t)
        if not wanted:
            return 0
        orphans = [rec for rec in orphans if rec.get("type") in wanted]
    fresh = [rec for rec in orphans
             if (rec.get("type"), rec.get("name")) not in _reported_orphans]
    if not fresh:
        return 0
    for rec in fresh:
        _reported_orphans.add((rec.get("type"), rec.get("name")))
    detail = "、".join(f"{rec.get('name')}({rec.get('type')})" for rec in fresh)
    where = f"卸载 {owner} 后" if owner else ""
    print(f"[CustomModel] {where}{len(fresh)} 个模型实例的类型未启用: {detail}；"
          f"实例记录仍保留在 core.json，重装对应模型插件后自动恢复；"
          f"不再需要可用 resource.remove_custom_model 删除")
    return len(fresh)


def register_custom_models_from_config(roles=None):
    """把 core.json 中保存的模型实例载入 ModelFactory（幂等）。

    必须在插件加载完成（PluginManager.load_all）之后调用：类型来自模型插件的
    贡献点。首次调用会把旧的按角色分组格式迁移成实例格式并写回。
    返回失败项列表，每项为 {"role", "type", "name", "error"}。
    """
    failures = instance_store.load()
    return [
        {
            "role": "/".join(it.get("roles") or []) or "plain",
            "type": it.get("type", ""),
            "name": it.get("name", ""),
            "error": it.get("error", "加载失败"),
        }
        for it in failures
    ]


def _load_custom_models_from_config():
    """兼容旧名字：从 core.json 加载模型实例（幂等）。"""
    return register_custom_models_from_config()


def release_all_models():
    """释放所有全局模型实例及其资源"""
    print("[core] 正在彻底销毁所有模型资源...")
    if _interactive_predictor is not None:
        _interactive_predictor.release_models()
    if _example_predictor is not None:
        _example_predictor.release_models()

    # 强制进行垃圾回收
    gc.collect()

    if torch.cuda.is_available():
        torch.cuda.empty_cache()
    print("[core] 所有模型资源彻底销毁完成。")


def interactive_predict(image, bboxes=None, points=None, labels=None, texts=None, conf=0.5, model_type=None, refine=True,
            img_size=640, **kwargs):
    """使用 InteractivePredictor 进行预测"""
    model_type = model_type or default_model_for("interactive")
    return get_interactive_predictor().predict(image, bboxes, points, labels, texts, conf, model_type, refine=refine,
                                               img_size=img_size, **kwargs)


def example_predict(image, bboxes=None, points=None, labels=None, texts=None, conf=0.5, model_type=None,
                           geom_label=None, refine=True, img_size=640, **kwargs):
    """使用 ExamplePredictor 进行预测"""
    model_type = model_type or default_model_for("example")
    return get_example_predictor().predict(image, bboxes, points, labels, texts, conf, model_type, geom_label,
                                        refine=refine, img_size=img_size, **kwargs)
