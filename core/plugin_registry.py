# SPDX-License-Identifier: MIT
"""贡献点注册表：把"插件声明的能力"翻译成各子系统里的登记项。

一个插件在 plugin.json 里写 `"contributes": {...}`，由本模块统一落库：

    pages      导航页面（可懒加载，可零页面）
    models     模型 wrapper / 下载条目
    taskTypes  任务类型（det/seg/obb 等）
    formats    标注格式处理器
    commands   独立可调用动作（无宿主实例，直接进 ActionRegistry）
    settings   配置卡片
    services   Service 实例（其 @action 进 ActionRegistry）

设计要点
--------
1. **纷纷落地，集中记账**：每个贡献点登记成功都会记一个 `ContributionHandle`，
   卸载插件时按 owner 逆序撤销，杜绝"页面/动作残留"。
2. **内置也是插件**：det/seg/obb 与 6 种格式由 `core/builtin_contributions.py`
   以 owner="core" 播种，走同一条注册路径，冲突时天然优先。
3. **失败只弃一条**：单个贡献点解析失败只记账并 warn，不影响同插件的其他贡献点，
   也不让整个插件加载失败。
"""
import inspect
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from core.plugin_api import (
    CONTRIBUTION_KINDS,
    BUILTIN_SENTINEL,
    TargetResolveError,
    resolve_target,
)


@dataclass
class ContributionHandle:
    """一条已生效的贡献点，可单独撤销。"""

    kind: str
    owner: str
    ident: str
    detail: str = ""
    _remove: Optional[Callable[[], Any]] = None
    _extra: List[Callable[[], Any]] = field(default_factory=list)

    def add_remover(self, fn: Callable[[], Any]):
        if callable(fn):
            self._extra.append(fn)

    def remove(self):
        for fn in list(self._extra):
            try:
                fn()
            except Exception as exc:  # noqa: BLE001
                print("[ContributionRegistry] 撤销 %s/%s 附加清理失败: %s" % (self.kind, self.ident, exc))
        self._extra.clear()
        if self._remove is not None:
            try:
                self._remove()
            except Exception as exc:  # noqa: BLE001
                print("[ContributionRegistry] 撤销 %s/%s 失败: %s" % (self.kind, self.ident, exc))
            self._remove = None


def _call_with_supported_kwargs(func, args, kwargs):
    """调用 func，只传它支持的额外关键字参数。

    `core/backend` 的登记函数签名由后端维护：旧版只接受基础参数，新版接受
    roles/tasks/require_weights/infer_tasks_from_weights/accepted_exts 等能力
    矩阵字段。这里探测一次签名，两种版本都能登记，不需要改后端。
    """
    extra = dict(kwargs)
    try:
        params = inspect.signature(func).parameters
    except (TypeError, ValueError):
        params = {}
    if not any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()):
        extra = {k: v for k, v in extra.items() if k in params}
    return func(*args, **extra)


