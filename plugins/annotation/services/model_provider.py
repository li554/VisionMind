# SPDX-License-Identifier: MIT
"""标注插件侧的模型门面（依赖 "models" 能力契约，不直接依赖内核实现）。

为什么需要它
------------
标注插件曾经在 8 个文件里 `from core.backend.core import ModelFactory`，
于是"模型从哪来、有哪些型号"与内核实现被焊死在一起：插件既无法被替换，
也无法在模型侧插件化后自动获得新的模型族。

现在插件只认本门面的语义化方法：

    from .model_provider import models
    models.list_interactive()        # 交互式模型 id 列表
    models.categories("plain")       # 某类模型的可用类别
    models.builtin_of(ids)           # 从列表中筛掉用户自定义模型

门面内部按优先级解析：
1. 贡献点注册表里的 capability "models"（内置 `core.model_api.builtin_provider`，
   或插件用 `contributes.capabilities` 替换/新增的实现）；
2. 兜底直接使用内置 provider（注册表尚未就绪时，如单元测试裸导入）。

自定义模型的注册/注销仍委托内核 ModelFactory：这部分是"用户权重管理"，
不属于模型清单契约，插件只借用门面方法，不再直接 import 内核类。
"""
from typing import Any, Dict, List, Optional

def _capability_provider():
    """解析当前的 "models" 能力实现（失败则回落内置 provider）。"""
    try:
        from core.plugin_registry import contribution_registry
        provider = contribution_registry.capability("models")
        if provider is not None:
            return provider
    except Exception:  # noqa: BLE001 — 注册表未就绪（测试/早期导入）时静默回落
        pass
    from core.model_api import builtin_provider
    return builtin_provider


def _factory():
    """内核模型工厂（仅用于自定义权重管理与推理器构造）。"""
    from core.backend.core import ModelFactory
    return ModelFactory