class ContributionRegistry:
    """贡献点登记簿（全局单例，由 main.py 装配）。"""

    def __init__(self):
        self._handles: Dict[str, List[ContributionHandle]] = {}
        self._issues: List[str] = []

        #: 能力名 -> [(owner, provider 实例), ...]（后注册者在前，便于覆盖与恢复）
        self._capabilities: Dict[str, List[tuple]] = {}
        self._capability_revision = 0

        # 由 PluginContext / 各子系统注入的适配器
        self._page_registrar: Optional[Callable] = None
        self._lazy_registrar: Optional[Callable] = None
        self._page_remover: Optional[Callable] = None
        self._icon_resolver: Optional[Callable] = None
        self._card_registrar: Optional[Callable] = None
        self._card_remover: Optional[Callable] = None
        self._service_registrar: Optional[Callable] = None

    # ------------------------------------------------------------------
    # 装配
    # ------------------------------------------------------------------
    def bind(self, page_registrar=None, lazy_registrar=None, page_remover=None,
             icon_resolver=None, card_registrar=None, card_remover=None,
             service_registrar=None):
        """注入适配器（幂等，可只给部分）。"""
        self._page_registrar = page_registrar or self._page_registrar
        self._lazy_registrar = lazy_registrar or self._lazy_registrar
        self._page_remover = page_remover or self._page_remover
        self._icon_resolver = icon_resolver or self._icon_resolver
        self._card_registrar = card_registrar or self._card_registrar
        self._card_remover = card_remover or self._card_remover
        self._service_registrar = service_registrar or self._service_registrar

    def _icon(self, icon):
        if self._icon_resolver is None:
            return icon
        try:
            return self._icon_resolver(icon)
        except Exception:  # noqa: BLE001
            return icon

    def _issue(self, msg: str):
        self._issues.append(msg)
        print("[ContributionRegistry] %s" % msg)

    def _record(self, handle: ContributionHandle):
        self._handles.setdefault(handle.owner, []).append(handle)

    # ------------------------------------------------------------------
    # 应用单个贡献点
    # ------------------------------------------------------------------
    def apply(self, owner: str, kind: str, entry: dict, folder_path: str = "") -> Optional[ContributionHandle]:
        fn = getattr(self, "_apply_" + kind, None)
        if fn is None:
            self._issue("未知贡献点类型 %r（owner=%s）" % (kind, owner))
            return None
        try:
            handle = fn(owner, entry or {}, folder_path)
        except TargetResolveError as exc:
            self._issue("贡献点 %s 解析失败（owner=%s）: %s" % (kind, owner, exc))
            return None
        except Exception as exc:  # noqa: BLE001
            self._issue("贡献点 %s 注册异常（owner=%s）: %r" % (kind, owner, exc))
            return None
        if handle is not None:
            self._record(handle)
        return handle

    def apply_manifest(self, manifest) -> List[ContributionHandle]:
        """按固定的贡献点顺序应用一个插件的全部贡献。"""
        applied: List[ContributionHandle] = []
        for kind in CONTRIBUTION_KINDS:
            for entry in manifest.contributes.get(kind, []) or []:
                handle = self.apply(manifest.id, kind, entry, manifest.folder_path)
                if handle is not None:
                    applied.append(handle)
        return applied

    def apply_builtin(self, data: Optional[dict] = None, owner: str = "core") -> List[ContributionHandle]:
        """播种内置能力：内置任务类型与能力契约（标注格式由插件贡献）。"""
        if data is None:
            from core.builtin_contributions import BUILTIN_CONTRIBUTIONS
            data = BUILTIN_CONTRIBUTIONS
        applied: List[ContributionHandle] = []
        for kind in CONTRIBUTION_KINDS:
            for entry in data.get(kind, []) or []:
                handle = self.apply(owner, kind, entry, "")
                if handle is not None:
                    applied.append(handle)
        return applied

    # ------------------------------------------------------------------
    # 撤销
    # ------------------------------------------------------------------
    def unregister_owner(self, owner: str) -> int:
        handles = self._handles.pop(owner, [])
        for handle in reversed(handles):
            handle.remove()
        if handles:
            print("[ContributionRegistry] 已撤销 %s 的 %d 个贡献点" % (owner, len(handles)))
        return len(handles)

    def owner_of(self, kind: str, ident: str) -> str:
        for owner, handles in self._handles.items():
            for handle in handles:
                if handle.kind == kind and handle.ident == ident:
                    return owner
        return ""

    # ------------------------------------------------------------------
    # 能力契约
    # ------------------------------------------------------------------
    def capability(self, name: str):
        """取某个能力当前的 provider（无则 None）。"""
        stack = self._capabilities.get(name) or []
        return stack[-1][1] if stack else None

    def capability_owner(self, name: str) -> str:
        stack = self._capabilities.get(name) or []
        return stack[-1][0] if stack else ""

    def capabilities(self) -> Dict[str, Any]:
        """{能力名: provider 实例} 的浅拷贝。"""
        return {name: stack[-1][1] for name, stack in self._capabilities.items() if stack}

    def capability_names(self) -> List[str]:
        return sorted(name for name, stack in self._capabilities.items() if stack)

    def capability_revision(self) -> int:
        return self._capability_revision

    def _apply_capabilities(self, owner, entry, folder_path):
        name = entry.get("name") or ""
        provider_ref = entry.get("provider") or ""
        if not name or not provider_ref:
            self._issue("能力贡献点缺少 name/provider（owner=%s）" % owner)
            return None
        stack = self._capabilities.setdefault(name, [])
        replace = bool(entry.get("replace", False))
        if stack and not replace:
            self._issue("能力 %r 已被 %s 占据，跳过 %s（可用 replace=true 覆盖）"
                        % (name, stack[-1][0], owner))
            return None
        provider = resolve_target(provider_ref, owner, folder_path)
        if isinstance(provider, type):
            provider = provider()
        stack.append((owner, provider))
        self._capability_revision += 1
        identity = id(provider)

        def _drop(owner=owner, name=name, identity=identity):
            stack = self._capabilities.get(name) or []
            for idx in range(len(stack) - 1, -1, -1):
                if stack[idx][0] == owner and id(stack[idx][1]) == identity:
                    stack.pop(idx)
                    break
            if not stack:
                self._capabilities.pop(name, None)
            self._capability_revision += 1

        return ContributionHandle(
            kind="capabilities", owner=owner, ident=name,
            detail=entry.get("description") or provider_ref,
            _remove=_drop,
        )
    # ------------------------------------------------------------------
    # 各贡献点实现
    # ------------------------------------------------------------------
    def _apply_pages(self, owner, entry, folder_path):
        widget_ref = entry.get("widget") or entry.get("class") or ""
        text = entry.get("text") or entry.get("title") or entry.get("id") or owner
        order = int(entry.get("order", 99))
        position = entry.get("position", "top")
        if position not in ("top", "bottom"):
            position = "top"
        # 传原始图标名（字符串），由 register_interface 自己解析：它需要两份——
        # 一份 QIcon 供兼容路径，一份 AppIcon 供导航栏按当前主题重新取图。
        # 在这里预先解析成 QIcon 会让导航图标固化成注册那一刻的主题色。
        icon = entry.get("icon", "")

        if not widget_ref:
            self._issue("页面贡献点 %r 缺少 widget 引用（owner=%s）" % (text, owner))
            return None

        if entry.get("lazy", False):
            if self._lazy_registrar is None:
                self._issue("未注入懒加载页面适配器（owner=%s）" % owner)
                return None

            def builder():
                return resolve_target(widget_ref, owner, folder_path)

            route_key = self._lazy_registrar(builder, icon, text, order, position)
        else:
            if self._page_registrar is None:
                self._issue("未注入页面适配器（owner=%s）" % owner)
                return None
            widget = resolve_target(widget_ref, owner, folder_path)
            route_key = self._page_registrar(widget, icon, text, order, position)

        remover = self._page_remover
        return ContributionHandle(
            kind="pages", owner=owner, ident=route_key or text,
            detail="%s(order=%s,%s)" % (text, order, "lazy" if entry.get("lazy") else "eager"),
            _remove=(lambda: remover(route_key)) if (route_key and remover) else None,
        )

    def _apply_modelRoles(self, owner, entry, folder_path):
        """落地模型角色（菜单一级分组），如 vlm="通用大模型"。"""
        from core import model_api

        rid = entry.get("id") or ""
        if not rid:
            self._issue("模型角色贡献点缺少 id（owner=%s）" % owner)
            return None
        ok = model_api.register_role(
            rid,
            entry.get("label") or rid,
            order=int(entry.get("order") or 60),
            icon=self._icon(entry.get("icon", "")),
            description=entry.get("description", ""),
            enabled_key=entry.get("enabledKey"),
            capabilities=entry.get("capabilities") or [],
            owner=owner,
        )
        if not ok:
            return None
        return ContributionHandle(
            kind="modelRoles", owner=owner, ident=rid,
            detail=entry.get("label") or rid,
            _remove=lambda: model_api.unregister_role(rid, owner),
        )

    def _apply_uiGuide(self, owner, entry, folder_path):
        """落地界面向导条目：让 agent 知道界面上多了一个页面/对话框/面板/按钮。"""
        from core.common.ui_guide import ui_guide

        element_id = entry.get("id") or ""
        if not element_id:
            self._issue("uiGuide 贡献点缺少 id（owner=%s）" % owner)
            return None
        if not ui_guide.register(entry, owner=owner):
            return None
        return ContributionHandle(
            kind="uiGuide", owner=owner, ident=element_id,
            detail=entry.get("title") or element_id,
            _remove=lambda: ui_guide.unregister(element_id),
        )

    def _apply_models(self, owner, entry, folder_path):
        from core import model_api
        from core.backend import model_catalog
        from core.backend.models import registry as model_registry

        model_id = entry.get("id") or ""
        if not model_id:
            self._issue("模型贡献点缺少 id（owner=%s）" % owner)
            return None

        handle = ContributionHandle(kind="models", owner=owner, ident=model_id,
                                    detail=entry.get("name", model_id))
        done = False

        # 角色必须先注册（同插件内 modelRoles 先于 models 应用；跨插件靠 loadPriority）。
        # 未知角色降级 plain，避免模型因拼写错误彻底消失。
        role = str(entry.get("role", "example"))
        if not model_api.has_role(role):
            self._issue("模型 %r 的 role=%r 未注册，已按 plain 处理（可用: %s）"
                        % (model_id, role, [s.id for s in model_api.list_roles()]))
            role = "plain"

        # 能力矩阵（清单层已规范化：role 单值兼容为 roles=[role]）
        roles = [str(r) for r in (entry.get("roles") or []) if str(r).strip()] or [role]
        tasks = [str(t) for t in (entry.get("tasks") or []) if str(t).strip()]
        require_weights = bool(entry.get("require_weights"))
        infer_tasks_from_weights = bool(entry.get("infer_tasks_from_weights"))
        accepted_exts = [str(e) for e in (entry.get("accepted_exts") or []) if str(e).strip()]
        matrix = {
            "roles": roles,
            "tasks": tasks,
            "require_weights": require_weights,
            "infer_tasks_from_weights": infer_tasks_from_weights,
            "accepted_exts": accepted_exts,
        }

        cls_ref = entry.get("class") or entry.get("wrapper") or ""
        if cls_ref:
            cls = resolve_target(cls_ref, owner, folder_path)
            ok = _call_with_supported_kwargs(
                model_registry.register_wrapper, (cls, model_id),
                dict(
                    img_size=int(entry.get("imgSize") or entry.get("img_size") or 640),
                    weight_path_key=entry.get("weightPathKey") or entry.get("weight_path_key"),
                    category=entry.get("category") or model_id,
                    role=role,
                    owner=owner,
                    family_tokens=entry.get("familyTokens") or [],
                    # 部署声明随条目进注册表：ModelFactory 与推理服务端都从这里读，
                    # 不再需要单独的 serverBackends 贡献点。
                    extra={k: v for k, v in {
                        "backend": entry.get("backend"),
                        "serverClass": entry.get("serverClass"),
                        "weights": entry.get("weights"),
                        "endpoint": entry.get("endpoint"),
                        "endpointSetting": entry.get("endpointSetting"),
                        "endpointEnv": entry.get("endpointEnv"),
                        "supportsReuse": entry.get("supportsReuse"),
                        # 注意：不能用 "if v"——supportsReuse=False 是有效声明，会被误删
                    }.items() if v is not None and v != ""},
                    **matrix,
                ),
            )
            if ok:
                done = True
                handle.add_remover(lambda: model_registry.unregister_owner(owner))

        # 需要指定权重的类型（requireWeights）没有可下载文件，不进模型清单
        needs_weights = bool(matrix.get("require_weights"))
        if needs_weights and not entry.get("catalog"):
            pass
        elif entry.get("catalog") is not None or entry.get("name"):
            descriptor = dict(entry.get("catalog") or {})
            descriptor.setdefault("id", model_id)
            if entry.get("name"):
                descriptor.setdefault("name", entry["name"])
            for key in ("category", "role", "description", "files", "bundled_in_setup",
                        "auto_download", "requires", "reuses", "manual_hint",
                        "not_applicable_reason", "capabilities"):
                if key in entry:
                    descriptor.setdefault(key, entry[key])
            for key, value in matrix.items():
                descriptor.setdefault(key, value)
            if model_catalog.register_descriptor(owner, descriptor):
                done = True
                handle.add_remover(lambda: model_catalog.unregister_owner(owner))

        # 适配器：显式 adapter 引用 + 声明的能力（二者可只给一个）。
        # adapter 惰性构造：resolve_target 拿到类/实例后包成 factory，首次取用时实例化。
        adapter_ref = entry.get("adapter") or ""
        capabilities = [str(c) for c in (entry.get("capabilities") or []) if str(c).strip()]
        if adapter_ref or capabilities:
            factory = None
            instance = None
            if adapter_ref:
                target = resolve_target(adapter_ref, owner, folder_path)
                if isinstance(target, type):
                    factory = target
                else:
                    instance = target
            if model_api.register_adapter(model_id, adapter=instance, factory=factory,
                                          capabilities=capabilities, owner=owner):
                done = True
                handle.add_remover(
                    lambda mid=model_id, o=owner: model_api.unregister_adapter(mid, o))

        return handle if done else None

    def _apply_taskTypes(self, owner, entry, folder_path):
        from core.common.task_registry import TaskType, task_registry

        task_id = entry.get("id") or ""
        if not task_id:
            self._issue("任务类型贡献点缺少 id（owner=%s）" % owner)
            return None

        exporter = entry.get("exporter") or {}
        if exporter and not isinstance(exporter, dict):
            self._issue("任务类型 %r 的 exporter 必须是 {格式: 导出实现} 映射" % task_id)
            exporter = {}

        task = TaskType(
            id=task_id,
            name=entry.get("name") or task_id,
            icon=entry.get("icon") or "TAG",
            order=int(entry.get("order", 50)),
            default_export=entry.get("defaultExport") or entry.get("default_export"),
            shape_kinds=list(entry.get("shapeKinds") or entry.get("shape_kinds") or []),
            annotatable=bool(entry.get("annotatable", True)),
            requires_rotation=bool(entry.get("requiresRotation", entry.get("requires_rotation", False))),
            owner=owner,
            validator_ref=entry.get("validator"),
            exporter_map=dict(exporter),
            annotation=dict(entry.get("annotation") or {}),
            result_kind=str(entry.get("resultKind") or "annotations"),
            normalizer_ref=entry.get("normalizer"),
        )
        ok = task_registry.register(task, owner=owner, plugin_id=owner, folder_path=folder_path)
        if not ok:
            return None
        return ContributionHandle(
            kind="taskTypes", owner=owner, ident=task_id, detail=task.name,
            _remove=lambda: task_registry.unregister_owner(owner),
        )

    def _apply_formats(self, owner, entry, folder_path):
        from core.backend.formats.registry import format_registry

        cls_ref = entry.get("class") or entry.get("handler") or ""
        if not cls_ref:
            self._issue("格式贡献点缺少 class（owner=%s）" % owner)
            return None
        handler = resolve_target(cls_ref, owner, folder_path)
        format_id = entry.get("id") or handler.__name__
        ok = format_registry.register(
            handler,
            priority=int(entry.get("priority", 500)),
            owner=owner,
            format_id=format_id,
            extensions=entry.get("extensions") or [],
            subdir=entry.get("subdir") or "",
            subdir_aliases=entry.get("subdirAliases") or [],
            aliases=entry.get("aliases") or [],
            universal=bool(entry.get("universal", False)),
            preferred_task=entry.get("preferredTask"),
            load_kwargs=entry.get("loadKwargs") or [],
            patterns=entry.get("patterns") or [],
            ui_order=entry.get("uiOrder") or 0,
        )
        if not ok:
            return None
        return ContributionHandle(
            kind="formats", owner=owner, ident=format_id, detail=handler.__name__,
            _remove=lambda: format_registry.unregister_owner(owner),
        )

    def _apply_importers(self, owner, entry, folder_path):
        """导入源贡献点：把「发现数据集」这一步变成可插拔对象。

        与 formats 一样采用"先注册者赢"：内置三源在启动早期占位，
        插件只能用未被占用的 id（避免导入行为被插件悄悄替换）。
        """
        from core.common.importers import importers as importer_registry

        source = resolve_target(entry.get("class") or "", owner, folder_path)
        if isinstance(source, type):
            try:
                source = source()
            except Exception as exc:  # noqa: BLE001
                self._issue("导入源 %s 实例化失败: %s" % (entry.get("id"), exc))
                return None
        source_id = entry.get("id") or getattr(source, "id", "")
        try:
            source.id = source_id
            if entry.get("label"):
                source.label = entry["label"]
            if entry.get("priority") is not None:
                source.priority = int(entry["priority"])
        except Exception:  # noqa: BLE001
            pass
        if not importer_registry.register(source, owner=owner):
            return None
        return ContributionHandle(
            kind="importers", owner=owner, ident=source_id,
            detail=type(source).__name__,
            _remove=lambda: importer_registry.unregister(source_id, owner),
        )

    def _apply_inferenceBackends(self, owner, entry, folder_path):
        """推理后端贡献点：插件提供"模型对象怎么来"的工厂。"""
        from core.backend.inference_backends import BackendSpec, inference_backends

        target = resolve_target(entry.get("class") or "", owner, folder_path)
        if isinstance(target, type):
            try:
                target = target()
            except Exception as exc:  # noqa: BLE001
                self._issue("推理后端 %s 实例化失败: %s" % (entry.get("id"), exc))
                return None
        builder = getattr(target, "build", None)
        if builder is None and callable(target):
            builder = target
        if builder is None:
            self._issue("推理后端 %s 缺少 build() 或不可调用" % entry.get("id"))
            return None
        backend_id = (entry.get("id") or "").strip().lower()
        spec = BackendSpec(id=backend_id, label=entry.get("label") or backend_id,
                           builder=builder, owner=owner,
                           priority=int(entry.get("priority", 100)),
                           description=entry.get("description", ""))
        if not inference_backends.register(spec):
            return None
        return ContributionHandle(
            kind="inferenceBackends", owner=owner, ident=backend_id,
            detail=type(target).__name__,
            _remove=lambda: inference_backends.unregister(backend_id, owner),
        )

    def _apply_evaluators(self, owner, entry, folder_path):
        """评测器贡献点：func(view, predict, **kwargs) -> metrics。"""
        from core.common.evaluators import EvaluatorSpec, evaluators

        target = resolve_target(entry.get("class") or "", owner, folder_path)
        if isinstance(target, type):
            try:
                target = target()
            except Exception as exc:  # noqa: BLE001
                self._issue("评测器 %s 实例化失败: %s" % (entry.get("id"), exc))
                return None
        func = getattr(target, "evaluate", None) or getattr(target, "run", None)
        if func is None and callable(target):
            func = target
        if func is None:
            self._issue("评测器 %s 缺少 evaluate()/run() 或不可调用" % entry.get("id"))
            return None
        evaluator_id = entry.get("id") or ""
        spec = EvaluatorSpec(id=evaluator_id, label=entry.get("label") or evaluator_id,
                             func=func, owner=owner,
                             description=entry.get("description", ""))
        if not evaluators.register(spec):
            return None
        return ContributionHandle(
            kind="evaluators", owner=owner, ident=evaluator_id,
            detail=type(target).__name__,
            _remove=lambda: evaluators.unregister(evaluator_id, owner),
        )

    def _apply_commands(self, owner, entry, folder_path):
        from core.common.action_registry import ActionMeta, ActionRegistry

        name = entry.get("name") or ""
        if "." not in name:
            self._issue("command %r 名称必须形如 插件.域.动作（owner=%s）" % (name, owner))
            return None
        func = resolve_target(entry.get("target") or entry.get("func") or "", owner, folder_path)
        meta = ActionMeta(
            name=name,
            description=entry.get("description", ""),
            category=entry.get("category", "插件"),
            scope=entry.get("scope", "ui"),
            params=entry.get("params") or {},
            read_only=bool(entry.get("readOnly", False)),
            background=bool(entry.get("background", False)),
        )
        registry = ActionRegistry.instance()
        if not registry.register_callable(name, func, meta, plugin=owner):
            return None
        return ContributionHandle(
            kind="commands", owner=owner, ident=name, detail=meta.description[:40],
            _remove=lambda: registry.unregister_action(name),
        )

    def _apply_settings(self, owner, entry, folder_path):
        title = entry.get("title") or entry.get("id") or ""
        if not title or self._card_registrar is None:
            self._issue("配置卡片缺少 title 或适配器（owner=%s）" % owner)
            return None
        widget_ref = entry.get("widget") or entry.get("class") or ""
        widget_cls = resolve_target(widget_ref, owner, folder_path)
        order = int(entry.get("order", 100))
        self._card_registrar(title, widget_cls, order)
        remover = self._card_remover
        return ContributionHandle(
            kind="settings", owner=owner, ident=title, detail=widget_cls.__name__,
            _remove=(lambda: remover(title)) if remover else None,
        )

    def _apply_services(self, owner, entry, folder_path):
        instance_ref = entry.get("instance") or entry.get("class") or ""
        if not instance_ref:
            self._issue("service 贡献点缺少 instance（owner=%s）" % owner)
            return None
        if self._service_registrar is None:
            self._issue("未注入 service 适配器（owner=%s）" % owner)
            return None
        instance = resolve_target(instance_ref, owner, folder_path)
        if isinstance(instance, type):
            instance = instance()
        prefix = entry.get("prefix") or owner
        self._service_registrar(instance, prefix)
        from core.common.action_registry import ActionRegistry
        registry = ActionRegistry.instance()
        return ContributionHandle(
            kind="services", owner=owner, ident=entry.get("id") or type(instance).__name__,
            detail=prefix,
            _remove=lambda: registry.unregister_instance(instance),
        )

    # ------------------------------------------------------------------
    # 观测
    # ------------------------------------------------------------------
    def counts(self) -> Dict[str, int]:
        out = {k: 0 for k in CONTRIBUTION_KINDS}
        for handles in self._handles.values():
            for handle in handles:
                out[handle.kind] = out.get(handle.kind, 0) + 1
        return out

    def snapshot(self) -> List[dict]:
        rows = []
        for owner in sorted(self._handles):
            for handle in self._handles[owner]:
                rows.append({"owner": owner, "kind": handle.kind,
                             "id": handle.ident, "detail": handle.detail})
        return rows

    def issues(self) -> List[str]:
        return list(self._issues)


#: 全局单例（main.py 装配时使用）
contribution_registry = ContributionRegistry()