class _ModelsFacade:
    """面向标注插件的模型门面。"""

    name = "models"

    # -- provider ----------------------------------------------------
    def provider(self):
        return _capability_provider()

    def revision(self) -> int:
        try:
            return int(self.provider().revision())
        except Exception:  # noqa: BLE001
            return 0

    def describe(self) -> Dict[str, Any]:
        try:
            return self.provider().describe()
        except Exception as exc:  # noqa: BLE001
            return {"provider": "unavailable", "error": str(exc)}

    # -- 列表 --------------------------------------------------------
    def list_ids(self, role: Optional[str] = None,
                 task_type: Optional[str] = None) -> List[str]:
        if role in (None, ""):
            local = list(self.provider().list_ids(task_type=task_type))
        else:
            local = list(self.provider().list_ids(role, task_type=task_type))
        return self._with_remote(local, role, task_type)

    @staticmethod
    def _with_remote(local: List[str], role: Optional[str],
                     task_type: Optional[str]) -> List[str]:
        """本地模型之后追加「客户端服务器列表」实时拉到的远端模型。"""
        try:
            from core.backend.remote_servers import remote_servers
            extra = remote_servers.models(role, task_type)
        except Exception as exc:  # noqa: BLE001
            print("[models] 读取远端模型失败: %s" % exc)
            return local
        out = list(local)
        for mid in extra:
            if mid not in out:
                out.append(mid)
        return out

    def remote_of(self, model_ids) -> List[str]:
        from core.backend.remote_servers import parse_remote_id
        return [m for m in model_ids if parse_remote_id(m)]

    def label_of(self, model_id: str) -> str:
        from core.backend.remote_servers import parse_remote_id, remote_servers
        if not parse_remote_id(model_id):
            return model_id
        try:
            return remote_servers.label(model_id)
        except Exception:  # noqa: BLE001
            return model_id

    def list_interactive(self, task_type: Optional[str] = None) -> List[str]:
        return self.list_ids("interactive", task_type)

    def list_auto(self, task_type: Optional[str] = None) -> List[str]:
        return self.list_ids("example", task_type)

    def list_plain(self, task_type: Optional[str] = None) -> List[str]:
        return self.list_ids("plain", task_type)

    def list_refine(self, task_type: Optional[str] = None) -> List[str]:
        return self.list_ids("refine", task_type)

    def all_ids(self) -> List[str]:
        # 角色列表来自注册表：插件新增角色（text/understand/vlm…）的型号
        # 也必须计入，否则"重名/可用模型"判断会漏掉它们。
        from core import model_api

        seen: List[str] = []
        for role in [s.id for s in model_api.list_roles()]:
            for mid in self.list_ids(role):
                if mid not in seen:
                    seen.append(mid)
        return seen

    def categories(self, role: str) -> List[str]:
        from core.backend.models.registry import canonical_role

        f = _factory()
        role = canonical_role(role or "")
        if role == "interactive":
            return list(f.get_interactive_categories())
        if role == "refine":
            return list(f.get_refine_categories())
        if role == "plain":
            return list(f.get_plain_categories())
        if role in ("example", "auto"):
            return list(f.get_auto_categories())
        # 插件注册的新角色：类别 = 该角色下所有型号的类别（去重保序）
        try:
            entries = f.get_registry()
            out: List[str] = []
            for info in entries.values():
                if canonical_role(info.get("role", "")) != role:
                    continue
                cat = (info.get("category") or "").strip()
                if cat and cat not in out:
                    out.append(cat)
            return out
        except Exception as exc:  # noqa: BLE001
            print("[models] 读取角色 %r 的类别失败: %s" % (role, exc))
            return []

    # -- 元信息 ------------------------------------------------------
    def role_of(self, model_id: str) -> Optional[str]:
        return self.provider().role_of(model_id)

    def role_for_category(self, category: str) -> Optional[str]:
        try:
            return _factory().role_for_category(category)
        except Exception:  # noqa: BLE001
            return None

    def category_for_model_name(self, name: str) -> Optional[str]:
        try:
            return _factory().category_for_model_name(name)
        except Exception:  # noqa: BLE001
            return None

    def descriptor(self, model_id: str) -> Optional[dict]:
        return self.provider().descriptor(model_id)

    def is_ready(self, model_id: str) -> bool:
        try:
            return bool(self.provider().is_ready(model_id))
        except Exception:  # noqa: BLE001
            return True

    # -- 自定义权重 --------------------------------------------------
    def custom_ids(self) -> List[str]:
        from core.backend.model_instances import instance_store
        return list(instance_store.names())

    def is_custom(self, model_id: str) -> bool:
        return model_id in self.custom_ids()

    def builtin_of(self, model_ids) -> List[str]:
        custom = set(self.custom_ids())
        return [m for m in model_ids if m not in custom]

    def custom_of(self, model_ids) -> List[str]:
        custom = set(self.custom_ids())
        return [m for m in model_ids if m in custom]

    def register_custom(self, name: str, category: str, weight_path: str, role: str = "example") -> bool:
        try:
            return bool(_factory().register_custom_model(name, category, weight_path, role=role))
        except Exception as exc:  # noqa: BLE001
            print("[models] 注册自定义模型失败 %s: %s" % (name, exc))
            return False

    def unregister_custom(self, name: str, role: str = "example") -> bool:
        try:
            return bool(_factory().unregister_custom_model(name, role=role))
        except Exception as exc:  # noqa: BLE001
            print("[models] 注销自定义模型失败 %s: %s" % (name, exc))
            return False

    def custom_info(self, name: str) -> Optional[dict]:
        try:
            return _factory().get_custom_model_info(name)
        except Exception:  # noqa: BLE001
            return None

    def register_model_type(self, name: str, category: str, weight_path: str, role: str) -> bool:
        """把自定义类别注册为可选 model_type（自定义模型导入用）。"""
        return self.register_custom(name, category, weight_path, role=role)

    # -- 推理器 ------------------------------------------------------
    def create(self, model_id: str):
        return _factory().create(model_id)


#: 插件内统一入口
models = _ModelsFacade()
