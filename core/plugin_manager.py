# SPDX-License-Identifier: MIT
"""
插件管理器，支持插件的物理隔离、动态发现、依赖排序加载和卸载
"""
import os
import json
import re
import sys
import shutil
import time
import importlib.util
from abc import ABC, abstractmethod
from typing import Dict, List, Any, Optional, Callable

from core.common.action_registry import action
from core.common.app_paths import settings_dir, userdata_root


class CapabilityError(RuntimeError):
    """插件声明/消费的能力（capabilities 贡献点）不存在。"""


class IPlugin(ABC):
    """所有插件必须实现此接口"""

    @staticmethod
    @abstractmethod
    def plugin_id() -> str:
        """插件唯一标识"""

    @staticmethod
    @abstractmethod
    def plugin_name() -> str:
        """插件显示名称"""

    @staticmethod
    @abstractmethod
    def plugin_icon() -> str:
        """图标名（core/common/icons.py 的 AppIcon 名；未知名称给空图标）"""

    @staticmethod
    def dependencies() -> list:
        """依赖的其他插件ID列表"""
        return []

    @abstractmethod
    def on_load(self, ctx: 'PluginContext'):
        """插件加载时调用"""

    @abstractmethod
    def on_unload(self, ctx: 'PluginContext'):
        """插件卸载时调用"""


class CapabilityPlugin(IPlugin):
    """纯能力插件占位实例。

    这类插件的插件声明只有 contributes（模型/任务/格式/命令/设置/服务），没有页面、
    也没有 entry：贡献点已在清单阶段落地，这里提供一个空实现让"已加载"状态、
    依赖检查与卸载流程与普通插件保持一致。
    """

    def __init__(self, plugin_id: str, name: str = "", icon: str = "ROBOT"):
        self._id = plugin_id
        self._name = name or plugin_id
        self._icon = icon or "ROBOT"

    def plugin_id(self) -> str:
        return self._id

    def plugin_name(self) -> str:
        return self._name

    def plugin_icon(self) -> str:
        return self._icon

    def on_load(self, ctx: 'PluginContext'):
        pass

    def on_unload(self, ctx: 'PluginContext'):
        pass


class PluginContext:
    """插件运行时上下文，由核心 Shell 提供"""

    # 插件图标字符串 → AppIcon 实例的映射。
    #
    # 值必须是能「每次重新解析」的 AppIcon，而不是 QIcon：AppIcon.icon() 会按
    # 当前主题挑 _light/_dark 文件。早期这里直接缓存 QIcon，首次解析发生在深色
    # 主题下，白色图形就被永久固化 —— 切到亮主题后导航图标仍是白的，正是这个原因。
    _ICON_MAP = None

    # 默认图标（同样存 AppIcon，解析时才取 QIcon）
    _DEFAULT_ICON = None

    @classmethod
    def _ensure_icon_map(cls):
        """懒初始化「图标名 -> AppIcon」映射（只建一次）。"""
        if cls._ICON_MAP is not None:
            return
        from core.common.icons import AppIcon

        cls._DEFAULT_ICON = AppIcon.MODEL
        cls._ICON_MAP = {
            "HOME": AppIcon.DASHBOARD,
            "TAG": AppIcon.TAG,
            "HISTORY": AppIcon.HISTORY,
            "IMAGE": AppIcon.IMAGE,
            "VIEW": AppIcon.VIEW,
            "ROBOT": AppIcon.AGENT,
            "RULER": AppIcon.ROI,          # 原 UNIT（标尺），用 ROI 框代替
            "TEST": AppIcon.TEST,
            "FLOW": AppIcon.FLOW,
            "DIAGNOSE": AppIcon.SEARCH,
            "TRAINING": AppIcon.TRAINING,
            "SETTING": AppIcon.SETTING,
            "PEOPLE": AppIcon.USER,
            "FOLDER": AppIcon.FOLDER,
            "EDIT": AppIcon.EDIT,
            "ADD": AppIcon.ADD,
            "DELETE": AppIcon.DELETE,
            "SEARCH": AppIcon.SEARCH,
            "SAVE": AppIcon.SAVE,
            "CLOSE": AppIcon.CLOSE,
            "BRIGHTNESS": AppIcon.THEME,
        }

    @classmethod
    def _resolve_icon(cls, icon):
        """把插件声明的图标名解析成 QIcon（当前主题的一张快照）。

        适合 setIcon() 这类一次性取图的调用方。**不要**用它给需要跟随主题
        的控件（导航栏）：QIcon 是快照，切主题后不会变，用 _resolve_icon_spec。
        """
        if not isinstance(icon, str):
            return icon  # 已经是 QIcon

        cls._ensure_icon_map()
        spec = cls._ICON_MAP.get(icon.upper(), cls._DEFAULT_ICON)
        return spec.icon()

    @classmethod
    def _resolve_icon_spec(cls, icon):
        """把插件声明的图标名解析成**可重复解析**的 AppIcon（不转 QIcon）。

        导航栏每次重建图标时都要按当前主题重新取图，所以这条链路必须保留
        AppIcon 本身。早期这里返回 QIcon，插件注册发生在启动时的深色主题下，
        白色图形被永久固化——切到亮主题后导航图标仍是白的、且没有任何异常。
        非字符串入参（插件直接给了 QIcon）原样返回。
        """
        if not isinstance(icon, str):
            return icon

        cls._ensure_icon_map()
        return cls._ICON_MAP.get(icon.upper(), cls._DEFAULT_ICON)

    def __init__(self, main_window, event_bus):
        self._main_window = main_window
        self._event_bus = event_bus
        self._project_service = None
        self._config_cards = []  # [(order, title, widget_class), ...]
        self._state_router = None  # StateRouter 单例，由 main.py 注入
        #: 具名服务表："annotation.manual" -> 实例（跨插件查找用）
        self._services = {}
        #: 当前正在执行 on_load 的插件 id（_load_plugin 设置，用于归属扩展注册）
        self._current_plugin = ""
        #: plugin_id -> [清理动作]：插件 on_load 期间注册的页面/服务/提示词段/订阅等，
        #  卸载或热重载时按归属统一回收（宿主内置注册不记账）
        self._owned: Dict[str, List[Callable]] = {}
        #: 反向引用 PluginManager（取清单显示名用；独立构造上下文时为 None）
        self._manager = None

    # ---- 生命周期账本：按插件归属登记清理动作 ----

    def _own(self, cleanup: Callable):
        """登记归属于当前插件 on_load 的清理动作；宿主内置注册（无归属）不登记。"""
        owner = self._current_plugin
        if not owner or not callable(cleanup):
            return
        self._owned.setdefault(owner, []).append(cleanup)

    def register_cleanup(self, callback: Callable):
        """插件注册自定义清理（停线程、删临时文件、复位单例等）。

        卸载与热重载时按注册顺序的逆序执行一次；异常只打印，不阻断其他清理。
        """
        self._own(callback)

    def run_owner_cleanups(self, owner: str) -> int:
        """执行并清空某个插件的全部清理动作，返回执行条数。"""
        items = self._owned.pop(owner, [])
        for fn in reversed(items):
            try:
                fn()
            except Exception as exc:  # noqa: BLE001
                print("[PluginManager] 清理 %s 的注册资源失败: %r" % (owner, exc))
        return len(items)

    def _drop_service(self, key: str, instance):
        """回收具名服务键并注销该实例的 action。"""
        if self._services.get(key) is instance:
            self._services.pop(key, None)
        try:
            from core.common.action_registry import ActionRegistry
            ActionRegistry.instance().unregister_instance(instance)
        except Exception:  # noqa: BLE001
            pass

    def _retire_interface(self, route_key: str) -> bool:
        """注销页面实例的 action 并从宿主移除页面（懒加载页按路由键）。"""
        from core.common.action_registry import ActionRegistry
        registry = ActionRegistry.instance()
        widget = self._main_window.find_interface(route_key)
        if widget is None:
            return self._main_window.remove_plugin_interface(route_key)
        for inst in (widget, getattr(widget, "draw_area", None)):
            if inst is not None:
                registry.unregister_instance(inst)
        return self._main_window.remove_plugin_interface(route_key)

    def _unregister_handlers(self, mapping: dict):
        """逐条退订状态处理器（宿主内置 StateRouter）。"""
        if self._state_router is None or not mapping:
            return
        for type_, handler in mapping.items():
            try:
                self._state_router.unregister(type_, handler)
            except Exception:  # noqa: BLE001
                pass

    def _unregister_prompt_section_id(self, section_id: str):
        try:
            from core.agent.prompt_manager import PromptManager
            PromptManager.instance().unregister_section(section_id)
        except Exception:  # noqa: BLE001
            pass

    def _unregister_prompt_prefix(self, prefix: str):
        """移除按 action 域自动生成的提示词段（prefix.*）。"""
        if not prefix:
            return
        try:
            from core.agent.prompt_manager import PromptManager
            PromptManager.instance().unregister_plugin(prefix)
        except Exception:  # noqa: BLE001
            pass

    def register_interface(self, widget, icon, text: str, order: int = 99, position: str = "top"):
        """注册导航页，同时自动注册界面的 @action 方法，并按域自动生成提示词知识段。

        Returns:
            页面路由键（一般等于 widget.objectName()），可用于 remove_interface_by_route。
        """
        resolved_icon = self._resolve_icon(icon)
        icon_spec = self._resolve_icon_spec(icon)
        route_key = self._main_window.add_plugin_interface(
            widget, resolved_icon, text, order, position, icon_spec=icon_spec)
        self.register_page_actions(widget)
        self._own(lambda: self._retire_interface(route_key))
        return route_key

    def register_lazy_interface(self, builder: Callable, icon, text: str,
                                order: int = 99, position: str = "top"):
        """注册懒加载导航页：首次显示时才调用 builder() 构造真实界面。

        Args:
            builder: 无参可调用对象，返回 QWidget 实例。
            icon: 图标名/FluentIcon。
            text: 导航栏显示文本。
            order: 排序值。
            position: "top" / "bottom"。
        """
        resolved_icon = self._resolve_icon(icon)
        icon_spec = self._resolve_icon_spec(icon)
        # 懒加载页面在很久之后才实体化，届时 _current_plugin 已复位，
        # 所以在这里就把归属插件捕获进闭包。
        owner_plugin = self.current_plugin
        route_key = self._main_window.add_plugin_interface(
            None, resolved_icon, text, order, position,
            lazy_builder=builder, icon_spec=icon_spec,
            on_build=lambda w, pid=owner_plugin: self.register_page_actions(w, pid))
        self._own(lambda: self._retire_interface(route_key))
        return route_key

    def _plugin_label(self, plugin_id: str) -> str:
        """插件显示名（清单 name）；未登记时返回空串，由调用方回落默认映射。"""
        pid = (plugin_id or "").strip()
        if not pid or pid == "core":
            return ""
        manager = getattr(self, "_manager", None)
        if manager is None:
            return ""
        meta = manager.plugin_meta.get(pid) or {}
        manifest = manager.manifests.get(pid)
        return (meta.get("name")
                or (getattr(manifest, "name", "") if manifest else "")
                or "").strip()

    def register_page_actions(self, widget, plugin: str = "", plugin_label: str = "") -> str:
        """把界面的 @action / draw_area 动作录入 ActionRegistry，并生成提示词知识段。

        返回 action 前缀。懒加载页面在实体化后由 Shell 回调本方法，
        此时通过 plugin 参数带上注册时的插件归属（默认取当前正在加载的插件）。

        Args:
            widget: 页面控件
            plugin: 归属插件 id，缺省取 current_plugin
            plugin_label: 插件显示名，缺省按清单查
        """
        from core.common.action_registry import ActionRegistry
        registry = ActionRegistry.instance()
        plugin = (plugin or self.current_plugin or "").strip()
        plugin_label = (plugin_label or self._plugin_label(plugin)).strip()
        object_name = widget.objectName()
        # 生成前缀：从 objectName 提取（如 "AnnotationInterface" → "annotation"）
        prefix = ""
        if object_name and object_name.endswith("Interface"):
            prefix = object_name[:-9].lower()  # 去掉 "Interface" 后转小写
        elif object_name:
            prefix = object_name.lower()

        registry.register_instance(widget, prefix=prefix,
                                   plugin=plugin, plugin_label=plugin_label)
        self._own(lambda: registry.unregister_instance(widget))

        # 如果界面有 draw_area 子组件，也注册其 @action 方法
        draw_area = getattr(widget, 'draw_area', None)
        if draw_area is not None:
            registry.register_instance(draw_area, prefix=prefix,
                                       plugin=plugin, plugin_label=plugin_label)
            self._own(lambda: registry.unregister_instance(draw_area))

        # 自动从 action 域前缀生成 PromptSection
        self._own(lambda: self._unregister_prompt_prefix(prefix))
        self._auto_register_prompt_sections(prefix)
        return prefix

    def register_service(self, service_instance, prefix: str = "", name: str = "",
                         plugin: str = "", plugin_label: str = ""):
        """注册 service 实例的 @action 方法到 ActionRegistry

        应与 register_interface 使用相同的前缀，以便 service 的
        @action(scope="agent") 方法覆盖 interface 的同名 action。
        建议在 register_interface 之前调用，确保 service action 优先注册。

        Args:
            service_instance: Service 层实例
            prefix: action 名称前缀（建议与 register_interface 一致）
            plugin: 归属插件 id，缺省取 current_plugin
            plugin_label: 插件显示名，缺省按清单查
        """
        from core.common.action_registry import ActionRegistry
        registry = ActionRegistry.instance()
        plugin = (plugin or self.current_plugin or "").strip()
        plugin_label = (plugin_label or self._plugin_label(plugin)).strip()
        registry.register_instance(service_instance, prefix=prefix,
                                   plugin=plugin, plugin_label=plugin_label)
        # 具名登记：prefix + "." + name，供 ctx.get_service("annotation.manual") 查找
        short = name or type(service_instance).__name__.lower()
        key = "%s.%s" % (prefix, short) if prefix else short
        self._services[key] = service_instance
        self._own(lambda k=key, inst=service_instance: self._drop_service(k, inst))

    # ------------------------------------------------------------------
    # 跨插件查找：具名服务 + 能力契约
    # ------------------------------------------------------------------
    def get_service(self, key: str):
        """按 "域.名字" 取服务实例；不存在返回 None。"""
        return self._services.get(key)

    def list_services(self, prefix: str = ""):
        """列出服务键（可按前缀过滤），便于诊断与插件列表展示。"""
        keys = sorted(self._services)
        if prefix:
            keys = [k for k in keys if k == prefix or k.startswith(prefix + ".")]
        return keys

    def capability(self, name: str):
        """取某个能力的 provider 实例（无则 None）。"""
        from core.plugin_registry import contribution_registry
        return contribution_registry.capability(name)

    def capabilities(self):
        from core.plugin_registry import contribution_registry
        return contribution_registry.capabilities()

    def require_capability(self, name: str):
        """取能力 provider；缺失时抛 CapabilityError（带安装/启用提示）。"""
        provider = self.capability(name)
        if provider is None:
            raise CapabilityError(
                "缺少能力 %r：请在插件配置里启用提供该能力的插件（contributes.capabilities）" % name)
        return provider

    def capability_changed(self, name: str, extra: dict = None):
        """广播能力变化，消费者据此刷新 UI（模型列表、按钮可用性等）。"""
        payload = {"capability": name}
        if extra:
            payload.update(extra)
        try:
            self.publish("capability_changed", payload)
        except Exception as exc:  # noqa: BLE001
            print("[PluginManager] capability_changed 广播失败: %r" % (exc,))

    # ------------------------------------------------------------------
    # 通用扩展点：插件声明扩展点，其他插件向其贡献条目
    #
    # 这一组方法不含任何领域语义：标注插件用它声明 consumers/actions/hooks/
    # panels，第三方插件用同一套方法声明自己的扩展点。机制见
    # core/extension_points.py。
    # ------------------------------------------------------------------

    def _point_id(self, name: str) -> str:
        """短名补当前插件前缀；完整 id 原样返回（前缀由注册表校验）。"""
        raw = (name or "").strip()
        if not raw:
            return ""
        if "." in raw:
            return raw
        return "%s.%s" % (self.current_plugin, raw)

    def declare_extension_point(self, name: str, *, kind: str = "item",
                                title: str = "", contract=None,
                                multi: bool = True, order: int = 100,
                                purpose: str = "", registration=(),
                                key_domain: str = "", replace_risk: str = "") -> str:
        """声明一个可被其他插件扩展的点，返回完整 id（失败返回空串）。

        name 用短名（如 "consumers"）时自动带上本插件前缀；也可以传完整 id，
        但其前缀必须等于本插件 id —— 别的插件无法冒名声明。
        contract 见 core.extension_points.ExtensionContract。
        """
        from core.extension_points import extension_points
        point_id = extension_points.declare(
            self.current_plugin, name, kind=kind, title=title, contract=contract,
            multi=multi, order=order, purpose=purpose,
            registration=tuple(registration or ()), key_domain=key_domain,
            replace_risk=replace_risk)
        if point_id:
            self._own(lambda pid=point_id, p=self.current_plugin:
                      extension_points.retract(pid, p))
        return point_id

    def retract_extension_point(self, name: str) -> int:
        """撤销扩展点及其全部贡献，返回撤销条目数。"""
        from core.extension_points import extension_points
        return extension_points.retract(self._point_id(name), self.current_plugin)

    def contribute(self, point_id: str, item_id: str, payload, *,
                   order: int = 100, meta: dict = None) -> bool:
        """向某个扩展点提交一条载荷（owner 自动取当前插件）。

        point_id 要写完整 id（如 "annotation.consumers"）；载荷类型由声明方
        解释，宿主只保存不解释。成功提交的条目记在生命周期账本上，插件卸载或
        热重载时自动撤回，调用方不需要手工回收。
        """
        from core.extension_points import extension_points
        pid = self._point_id(point_id)
        # item_id 为空时注册表会用「@对象id」兜底；这里先算出同一个值，
        # 撤回时才能定位到实际落地的条目。
        iid = (str(item_id or "").strip() or "@%d" % id(payload))
        ok = extension_points.contribute(
            self.current_plugin, pid, iid, payload, order=order, meta=meta)
        if ok:
            # 贡献随插件卸载自动收回，与 declare 声明的点一样记在生命周期账本上。
            self._own(lambda p=pid, i=iid, o=self.current_plugin:
                      extension_points.withdraw(p, i, o))
        return ok

    def withdraw(self, point_id: str, item_id: str) -> bool:
        """撤销自己提交的一条载荷。"""
        from core.extension_points import extension_points
        return extension_points.withdraw(
            self._point_id(point_id), item_id, self.current_plugin)

    def extension_point(self, point_id: str):
        """取扩展点声明；未声明返回 None。"""
        from core.extension_points import extension_points
        return extension_points.point(self._point_id(point_id))

    def extension_items(self, point_id: str, owner: str = "") -> list:
        """按 (order, item_id) 取扩展点条目（ExtensionEntry 列表）。"""
        from core.extension_points import extension_points
        return extension_points.items(self._point_id(point_id), owner)

    def emit_extension(self, point_id: str, event: str, payload=None) -> list:
        """触发 hook 类扩展点，返回各回调结果（异常只记问题不打断）。"""
        from core.extension_points import extension_points
        return extension_points.emit(self._point_id(point_id), event, payload)

    def on_extension_changed(self, point_id: str, callback) -> None:
        """订阅某扩展点的变更；回调收到 point_id。卸载时自动退订。"""
        from core.extension_points import extension_points
        self._own(extension_points.on_changed(callback))

    def _auto_register_prompt_sections(self, prefix: str):
        """按 action 名的域前缀自动生成提示词知识段

        将同一域前缀下的所有 action 的描述聚合为一个 PromptSection。
        域前缀即 action 名的第一个点之前的部分（如 "interact.add_sam_point" 的域是 "interact"）。
        """
        from core.common.action_registry import ActionRegistry
        from core.agent.prompt_manager import PromptManager, PromptSection

        registry = ActionRegistry.instance()

        # 按域分组：domain -> [(ActionMeta, full_name)]
        domain_actions = {}
        for full_name, (_, _, meta) in registry._actions.items():
            if not full_name.startswith(f"{prefix}."):
                continue
            if "." not in meta.name:
                continue  # 无域前缀的 action 跳过
            if getattr(meta, "scope", "ui") != "agent":
                continue  # 仅将 agent 可调工具的描述注入知识段，避免诱导 agent 调 scope=ui 的界面/录制 action
            domain = meta.name.split(".")[0]
            if domain not in domain_actions:
                domain_actions[domain] = []
            domain_actions[domain].append((meta, full_name))

        pm = PromptManager.instance()

        # 域显示名映射
        DOMAIN_TITLES = {
            "interact": "画布交互操作",
            "edit": "标注编辑操作",
            "nav": "图片导航操作",
            "batch": "批量自动标注",
            "resource": "辅助资源管理",
            "review": "质量审查",
            "category": "类别管理",
            "misc": "其他操作",
        }

        # 域关键词映射（每个域的核心关键词）
        DOMAIN_KEYWORDS = {
            "interact": ["交互", "绘制", "SAM", "打点", "视图", "缩放", "画布"],
            "edit": ["编辑", "删除", "撤销", "修改", "保存", "标注"],
            "nav": ["导航", "翻图", "切换", "文件", "项目"],
            "batch": ["批量", "一键", "一键标注", "自动标注", "全部图片", "示例", "基于示例", "few-shot", "整张图", "整图"],
            "resource": ["模型", "示例", "提示词", "规则", "资源"],
            "review": ["筛选", "审查", "过滤", "检查"],
            "category": ["类别", "分类", "标签"],
        }

        # 域场景映射
        DOMAIN_SCENES = {
            "interact": ["sam", "manual_draw"],
            "edit": ["manual_draw", "quality_check"],
            "nav": ["navigation"],
            "batch": ["batch"],
            "resource": ["sam", "batch"],
            "review": ["quality_check"],
            "category": ["manual_draw", "batch", "quality_check"],
        }

        for domain, metas in domain_actions.items():
            section_id = f"{prefix}.{domain}"
            if pm.get_section(section_id):
                continue  # 已手动注册过则跳过

            title = DOMAIN_TITLES.get(domain, domain)

            # 聚合内容：每个 action 的描述即为提示词
            content_parts = [f"## {title}\n"]
            for meta, full_name in metas:
                # 与工具面 display_name 保持一致（去掉插件前缀、保留域前缀），如 "annotation.resource.list_examples" → "resource.list_examples"
                action_short = full_name.split(".", 1)[1] if "." in full_name else full_name
                content_parts.append(f"### {action_short}")
                content_parts.append(meta.description)

            content = "\n\n".join(content_parts)

            # 合并关键词
            keywords = list(DOMAIN_KEYWORDS.get(domain, []))
            for meta, full_name in metas:
                action_short = full_name.split(".", 1)[1] if "." in full_name else full_name
                keywords.append(action_short)

            section = PromptSection(
                section_id=section_id,
                plugin_id=prefix,
                title=title,
                description=f"{title}相关功能说明",
                keywords=keywords,
                scenes=DOMAIN_SCENES.get(domain, []),
                content=content,
                priority=6,
            )
            pm.register_section(section)

    def remove_interface(self, widget):
        """移除导航页（接受页面实例或路由键字符串）"""
        self._main_window.remove_plugin_interface(widget)

    def register_config_card(self, title: str, widget_class, order: int = 100):
        """注册配置卡片。

        title 会成为「设置 → 插件管理」组下的页面名，widget_class 实例化后直接
        放进该页；插件卸载/热重载时页面与注册一并清理。
        """
        self._config_cards.append((order, title, widget_class))
        self._own(lambda t=title: self.remove_config_card(t))

    def remove_config_card(self, title: str) -> bool:
        """移除配置卡片（插件卸载时用）"""
        before = len(self._config_cards)
        self._config_cards = [c for c in self._config_cards if c[1] != title]
        return len(self._config_cards) != before

    def get_config_cards(self) -> list:
        """返回排序后的配置卡片列表"""
        return sorted(self._config_cards, key=lambda x: x[0])

    # ---- 标注界面扩展（消费点 / 动作 / 生命周期 / 面板） ----
    # 归属自动取当前 on_load 的插件 id，插件不需要自报 owner；
    # 注册全部走 core.common 的注册表，卸载时由 PluginManager 按 owner 清理。

    @property
    def current_plugin(self) -> str:
        """当前 on_load 中的插件 id（非插件上下文时返回 core）"""
        return self._current_plugin or "core"

    @property
    def main_window(self):
        """宿主主窗口（只读）。插件做界面增强、读取当前项目时可用。"""
        return self._main_window

    # ---- 数据导入源（"导入数据集"的发现阶段） ----
    def register_importer(self, source, source_id: str = "") -> bool:
        """注册导入源实例（ImportSource 或其鸭子类型），归属当前插件。"""
        from core.common.importers import importers
        if source_id:
            try:
                source.id = source_id
            except Exception:  # noqa: BLE001
                pass
        return importers.register(source, owner=self.current_plugin)

    def remove_importer(self, source_id: str) -> bool:
        from core.common.importers import importers
        return importers.unregister(source_id, self.current_plugin)

    # ---- 推理后端（模型对象怎么来） ----
    def register_inference_backend(self, backend_id: str, builder, label: str = "",
                                   priority: int = 100, description: str = "") -> bool:
        """注册推理后端。builder(info, model_type, weight_path) -> ModelInterface | None"""
        from core.backend.inference_backends import BackendSpec, inference_backends
        return inference_backends.register(BackendSpec(
            id=backend_id, label=label or backend_id, builder=builder,
            owner=self.current_plugin, priority=priority, description=description))

    def remove_inference_backend(self, backend_id: str) -> bool:
        from core.backend.inference_backends import inference_backends
        return inference_backends.unregister(backend_id, self.current_plugin)

    # ---- 评测器（在 val 集上给模型打分） ----
    def register_evaluator(self, evaluator_id: str, func, label: str = "",
                           description: str = "") -> bool:
        """注册评测器。func(view, predict, **kwargs) -> metrics dict"""
        from core.common.evaluators import EvaluatorSpec, evaluators
        return evaluators.register(EvaluatorSpec(
            id=evaluator_id, label=label or evaluator_id, func=func,
            owner=self.current_plugin, description=description))

    def remove_evaluator(self, evaluator_id: str) -> bool:
        from core.common.evaluators import evaluators
        return evaluators.unregister(evaluator_id, self.current_plugin)

    # ---- 界面向导（让 agent 知道界面上有什么） ----
    def register_ui_element(self, element, element_id: str = "") -> bool:
        """登记一个界面元素（dict 或 UiElement），归属当前插件。

        例：ctx.register_ui_element({"id": "panel.my_panel", "kind": "panel",
        "title": "我的面板", "where": "右侧", "description": "..."})
        """
        from core.common.ui_guide import UiElement, ui_guide
        if isinstance(element, UiElement):
            return ui_guide.register(element, owner=self.current_plugin)
        data = dict(element or {})
        if element_id:
            data["id"] = element_id
        return ui_guide.register(data, owner=self.current_plugin)

    def remove_ui_element(self, element_id: str) -> bool:
        from core.common.ui_guide import ui_guide
        return ui_guide.unregister(element_id, self.current_plugin)

    @property
    def project_service(self):
        """核心项目服务"""
        return self._project_service

    @project_service.setter
    def project_service(self, svc):
        self._project_service = svc

    @property
    def event_bus(self):
        """事件总线"""
        return self._event_bus

    def subscribe(self, event: str, callback: Callable):
        """订阅事件"""
        self._event_bus.subscribe(event, callback)
        self._own(lambda e=event, cb=callback: self._event_bus.unsubscribe(e, cb))

    def publish(self, event: str, data: Any = None):
        """发布事件"""
        self._event_bus.publish(event, data)

    # ---- 统一状态路由（StateRouter）接入 ----

    def set_state_router(self, router):
        """注入全局 StateRouter（由 main.py 调用）。"""
        self._state_router = router

    def register_state_handlers(self, mapping: dict):
        """新插件声明响应的 type -> 处理器，接入统一状态信号机制。

        用法（方案 A，type 空间开放）：
            ctx.register_state_handlers({
                "project_selected":    self.on_project_changed,
                "annotations_changed": self.interface.on_annotations_changed,
            })
        """
        if self._state_router is None:
            return
        self._state_router.register_many(mapping)
        self._own(lambda m=dict(mapping): self._unregister_handlers(m))

    def unregister_state_handlers(self, mapping: dict = None):
        """卸载插件注册的处理器（on_unload 清理，幂等）。mapping 为空时清除全部。"""
        if self._state_router is None:
            return
        if not mapping:
            self._state_router.unregister()
            return
        for t, h in mapping.items():
            self._state_router.unregister(t, h)

    def publish_state(self, type_: str, data: Any = None, extra: dict = None):
        """广播统一状态事件（service/interface 层均可）。"""
        self._event_bus.publish_state(type_, data, extra)

    def switch_to(self, widget):
        """切换到指定插件界面"""
        self._main_window.switchTo(widget)

    # ---- 提示词段注册 ----

    def register_prompt_section(self, section_id: str, title: str, content: str,
                                 description: str = "", category: str = "guide",
                                 keywords: list = None, scenes: list = None,
                                 priority: int = 0):
        """注册插件的提示词知识段，供 Agent 按需注入

        Args:
            section_id: 知识段 ID（建议格式 <plugin_id>.<domain>.<subdomain>，如 "annotation.interact.sam"）
            title: 知识段标题
            content: 知识段内容（Markdown 文本）
            description: 简短说明（用于搜索预览）
            category: 知识类型（concept/guide/example/reference/rule），默认 guide
            keywords: 关键词列表（用于搜索和自动匹配）
            scenes: 适用场景列表（如 sam/manual_draw/batch/quality_check/export）
            priority: 注入优先级（数值越高越优先）
        """
        from core.agent.prompt_manager import PromptManager, PromptSection
        section = PromptSection(
            section_id=section_id,
            plugin_id="",
            title=title,
            description=description,
            category=category,
            keywords=keywords or [],
            scenes=scenes or [],
            content=content,
            priority=priority,
        )
        # 自动从 section_id 提取 plugin_id（取第一个点之前的部分）
        if "." in section_id:
            section.plugin_id = section_id.split(".")[0]
        PromptManager.instance().register_section(section)
        self._own(lambda sid=section_id: self._unregister_prompt_section_id(sid))


class PluginManager:
    """
    插件管理器

    加载规则：
    - 文件夹存在 + plugins.json 中 true  → 加载
    - 文件夹存在 + plugins.json 中 false → 忽略
    - 文件夹不存在                      → 忽略（不报错）
    - 新发现文件夹（plugins.json 无记录） → 默认 true，自动追加
    """

    def __init__(self, plugins_dir, config_path: str, context: PluginContext,
                 plugin_dirs: Optional[List[str]] = None):
        # 支持两种写法：单个目录（内置）或目录列表（索引 0=内置只读，其余=用户可写）
        raw_dirs: List[str] = []
        if plugin_dirs:
            raw_dirs.extend(str(d) for d in plugin_dirs if d)
        if isinstance(plugins_dir, (list, tuple)):
            raw_dirs.extend(str(d) for d in plugins_dir if d)
        elif plugins_dir:
            raw_dirs.append(str(plugins_dir))
        self.plugin_dirs: List[str] = []
        for item in raw_dirs:
            path = os.path.abspath(item)
            if path not in self.plugin_dirs:
                self.plugin_dirs.append(path)
        #: 内置插件目录（只读，随安装包/仓库发布）
        self.plugins_dir = self.plugin_dirs[0] if self.plugin_dirs else ""
        #: plugin_id -> "builtin" | "user"（运行期来源，取自 plugins.json 的 _sources）
        self._source: Dict[str, str] = {}
        #: plugin_id -> "builtin" | "user"（持久化在 plugins.json 的 _sources 键，不再单独建 plugin_meta 目录）
        self._sources: Dict[str, str] = {}
        #: 正在热重载的插件（防重入）
        self._reloading: set = set()
        #: 正在禁用/级联停用的插件（防递归死循环）
        self._deactivating: set = set()
        self.config_path = config_path
        self.context = context
        if getattr(context, "_manager", None) is None:
            context._manager = self
        self.plugins: Dict[str, IPlugin] = {}
        self.plugin_meta: Dict[str, dict] = {}
        self.config: Dict[str, bool] = {}
        #: plugins.json 加载失败状态（损坏时禁止默认启用新插件与自动回写）
        self.load_failed: bool = False
        #: 最近一次加载/保存错误的可读描述（成功加载后清空）
        self.last_error: str = ""
        #: 损坏 plugins.json 的备份路径（未发生过损坏备份时为空串）
        self.corrupt_backup: str = ""
        #: plugin_id -> PluginManifest（v2 清单；v1 插件也有一条空贡献点的清单）
        self.manifests: Dict[str, Any] = {}
        #: plugin_id -> [ContributionHandle]（便于诊断）
        self.contributions: Dict[str, List[Any]] = {}
        self._bind_contribution_adapters()

    def _bind_contribution_adapters(self):
        """把贡献点注册表的落地适配器指向当前 PluginContext。"""
        from core.plugin_registry import contribution_registry
        ctx = self.context
        contribution_registry.bind(
            page_registrar=ctx.register_interface,
            lazy_registrar=ctx.register_lazy_interface,
            page_remover=ctx._main_window.remove_plugin_interface,
            icon_resolver=ctx._resolve_icon,
            card_registrar=ctx.register_config_card,
            card_remover=ctx.remove_config_card,
            service_registrar=ctx.register_service,
        )

    #: plugins.json 里保存插件来源标记（builtin/user）的键
    SOURCES_KEY = "_sources"

    def load_config(self) -> bool:
        """加载 plugins.json（顶层是插件开关，_sources 键存来源标记）。

        解析失败时返回 False：先把损坏文件备份为 ``plugins.json.corrupt-<timestamp>``，
        原文件保持不动，保留内存中上次可用的配置与来源；``load_failed=True`` 期间
        discover_plugins() 不会默认启用新插件，也不会自动回写 plugins.json。
        错误描述见 ``last_error``。文件不存在（首次启动）返回 True，由
        discover_plugins() 按正常流程生成默认配置。
        """
        from core.common.config_io import backup_corrupt_file
        raw: Dict[str, Any] = {}
        self.last_error = ""
        if os.path.exists(self.config_path):
            try:
                with open(self.config_path, 'r', encoding='utf-8-sig') as f:
                    loaded = json.load(f)
                if not isinstance(loaded, dict):
                    raise ValueError(f"顶层应为 JSON 对象，实际为 {type(loaded).__name__}")
                raw = loaded
            except Exception as e:
                backup = backup_corrupt_file(self.config_path)
                if backup:
                    self.corrupt_backup = backup
                self.load_failed = True
                self.last_error = (
                    f"读取插件开关失败（原文件已保留，未覆盖，自动回写已暂停）: "
                    f"{self.config_path}: {e}"
                    + (f"；损坏副本: {backup}" if backup else "；损坏副本备份失败")
                )
                print(f"[PluginManager] {self.last_error}")
                # 保留内存中上次可用配置，不把默认/空配置写回
                return False

        self._sources = {}
        stored = raw.get(self.SOURCES_KEY)
        if isinstance(stored, dict):
            for key, value in stored.items():
                if value:
                    self._sources[str(key)] = str(value)
        self.config = {key: bool(value) for key, value in raw.items()
                       if isinstance(value, bool)}
        self.load_failed = False
        return True

    def save_config(self, force: bool = False) -> bool:
        """保存配置到磁盘（插件开关 + 来源标记写同一个 plugins.json）。

        原子写（临时文件 + fsync + os.replace）；加载曾失败时默认拒绝回写并返回
        False（需 ``force=True`` 先备份损坏文件后显式覆盖）。写盘失败时原文件不变，
        记录 ``last_error`` 并继续抛出异常（与旧行为一致）。
        """
        from core.common.config_io import atomic_write_json, backup_corrupt_file
        if self.load_failed and not force:
            self.last_error = (
                f"插件开关配置加载失败，已阻止覆盖原文件: {self.config_path}；"
                "请修复或删除损坏文件后重试，或调用 save_config(force=True) 显式恢复"
                + (f"（损坏副本: {self.corrupt_backup}）" if self.corrupt_backup else "")
            )
            print(f"[PluginManager] {self.last_error}")
            return False
        payload: Dict[str, Any] = dict(self.config)
        if self._sources:
            payload[self.SOURCES_KEY] = dict(self._sources)
        try:
            if self.load_failed and force:
                backup = backup_corrupt_file(self.config_path)
                if backup:
                    self.corrupt_backup = backup
            atomic_write_json(self.config_path, payload, indent=2, ensure_ascii=False)
        except Exception as e:
            self.last_error = f"保存插件开关失败（原文件未改动）: {self.config_path}: {e}"
            print(f"[PluginManager] {self.last_error}")
            raise
        self.load_failed = False
        self.last_error = ""
        return True

    def discover_plugins(self):
        """
        扫描 plugins/ 目录，发现所有 plugin.json

        规则：
        - 文件夹存在 + config 未记录 → 默认 true，追加到 config
        - 文件夹存在 + config 为 true → 候选加载
        - 文件夹存在 + config 为 false → 跳过
        - 文件夹不存在 → 跳过
        """
        # 损坏的 plugins.json 不触发旧来源迁移（避免清掉旧 plugin_meta 却无法落盘）
        changed = False if self.load_failed else self._migrate_legacy_meta()
        if not self.load_failed:
            self._migrate_user_plugins_from_builtin()

        for index, base_dir in enumerate(self.plugin_dirs):
            default_source = "builtin" if index == 0 else "user"
            if not os.path.exists(base_dir):
                # 用户插件目录按需创建：没有安装/迁移用户插件时不留下空目录
                continue

            for folder_name in sorted(os.listdir(base_dir)):
                folder_path = os.path.join(base_dir, folder_name)
                if not os.path.isdir(folder_path):
                    continue

                # 跳过 __pycache__ 等特殊目录
                if folder_name.startswith('_') or folder_name.startswith('.'):
                    continue

                meta_path = os.path.join(folder_path, "plugin.json")
                if not os.path.exists(meta_path):
                    continue

                # 同 id 已由前面的目录（内置优先）占用
                if folder_name in self.plugin_meta:
                    print(f"[PluginManager] 插件 {folder_name} 在 {base_dir} 中被忽略："
                          f"已使用 {self._source.get(folder_name, 'builtin')} 版本")
                    continue

                # 来源：plugins.json 的 _sources 标记优先（插件统一放在 plugins/，靠标记区分内置/用户安装）
                source = self._sources.get(folder_name) or default_source
                # 旧版用户插件可能仍留在内置目录；若用户目录已有同名版本，
                # 以内置目录优先的旧逻辑会错误加载旧位置，这里跳过它。
                if index == 0 and source == "user" and any(
                    os.path.isfile(os.path.join(base, folder_name, "plugin.json"))
                    for base in self.plugin_dirs[1:]
                ):
                    print(f"[PluginManager] 跳过内置目录中的旧用户插件 {folder_name}，"
                          "改用用户目录版本")
                    continue

                # 新发现的插件，默认启用；但配置损坏时无法得知用户原来的开关，
                # 只在内存中记为禁用，既不加载也不回写（不能把用户禁用过的插件全启用）。
                if folder_name not in self.config:
                    if self.load_failed:
                        self.config[folder_name] = False
                    else:
                        self.config[folder_name] = True
                        changed = True

                self._source[folder_name] = source

                # 配置中禁用的，跳过
                if not self.config.get(folder_name, True):
                    print(f"[PluginManager] 插件 {folder_name} 已禁用，跳过")
                    continue

                # 读取元数据
                try:
                    with open(meta_path, 'r', encoding='utf-8-sig') as f:
                        meta = json.load(f)
                    meta['_folder_path'] = folder_path
                    meta['_source'] = source
                    self.plugin_meta[folder_name] = meta
                except Exception as e:
                    print(f"[PluginManager] 读取 {meta_path} 失败: {e}")

        if changed:
            self.save_config()

    def load_all(self):
        """按依赖顺序加载所有已启用的插件"""
        load_order = self._resolve_order()

        for plugin_id in load_order:
            self._load_plugin(plugin_id)

    def _resolve_order(self) -> List[str]:
        """拓扑排序，保证依赖先加载"""
        result = []
        visited = set()
        visiting = set()

        def visit(pid):
            if pid in visited:
                return
            if pid in visiting:
                print(f"[PluginManager] 循环依赖检测: {pid}")
                return
            visiting.add(pid)

            meta = self.plugin_meta.get(pid)
            if meta:
                for dep in meta.get("dependencies", []):
                    if dep in self.plugin_meta:
                        visit(dep)

            visiting.discard(pid)
            visited.add(pid)
            result.append(pid)

        def _priority(pid):
            meta = self.plugin_meta.get(pid) or {}
            try:
                return int(meta.get("loadPriority", 100))
            except (TypeError, ValueError):
                return 100

        for pid in sorted(self.plugin_meta, key=lambda p: (_priority(p), p)):
            visit(pid)

        return result

    def _load_plugin(self, plugin_id: str):
        """动态加载单个插件：解析清单 → 落地贡献点 → 执行 on_load。"""
        meta = self.plugin_meta.get(plugin_id)
        if not meta:
            return

        folder_path = meta['_folder_path']

        # 检查依赖是否已加载
        for dep in meta.get('dependencies', []):
            if dep not in self.plugins:
                print(f"[PluginManager] 插件 {plugin_id} 的依赖 {dep} 未加载，跳过")
                return

        # ---- 解析 v2 清单（贡献点声明）；任何字段问题只记 issue，不中断 ----
        from core.plugin_api import parse_manifest
        from core.plugin_registry import contribution_registry

        manifest, issues = parse_manifest(meta, folder_path, plugin_id)
        for issue in issues:
            print(f"[PluginManager] {issue}")
        self.manifests[plugin_id] = manifest

        # ---- 软依赖（requires）：能力/任务类型缺失只 warn，不阻止加载 ----
        self._check_soft_requires(plugin_id, manifest)

        entry = meta.get('entry')
        if entry is None:
            # 没有 entry 且声明了贡献点的插件 = 纯能力插件（无页面）
            entry = "" if manifest.total_contributions() > 0 else "plugin.py"

        if not entry:
            # 贡献点在归属上下文中落地，命令/服务贡献点才能带上正确插件标签
            self.context._current_plugin = plugin_id
            try:
                handles = contribution_registry.apply_manifest(manifest)
            finally:
                self.context._current_plugin = ""
            self.contributions[plugin_id] = handles
            self.plugins[plugin_id] = CapabilityPlugin(plugin_id, manifest.name, manifest.icon)
            self._register_prompt_file(plugin_id, folder_path, manifest.name, meta)
            self._register_plugin_summary(plugin_id)
            self._scan_built_pages()
            print(f"[PluginManager] 插件 {plugin_id} ({manifest.name}) 加载成功："
                  f"{len(handles)} 个贡献点，无页面")
            return

        # 动态 import
        try:
            # 解析 entry
            if ':' in entry:
                file_name, class_name = entry.split(':', 1)
            else:
                file_name, class_name = entry, None

            py_path = os.path.join(folder_path, file_name)
            if not os.path.exists(py_path):
                print(f"[PluginManager] 插件 {plugin_id} 入口文件不存在: {py_path}")
                return

            # 确保 plugins 包和插件子包在 sys.modules 中注册
            # 这样插件内的相对导入 (from .interfaces.xxx) 才能正常工作
            plugins_pkg_name = "plugins"
            plugin_pkg_name = f"plugins.{plugin_id}"
            
            if plugins_pkg_name not in sys.modules:
                import types
                plugins_pkg = types.ModuleType(plugins_pkg_name)
                plugins_pkg.__path__ = list(self.plugin_dirs) or [self.plugins_dir]
                plugins_pkg.__package__ = plugins_pkg_name
                sys.modules[plugins_pkg_name] = plugins_pkg
            
            if plugin_pkg_name not in sys.modules:
                import types
                plugin_pkg = types.ModuleType(plugin_pkg_name)
                plugin_pkg.__path__ = [folder_path]
                plugin_pkg.__package__ = plugin_pkg_name
                sys.modules[plugin_pkg_name] = plugin_pkg

            module_name = f"plugins.{plugin_id}.{os.path.splitext(file_name)[0]}"
            spec = importlib.util.spec_from_file_location(module_name, py_path)
            module = importlib.util.module_from_spec(spec)
            module.__package__ = plugin_pkg_name
            sys.modules[module_name] = module

            spec.loader.exec_module(module)

            # 找到入口类
            if class_name:
                plugin_class = getattr(module, class_name, None)
                if plugin_class is None:
                    print(f"[PluginManager] 插件 {plugin_id} 入口类 {class_name} 未找到")
                    return
            else:
                # 自动查找 IPlugin 子类
                plugin_class = None
                for attr_name in dir(module):
                    attr = getattr(module, attr_name)
                    if (isinstance(attr, type)
                        and issubclass(attr, IPlugin)
                        and attr is not IPlugin):
                        plugin_class = attr
                        break
                if plugin_class is None:
                    print(f"[PluginManager] 插件 {plugin_id} 未找到 IPlugin 子类")
                    return

            # 实例化并加载
            instance = plugin_class()

            # 贡献点先落地，on_load 中即可依赖它们（如页面已存在）；
            # 两者都在归属上下文中执行，动作才会打上本插件标签而非 core。
            self.context._current_plugin = plugin_id
            try:
                handles = contribution_registry.apply_manifest(manifest)
                self.contributions[plugin_id] = handles
                instance.on_load(self.context)
            finally:
                self.context._current_plugin = ""
            self.plugins[plugin_id] = instance

            self._register_prompt_file(plugin_id, folder_path, manifest.name, meta)
            self._register_plugin_summary(plugin_id)
            self._scan_built_pages()

            suffix = f"，{len(handles)} 个贡献点" if handles else ""
            print(f"[PluginManager] 插件 {plugin_id} ({instance.plugin_name()}) 加载成功{suffix}")

        except Exception as e:
            print(f"[PluginManager] 插件 {plugin_id} 加载失败: {e}")
            import traceback
            traceback.print_exc()
            # 回滚本次已落地的贡献点与账本资源，保持"要么整体生效、要么整体消失"
            self._rollback_load(plugin_id)

    def _scan_built_pages(self) -> int:
        """把刚建好的插件页面立刻扫进界面知识（不依赖用户先打开页面）。

        幂等：每页只扫一次（`ui_scanner.ensure_scanned` 会跳过已扫页面），
        所以每次插件加载完成调一遍，成本约为「新页面数 × 1ms」。
        """
        window = getattr(self.context, "_main_window", None)
        interfaces = getattr(window, "_plugin_interfaces", None)
        if not interfaces:
            return 0
        try:
            from core.common import ui_scanner
        except Exception:  # noqa: BLE001
            return 0
        scanned = 0
        for widget, info in list(interfaces.items()):
            try:
                title = info[1] if len(info) > 1 else ""
            except (TypeError, IndexError):
                title = ""
            try:
                report = ui_scanner.ensure_scanned(widget, page_title=title)
            except Exception as exc:  # noqa: BLE001
                print(f"[PluginManager] 扫描页面 {title!r} 失败: {exc!r}")
                continue
            if report is not None:
                scanned += 1
                if not report.entries:
                    print(f"[PluginManager] 页面 {title!r} 未扫描到任何界面元素"
                          "（检查控件文本/可见性，或补充 contributes.uiGuide）")
        return scanned

    def _register_plugin_summary(self, plugin_id: str) -> bool:
        """把插件整体说明登记进界面知识（agent 用 ui.search 就能知道"这个插件干什么"）。

        零手写：名称与描述来自清单，页面数/动作数/能力来自运行时，
        这样即使插件没把功能包成 action，agent 也知道它存在、有什么、怎么进入。
        """
        try:
            from core.common.ui_guide import ui_guide
            from core.common.action_registry import ActionRegistry
        except Exception as exc:  # noqa: BLE001
            print(f"[PluginManager] 登记插件摘要失败: {exc!r}")
            return False
        meta = self.plugin_meta.get(plugin_id) or {}
        manifest = self.manifests.get(plugin_id)
        name = meta.get("name") or (getattr(manifest, "name", "") if manifest else "") or plugin_id
        description = (meta.get("description") or "").strip()
        contributes = getattr(manifest, "contributes", {}) or {}
        pages = contributes.get("pages") or []
        capabilities = [str(c.get("name", "")).strip()
                        for c in (contributes.get("capabilities") or [])
                        if isinstance(c, dict) and c.get("name")]
        try:
            actions = [m.name for m in ActionRegistry.instance().list_actions()
                       if m.name.startswith(plugin_id + ".")]
        except Exception:  # noqa: BLE001
            actions = []
        folder = self._folder_of(plugin_id)
        has_prompt = any(os.path.exists(os.path.join(folder, n))
                         for n in ("PLUGIN.md", "AGENTS.md")) if folder else False

        parts: List[str] = []
        if description:
            parts.append(description)
        parts.append("页面 %d 个、动作 %d 个" % (len(pages), len(actions)))
        if capabilities:
            parts.append("能力：" + "、".join(capabilities))
        if has_prompt:
            parts.append("有 PLUGIN.md 详细说明")
        entry = {
            "id": "plugin:%s" % plugin_id,
            "kind": "plugin",
            "title": name,
            "description": "；".join(parts),
            "where": "插件（%s）" % plugin_id,
            "order": 5,
        }
        return bool(ui_guide.register(entry, owner=plugin_id))

    def _register_prompt_file(self, plugin_id: str, folder_path: str,
                              display_name: str = "", meta: dict = None):
        """加载插件提示词知识段：优先 AGENTS.md，其次 PLUGIN.md（插件约定载体）。"""
        meta = meta or {}
        prompt_file = ""
        for fname in ("AGENTS.md", "PLUGIN.md"):
            cand = os.path.join(folder_path, fname)
            if os.path.exists(cand):
                prompt_file = cand
                break
        if not prompt_file:
            legacy = os.path.join(folder_path, "Prompt.md")
            _debug = os.environ.get("VISIONMIND_DEBUG", "").strip().lower() in ("1", "true", "yes", "on")
            if _debug and os.path.exists(legacy):
                print(f"[PluginManager] 插件 {plugin_id} 仍使用旧文件名 Prompt.md，"
                      f"请改名为 PLUGIN.md（旧名已不再加载）")
            return
        try:
            from core.agent.prompt_manager import PromptManager, PromptSection
            content = open(prompt_file, "r", encoding="utf-8").read()
            # 关键词除 knowledge/插件 id 外，追加显示名（常为中文），
            # 使 auto_inject 能按中文对话命中
            kws = ["knowledge", plugin_id]
            title = meta.get("name") or display_name or plugin_id
            if title and title not in kws:
                kws.append(title)
            section = PromptSection(
                section_id=plugin_id,
                plugin_id=plugin_id,
                title=title,
                description=meta.get("description", ""),
                category="guide",
                keywords=kws,
                content=content,
                priority=4,
            )
            PromptManager.instance().register_section(section)
        except Exception as exc:  # noqa: BLE001
            print(f"[PluginManager] 插件 {plugin_id} 提示词段加载失败: {exc}")

    def _check_soft_requires(self, plugin_id: str, manifest) -> List[str]:
        """检查 requires 里的软依赖，返回缺失项（只 warn，不中断加载）。"""
        from core.plugin_registry import contribution_registry
        missing = []
        for req in getattr(manifest, "requires", []) or []:
            if ":" in req:
                kind, _, value = req.partition(":")
            else:
                kind, value = "capability", req
            if kind == "capability":
                if contribution_registry.capability(value) is None:
                    missing.append(req)
            elif kind == "taskType":
                from core.common.task_registry import task_registry
                if task_registry.get(value) is None:
                    missing.append(req)
            elif kind == "plugin":
                if value not in self.plugins:
                    missing.append(req)
            else:
                missing.append(req)
        for req in missing:
            print("[PluginManager] 插件 %s 的软依赖 %s 未满足（已加载，功能可能降级）"
                  % (plugin_id, req))
        return missing

    def unload_plugin(self, plugin_id: str, force: bool = False) -> bool:
        """卸载插件，返回是否真的卸载了。

        force=True 时跳过「被其他插件依赖」保护（热重载/升级用；依赖方会被一并处理）。
        """
        # 检查是否有其他插件依赖它
        if not force:
            for pid, meta in self.plugin_meta.items():
                if pid in self.plugins and plugin_id in (meta.get('dependencies') or []):
                    print(f"[PluginManager] 插件 {pid} 依赖 {plugin_id}，无法卸载")
                    return False

        plugin = self.plugins.pop(plugin_id, None)
        if plugin:
            try:
                plugin.on_unload(self.context)
            except Exception as e:
                print(f"[PluginManager] 插件 {plugin_id} 卸载失败: {e}")

        # 回收 on_load 期间登记的页面/服务/提示词段/状态处理器/事件订阅
        try:
            self.context.run_owner_cleanups(plugin_id)
        except Exception as e:  # noqa: BLE001
            print(f"[PluginManager] 插件 {plugin_id} 资源回收异常: {e}")

        # 撤销该插件落地的全部贡献点（页面/模型/任务/格式/命令/配置卡/服务动作）
        from core.plugin_registry import contribution_registry
        owned_caps, consumers = self._capability_consumers(plugin_id)
        if consumers:
            print("[PluginManager] 注意：仍有插件依赖 %s 的能力 %s -> %s（不级联卸载）"
                  % (plugin_id, owned_caps, consumers))
        # 卸载前先记住这个插件登记过哪些模型类型：unregister_owner 会把 _owners
        # 里的映射一起 pop 掉，之后就只能靠实例记录反推了。
        from core.backend.models.registry import types_of_owner as _types_of_owner
        _owned_model_types = _types_of_owner(plugin_id)
        contribution_registry.unregister_owner(plugin_id)
        if _owned_model_types:
            # 实例是用户填的权重，不随插件删除；但下拉里会消失，明确提示一次。
            try:
                from core.backend.core import report_orphan_instances
                report_orphan_instances(owner=plugin_id, types=_owned_model_types)
            except Exception as e:  # noqa: BLE001
                print(f"[PluginManager] 孤儿实例检查失败: {e}")
        # 插件声明的扩展点与贡献条目：declare/contribute 已各自登记清理，
        # 上面的 run_owner_cleanups 已按归属收回；这里只剩内核自带的引导表。
        try:
            from core.common.ui_guide import ui_guide as _ui
            _ui.unregister_owner(plugin_id)
        except Exception:  # noqa: BLE001
            pass
        for name in owned_caps:
            self.context.capability_changed(name)
        self.contributions.pop(plugin_id, None)
        self.manifests.pop(plugin_id, None)
        # 清掉模块缓存，否则同名模块仍是旧代码（热重载的核心）
        self._purge_modules(plugin_id)

        if plugin:
            print(f"[PluginManager] 插件 {plugin_id} 已卸载")
        return bool(plugin)

    # ------------------------------------------------------------------
    # 热重载
    # ------------------------------------------------------------------
    def _purge_modules(self, plugin_id: str):
        """删除 plugins.<pid> 及其子模块的缓存，使下次加载读到新代码。"""
        prefix = "plugins.%s" % plugin_id
        for name in [m for m in list(sys.modules) if m == prefix or m.startswith(prefix + ".")]:
            sys.modules.pop(name, None)
        try:
            importlib.invalidate_caches()
        except Exception:  # noqa: BLE001
            pass
        # 同一秒内改码且文件大小不变时，Python 会命中旧 .pyc，这里一并清掉
        try:
            folder = self._folder_of(plugin_id)
        except Exception:  # noqa: BLE001
            folder = ""
        if folder and os.path.isdir(folder):
            for root, dirs, _files in os.walk(folder):
                for name in list(dirs):
                    if name != "__pycache__":
                        continue
                    try:
                        shutil.rmtree(os.path.join(root, name))
                    except Exception:  # noqa: BLE001
                        pass
                    dirs.remove(name)

    def dependents_of(self, plugin_id: str, recursive: bool = True) -> List[str]:
        """返回依赖 plugin_id 且已加载的插件（按加载顺序，便于重载）。"""
        found: List[str] = []

        def collect(target: str):
            for pid, meta in self.plugin_meta.items():
                if pid in self.plugins and pid not in found and \
                        target in (meta.get('dependencies') or []):
                    found.append(pid)
                    if recursive:
                        collect(pid)

        collect(plugin_id)
        order = self._resolve_order()
        return [pid for pid in order if pid in found]

    def _capability_consumers(self, plugin_id: str):
        """返回 (owned_caps, consumers)。

        owned_caps 是本插件拥有的能力名；consumers 是清单里声明 requires 这些
        能力的其它插件 id（能力消费没有目录级依赖，卸载后它们会退化成半可用）。
        """
        try:
            from core.plugin_registry import contribution_registry
        except Exception:  # noqa: BLE001
            return [], []
        owned_caps = [name for name in contribution_registry.capability_names()
                      if contribution_registry.capability_owner(name) == plugin_id]
        consumers = [pid for pid, mf in self.manifests.items()
                     if pid != plugin_id and any(
                         r in ("capability:" + name, name) for r in getattr(mf, "requires", []) or []
                         for name in owned_caps)]
        return owned_caps, consumers

    @staticmethod
    def _manifest_needs_model_reset(manifest) -> bool:
        """清单是否声明模型/能力贡献：决定卸载或加载后要不要释放推理实例。"""
        contributes = getattr(manifest, "contributes", None) or {}
        return bool(contributes.get("models") or contributes.get("capabilities"))

    def _reset_models_after_reload(self):
        """模型插件重载后释放已加载的推理实例，避免继续引用旧类。"""
        try:
            from core.backend.core import release_all_models
            release_all_models()
        except Exception as exc:  # noqa: BLE001
            print(f"[PluginManager] 释放模型实例失败: {exc}")
        try:
            from core.backend.model_runtime import runtime as model_runtime
            model_runtime.release_all()
            model_runtime.trim()
        except Exception:  # noqa: BLE001
            pass

    def _rollback_load(self, plugin_id: str):
        """加载失败时彻底收回本次副作用（贡献点 + 账本 + 模块缓存）。"""
        try:
            from core.plugin_registry import contribution_registry
            if contribution_registry.unregister_owner(plugin_id):
                print(f"[PluginManager] 已回滚插件 {plugin_id} 的贡献点")
        except Exception:  # noqa: BLE001
            pass
        try:
            self.context.run_owner_cleanups(plugin_id)
        except Exception:  # noqa: BLE001
            pass
        self.contributions.pop(plugin_id, None)
        self.manifests.pop(plugin_id, None)
        self.plugins.pop(plugin_id, None)
        self._purge_modules(plugin_id)

    def reload_plugin(self, plugin_id: str) -> dict:
        """热重载插件：级联重载依赖它的插件，并清理模块缓存与模型实例。"""
        pid = (plugin_id or "").strip()
        if not pid:
            return {"status": "error", "message": "缺少 plugin_id"}
        if pid not in self.plugin_meta:
            return {"status": "error", "message": f"未知插件 {pid!r}",
                    "available": self._known_plugin_ids()}
        if pid not in self.plugins:
            return {"status": "error",
                    "message": f"插件 {pid!r} 未加载（可能被禁用或加载失败），无法热重载"}
        if pid in self._reloading:
            return {"status": "error", "message": f"插件 {pid!r} 正在重载中"}

        manifest = self.manifests.get(pid)
        reset_models = self._manifest_needs_model_reset(manifest)

        self._reloading.add(pid)
        try:
            targets: List[str] = [pid] + self.dependents_of(pid, recursive=True)
            unloaded: List[str] = []
            for target in reversed(targets):
                if self.unload_plugin(target, force=True):
                    unloaded.append(target)

            if reset_models:
                self._reset_models_after_reload()

            failed: List[str] = []
            for target in targets:
                self._load_plugin(target)
                if target not in self.plugins:
                    failed.append(target)

            try:
                from core.plugin_registry import contribution_registry as _creg
                if _creg.capability("models") is not None:
                    self.context.capability_changed("models")
            except Exception:  # noqa: BLE001
                pass

            try:
                self.context.publish("plugin_reloaded", {
                    "plugin_id": pid, "plugins": list(targets), "failed": list(failed)})
            except Exception:  # noqa: BLE001
                pass

            handles = self.contributions.get(pid) or []
            ok = pid in self.plugins
            print("[PluginManager] 热重载 %s：卸载 %s，重载 %s%s"
                  % (pid, unloaded, targets, "，失败 %s" % failed if failed else ""))
            return {
                "status": "ok" if ok and not failed else "error",
                "plugin_id": pid,
                "reloaded": list(targets),
                "unloaded": unloaded,
                "failed": failed,
                "loaded": ok,
                "contributions": ["%s:%s" % (getattr(h, "kind", ""), getattr(h, "ident", ""))
                                  for h in handles],
                "message": "" if ok else "重新加载失败，请查看控制台日志",
            }
        finally:
            self._reloading.discard(pid)

    def _ensure_plugin_meta(self, plugin_id: str):
        """按 plugin_dirs 补发现单个插件，返回其 meta（找不到返回 None）。

        discover_plugins() 对配置里为 false 的插件直接跳过，所以「刚在配置界面
        点开开关」的插件此时并不在 plugin_meta 里；即时加载前要先补这一步。
        """
        for index, base_dir in enumerate(self.plugin_dirs):
            folder_path = os.path.join(base_dir, plugin_id)
            meta_path = os.path.join(folder_path, "plugin.json")
            if not os.path.isfile(meta_path):
                continue
            source = self._sources.get(plugin_id) or ("builtin" if index == 0 else "user")
            try:
                with open(meta_path, "r", encoding="utf-8-sig") as f:
                    meta = json.load(f)
            except Exception as exc:  # noqa: BLE001
                print(f"[PluginManager] 读取 {meta_path} 失败: {exc}")
                return None
            meta["_folder_path"] = folder_path
            meta["_source"] = source
            self.plugin_meta[plugin_id] = meta
            self._source[plugin_id] = source
            return meta
        return None

    def load_plugin(self, plugin_id: str) -> dict:
        """立即加载一个已启用的插件（配置界面点开关时调用）。

        与 reload_plugin 的区别：这里只加载、不先卸载，因此也适用于「启用但
        尚未加载」的插件；已加载则幂等返回。依赖未就绪或加载失败时返回 error，
        由调用方决定是否回滚启用状态。
        """
        pid = (plugin_id or "").strip()
        if not pid:
            return {"status": "error", "message": "缺少 plugin_id"}
        if pid in self.plugins:
            return {"status": "ok", "plugin_id": pid, "loaded": True,
                    "message": "插件已加载"}
        if pid not in self.plugin_meta:
            self._ensure_plugin_meta(pid)
        if pid not in self.plugin_meta:
            return {"status": "error", "message": f"未知插件 {pid!r}",
                    "available": self._known_plugin_ids()}
        if pid in self._reloading:
            return {"status": "error", "message": f"插件 {pid!r} 正在重载中"}

        meta = self.plugin_meta.get(pid) or {}
        missing = [dep for dep in meta.get("dependencies", [])
                   if dep not in self.plugins]
        if missing:
            return {"status": "error", "plugin_id": pid, "loaded": False,
                    "missing": missing,
                    "message": "依赖插件未加载：%s" % ", ".join(missing)}

        self._reloading.add(pid)
        try:
            self._load_plugin(pid)
            if pid not in self.plugins:
                return {"status": "error", "plugin_id": pid, "loaded": False,
                        "message": "加载失败，请查看控制台日志"}

            manifest = self.manifests.get(pid)
            if self._manifest_needs_model_reset(manifest):
                self._reset_models_after_reload()

            try:
                from core.plugin_registry import contribution_registry as _creg
                if _creg.capability("models") is not None:
                    self.context.capability_changed("models")
            except Exception:  # noqa: BLE001
                pass

            try:
                self.context.publish("plugin_loaded", {"plugin_id": pid})
            except Exception:  # noqa: BLE001
                pass

            handles = self.contributions.get(pid) or []
            print(f"[PluginManager] 即时加载插件 {pid}：{len(handles)} 个贡献点")
            return {
                "status": "ok",
                "plugin_id": pid,
                "loaded": True,
                "contributions": ["%s:%s" % (getattr(h, "kind", ""), getattr(h, "ident", ""))
                                  for h in handles],
                "message": "",
            }
        finally:
            self._reloading.discard(pid)

    def enable_plugin(self, plugin_id: str):
        """持久化「启用」标记（写 plugins.json）。

        只改配置、不加载：启动时由 load_all 统一加载；运行期立即生效请配合
        load_plugin()（配置界面点开关走的就是这条路径）。
        """
        self.config[plugin_id] = True
        self.save_config()

    def disable_plugin(self, plugin_id: str):
        """持久化「禁用」标记（写 plugins.json）。

        已加载的实例不会立即卸载（下次启动不再加载）；需要立刻停用请调用
        deactivate_plugin()。
        """
        self.config[plugin_id] = False
        self.save_config()

    def deactivate_plugin(self, plugin_id: str, force: bool = False) -> dict:
        """禁用插件并尽量立即卸载（配置界面关闭开关时调用）。

        顺序：先写「禁用」标记，保证即使卸载失败、重启后也不会再加载；再尝试
        卸载已加载实例。若仍有已加载插件依赖它，或清单里声明 requires 它的
        能力，默认不卸载——返回 status="blocked" 与 blockers，由界面询问用户
        是否强制级联。force=True 时先把 blockers 一并停用，再卸载本插件。

        Returns:
            dict: status(ok/blocked/error)、loaded、unloaded、blockers、message。
        """
        pid = (plugin_id or "").strip()
        if not pid:
            return {"status": "error", "message": "缺少 plugin_id"}
        if pid not in self.plugin_meta:
            self._ensure_plugin_meta(pid)
        if pid not in self.plugin_meta and pid not in self.plugins:
            return {"status": "error", "message": f"未知插件 {pid!r}",
                    "available": self._known_plugin_ids()}

        # 先落禁用标记：卸载失败也不影响「重启后不再加载」这一意图。
        self.config[pid] = False
        self.save_config()

        if pid not in self.plugins:
            return {"status": "ok", "plugin_id": pid, "loaded": False,
                    "unloaded": False, "blockers": [],
                    "message": f"已禁用插件 {pid}"}

        dependents = self.dependents_of(pid)
        _owned_caps, consumers = self._capability_consumers(pid)
        blockers = list(dict.fromkeys(list(dependents) + list(consumers)))
        if blockers and not force:
            return {"status": "blocked", "plugin_id": pid, "loaded": True,
                    "unloaded": False, "blockers": blockers,
                    "message": "已禁用插件 %s，但它正被 %s 使用，重启后才会停止加载"
                               % (pid, "、".join(blockers))}

        if force and blockers:
            self._deactivating.add(pid)
            try:
                for dep in blockers:
                    if dep in self._deactivating:
                        continue
                    self.deactivate_plugin(dep, force=True)
            finally:
                self._deactivating.discard(pid)

        manifest = self.manifests.get(pid)
        needs_model_reset = self._manifest_needs_model_reset(manifest)

        ok = self.unload_plugin(pid, force=True)
        if not ok:
            return {"status": "ok", "plugin_id": pid, "loaded": True,
                    "unloaded": False, "blockers": [],
                    "message": f"已禁用插件 {pid}，但运行实例未能卸载，重启后停止加载"}

        # 模型插件卸载后必须释放推理实例：旧类已被 _purge_modules 清出缓存。
        if needs_model_reset:
            self._reset_models_after_reload()
        try:
            self.context.publish("plugin_unloaded", {"plugin_id": pid})
        except Exception:  # noqa: BLE001
            pass
        return {"status": "ok", "plugin_id": pid, "loaded": False,
                "unloaded": True, "blockers": [],
                "message": f"已停用并卸载插件 {pid}"}

    def get_config_cards(self) -> list:
        """插件通过 register_config_card 注册的配置卡片（转发到 PluginContext）。

        配置界面用它在「插件管理」组下渲染卡片页面；注册表在 context 上，
        PluginManager 只做转发，避免界面直接摸 context。
        """
        ctx = getattr(self, 'context', None)
        getter = getattr(ctx, 'get_config_cards', None)
        if not callable(getter):
            return []
        try:
            return list(getter())
        except Exception as exc:  # noqa: BLE001
            print(f"[PluginManager] 读取配置卡片失败: {type(exc).__name__}: {exc}")
            return []

    def get_plugin_list(self) -> List[dict]:
        """获取所有插件的启用状态（供系统配置界面显示）"""
        result = []
        seen: set = set()

        for index, base_dir in enumerate(self.plugin_dirs):
            default_source = "builtin" if index == 0 else "user"
            if not os.path.exists(base_dir):
                continue

            for folder_name in sorted(os.listdir(base_dir)):
                folder_path = os.path.join(base_dir, folder_name)
                if not os.path.isdir(folder_path):
                    continue
                if folder_name.startswith('_') or folder_name.startswith('.'):
                    continue

                meta_path = os.path.join(folder_path, "plugin.json")
                if not os.path.exists(meta_path):
                    continue
                if folder_name in seen:
                    continue
                seen.add(folder_name)

                try:
                    with open(meta_path, 'r', encoding='utf-8-sig') as f:
                        meta = json.load(f)
                    source = self._sources.get(folder_name) or default_source
                    result.append({
                        "id": folder_name,
                        "name": meta.get("name", folder_name),
                        "version": meta.get("version", "?"),
                        "description": meta.get("description", ""),
                        "icon": meta.get("icon", ""),
                        "order": meta.get("order", 99),
                        "enabled": self.config.get(folder_name, True),
                        "loaded": folder_name in self.plugins,
                        "dependencies": meta.get("dependencies", []),
                        "source": source,
                        "path": folder_path,
                        "removable": source == "user",
                    })
                except Exception:
                    pass

        return sorted(result, key=lambda x: x.get("order", 99))

    # ------------------------------------------------------------------
    # 安装 / 卸载 / 导出（plugin.vm 包）
    # ------------------------------------------------------------------
    def _install_base(self) -> str:
        """插件安装根目录：优先独立的用户插件目录，绝不往内置 plugins/ 安装。

        只读安装包（打包态）下回退到 <用户数据根>/plugins，并把该目录追加进
        plugin_dirs，使下次启动仍能发现已安装插件。
        """
        candidates = list(reversed(self.plugin_dirs))
        if len(self.plugin_dirs) > 1:
            # plugin_dirs[0] 是随程序发布的内置目录，不作为用户安装落点。
            candidates = [base for base in candidates
                          if os.path.normcase(os.path.abspath(base)) !=
                          os.path.normcase(os.path.abspath(self.plugin_dirs[0]))]
        for base in candidates:
            try:
                os.makedirs(base, exist_ok=True)
            except OSError:
                continue
            if os.access(base, os.W_OK):
                return base
        extra = os.path.join(userdata_root(), "plugins")
        try:
            os.makedirs(extra, exist_ok=True)
            if extra not in self.plugin_dirs:
                self.plugin_dirs.append(extra)
            return extra
        except OSError as exc:
            print(f"[PluginManager] 无法创建可写插件目录 {extra}: {exc}")
            return self.plugins_dir

    def _legacy_meta_dir(self) -> str:
        """旧版来源标记目录（早期版本为每个插件写一个 <id>.json）。"""
        return os.path.join(settings_dir(), "plugin_meta")

    def _migrate_legacy_meta(self) -> bool:
        """把旧 plugin_meta/<id>.json 并入 plugins.json 的 _sources，并清掉旧目录。"""
        legacy = self._legacy_meta_dir()
        if not os.path.isdir(legacy):
            return False
        try:
            names = sorted(os.listdir(legacy))
        except OSError:
            return False

        migrated = 0
        for name in names:
            if not name.endswith(".json"):
                continue
            path = os.path.join(legacy, name)
            if not os.path.isfile(path):
                continue
            plugin_id = name[:-5]
            try:
                with open(path, "r", encoding="utf-8-sig") as handle:
                    source = str((json.load(handle) or {}).get("source") or "")
            except Exception:  # noqa: BLE001
                continue
            if source and not self._sources.get(plugin_id):
                self._sources[plugin_id] = source
                migrated += 1
            try:
                os.remove(path)
            except OSError:
                continue

        try:
            os.rmdir(legacy)
        except OSError:
            pass
        if migrated:
            self.save_config()
            print(f"[PluginManager] 已把 {migrated} 个插件来源标记并入 {self.config_path}")
        return bool(migrated)

    def _migrate_user_plugins_from_builtin(self) -> bool:
        """把旧版标成 user、但还放在内置 plugins/ 的插件搬到用户插件目录。

        历史版本把用户安装的插件和内置插件放在同一目录，只靠 ``_sources``
        区分。升级后内置目录随程序覆盖，留在那里的用户插件既可能升级时丢失，
        也不能保证只读目录可写。这里只搬来源明确为 ``user`` 且带 plugin.json
        的目录；若用户目录已有同名插件则保留两份并让扫描优先用户目录版本。
        目录搬移失败只记录日志，不阻塞其他插件发现。
        """
        if len(self.plugin_dirs) < 2:
            return False
        builtin_root = os.path.abspath(self.plugin_dirs[0])
        user_root = os.path.abspath(self.plugin_dirs[1])
        if os.path.normcase(builtin_root) == os.path.normcase(user_root):
            return False
        moved = False
        for plugin_id, source in sorted(self._sources.items()):
            if source != "user":
                continue
            if (not plugin_id or os.path.basename(plugin_id) != plugin_id
                    or plugin_id in (".", "..")):
                continue
            source_dir = os.path.join(builtin_root, plugin_id)
            if not os.path.isfile(os.path.join(source_dir, "plugin.json")):
                continue
            target_dir = os.path.join(user_root, plugin_id)
            if os.path.exists(target_dir):
                continue
            try:
                os.makedirs(user_root, exist_ok=True)
                shutil.move(source_dir, target_dir)
                moved = True
                print(f"[PluginManager] 已将旧用户插件 {plugin_id} 从内置目录迁移到 {target_dir}")
            except Exception as exc:  # noqa: BLE001
                print(f"[PluginManager] 迁移旧用户插件 {plugin_id} 失败: {exc}")
        return moved

    def _source_of(self, plugin_id: str, fallback: str = "builtin") -> str:
        return self._sources.get(plugin_id) or self._source.get(plugin_id) or fallback

    def _folder_of(self, plugin_id: str) -> str:
        meta = self.plugin_meta.get(plugin_id) or {}
        return meta.get("_folder_path", "")

    def _install_target(self, plugin_id: str) -> str:
        """安装目标目录：可写插件目录下的 <id>（已存在则原地升级）。"""
        return os.path.join(self._install_base(), plugin_id)

    def install_package(self, package_path: str, enable: bool = True,
                        load: bool = True) -> dict:
        """安装 .vm 插件包：校验 → （旧版备份）→ 解包 → 加载。"""
        from core import plugin_pack
        info = plugin_pack.inspect_package(package_path)
        if not info.get("ok"):
            return {"status": "error",
                    "message": "插件包不合法：%s" % "；".join(info.get("issues") or []),
                    "package": info}
        plugin = info.get("plugin") or {}
        pid = str(plugin.get("id") or "").strip()
        if not pid:
            return {"status": "error", "message": "插件包缺少 plugin.json 的 id", "package": info}
        if not re.match(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*$", pid):
            return {"status": "error", "message": "插件 id 不合法: %r" % pid}
        base = self._install_base()
        if not base:
            return {"status": "error", "message": "没有可写的插件目录，无法安装"}

        source = self._source_of(pid, "")
        if source == "builtin":
            return {"status": "error",
                    "message": "插件 id %r 与内置插件冲突，不能覆盖内置插件（请改 id）" % pid}

        target = self._install_target(pid)
        backup = ""
        staging = target + ".installing"
        try:
            if os.path.isdir(target) and os.listdir(target):
                if pid in self.plugins:
                    self.unload_plugin(pid, force=True)
                backup_root = os.path.join(os.path.dirname(target), ".backup")
                os.makedirs(backup_root, exist_ok=True)
                backup = os.path.join(backup_root, "%s-%s" % (pid, time.strftime("%Y%m%d-%H%M%S")))
                shutil.move(target, backup)
            if os.path.isdir(staging):
                shutil.rmtree(staging, ignore_errors=True)
            plugin_pack.unpack_package(package_path, staging, overwrite=True)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            if os.path.isdir(target):
                shutil.rmtree(target, ignore_errors=True)
            os.replace(staging, target)
        except Exception as exc:  # noqa: BLE001
            shutil.rmtree(staging, ignore_errors=True)
            if backup and not os.path.isdir(target):
                try:
                    shutil.move(backup, target)
                except Exception:  # noqa: BLE001
                    pass
            return {"status": "error", "message": "安装失败: %s" % exc,
                    "package": info, "backup": backup}

        # 刷新元数据与配置
        meta_path = os.path.join(target, plugin_pack.MANIFEST_NAME)
        try:
            with open(meta_path, "r", encoding="utf-8-sig") as handle:
                meta = json.load(handle)
        except Exception as exc:  # noqa: BLE001
            return {"status": "error", "message": "安装后读取 plugin.json 失败: %s" % exc}
        meta["_folder_path"] = target
        meta["_source"] = "user"
        self.plugin_meta[pid] = meta
        self._source[pid] = "user"
        self._sources[pid] = "user"
        self.config[pid] = bool(enable)
        self.save_config()

        loaded = False
        missing: List[str] = []
        requires_restart = False
        if enable and load:
            missing = [dep for dep in (meta.get("dependencies") or [])
                       if dep not in self.plugins]
            if missing:
                requires_restart = True
            else:
                self._purge_modules(pid)
                self._load_plugin(pid)
                loaded = pid in self.plugins
                requires_restart = not loaded
        message = ""
        if missing:
            message = "已安装；缺少依赖 %s，启用后需重启程序" % ", ".join(missing)
        elif enable and not loaded:
            message = "已安装但加载失败，请查看控制台日志"

        print("[PluginManager] 安装插件 %s -> %s%s" % (pid, target, "（已加载）" if loaded else ""))
        return {"status": "ok" if (not enable or loaded) else "warning",
                "plugin_id": pid, "path": target, "backup": backup, "loaded": loaded,
                "enabled": bool(enable), "requires_restart": requires_restart,
                "plugin": plugin, "message": message}

    def uninstall_plugin(self, plugin_id: str, purge: bool = True) -> dict:
        """卸载用户插件：先卸载运行时，再删目录与配置（内置插件拒绝）。"""
        pid = (plugin_id or "").strip()
        if not pid:
            return {"status": "error", "message": "缺少 plugin_id"}
        if pid not in self.plugin_meta and pid not in self.plugins:
            return {"status": "error", "message": "未知插件 %r" % pid,
                    "available": self._known_plugin_ids()}
        source = self._source_of(pid, "")
        if source != "user":
            return {"status": "error",
                    "message": "插件 %r 是内置插件，不能卸载（可以在配置页禁用它）" % pid}
        dependents = self.dependents_of(pid)
        if dependents:
            return {"status": "error",
                    "message": "插件 %s 仍被 %s 依赖，无法卸载" % (pid, ", ".join(dependents))}

        folder = self._folder_of(pid)
        if pid in self.plugins or pid in self.plugin_meta:
            self.unload_plugin(pid, force=True)

        removed = False
        if purge and folder:
            base = os.path.abspath(folder)
            roots = [os.path.abspath(d) for d in self.plugin_dirs] + [os.path.abspath(self._install_base())]
            if any(base.startswith(root + os.sep) for root in roots) and os.path.isdir(base):
                shutil.rmtree(base, ignore_errors=True)
                removed = not os.path.isdir(base)
            else:
                print("[PluginManager] 拒绝删除非用户插件目录: %s" % base)

        self.plugin_meta.pop(pid, None)
        self._source.pop(pid, None)
        self._sources.pop(pid, None)
        self.config.pop(pid, None)
        self.save_config()
        print("[PluginManager] 已卸载插件 %s（目录%s）" % (pid, "已删除" if removed else "保留"))
        return {"status": "ok", "plugin_id": pid, "removed": removed,
                "path": folder, "purged": bool(purge)}

    def export_package(self, plugin_id: str, out_path: str = "") -> dict:
        """把已安装插件打包为 .vm（便于分发给其他机器）。"""
        from core import plugin_pack
        pid = (plugin_id or "").strip()
        folder = self._folder_of(pid)
        if not pid or not folder or not os.path.isdir(folder):
            return {"status": "error", "message": "未知插件 %r" % pid,
                    "available": self._known_plugin_ids()}
        out = out_path.strip() if out_path else os.path.join(os.getcwd(), pid + plugin_pack.PACKAGE_SUFFIX)
        try:
            saved = plugin_pack.pack_plugin(folder, out)
        except plugin_pack.PackageError as exc:
            return {"status": "error", "message": str(exc)}
        info = plugin_pack.inspect_package(saved)
        return {"status": "ok", "plugin_id": pid, "path": saved,
                "files": info.get("files", 0), "plugin": info.get("plugin", {}),
                "checksumVerified": info.get("checksumVerified", False)}

    def inspect_package(self, package_path: str) -> dict:
        """只读检查 .vm 包（不安装），用于安装前确认 id/版本/文件数。"""
        from core import plugin_pack
        info = plugin_pack.inspect_package(package_path)
        return {"status": "ok" if info.get("ok") else "error", "package": info}

    # ------------------------------------------------------------------
    # Agent 工具（scope="agent"）：插件与贡献点体检
    # ------------------------------------------------------------------
    def _known_plugin_ids(self) -> List[str]:
        return sorted(item.get("id", "") for item in self.get_plugin_list() if item.get("id"))

    def _set_enabled(self, plugin_id: str, enabled: bool) -> dict:
        """把启用状态写入 plugins.json（重启后生效，供 enable/disable 共用）。"""
        pid = (plugin_id or "").strip()
        if not pid:
            return {"status": "error", "message": "缺少 plugin_id"}
        known = self._known_plugin_ids()
        if pid not in known:
            return {"status": "error", "message": f"未知插件 {pid!r}", "available": known}
        if enabled:
            self.enable_plugin(pid)
        else:
            self.disable_plugin(pid)
        return {"status": "ok", "plugin_id": pid, "enabled": bool(enabled),
                "loaded": pid in self.plugins, "restart_required": True,
                "note": "启用状态已写入配置，重启程序后生效"}

    @action("plugin.list",
            description="列出全部插件及其状态（id、名称、版本、描述、依赖、是否启用、是否已加载）。",
            category="插件", scope="agent", read_only=True)
    def action_list_plugins(self) -> dict:
        items = self.get_plugin_list()
        return {"count": len(items), "plugins": items}

    @action("plugin.contributions",
            description=("查看贡献点落地情况：不传 kind 返回各类贡献点数量与解析告警；"
                         "传 kind（pages/models/taskTypes/formats/commands/capabilities/services/settings）"
                         "返回该类明细行（owner、贡献点 id、detail）。"),
            category="插件", scope="agent",
            params={"kind": "str：贡献点种类，留空=统计汇总"}, read_only=True)
    def action_list_contributions(self, kind: str = "") -> dict:
        from core.plugin_registry import contribution_registry
        counts = contribution_registry.counts()
        issues = [str(item) for item in contribution_registry.issues()]
        kind = (kind or "").strip()
        if not kind:
            return {"counts": counts, "issues": issues}
        rows = [row for row in contribution_registry.snapshot() if row.get("kind") == kind]
        return {"kind": kind, "count": len(rows), "items": rows,
                "available": sorted(counts), "issues": issues}

    @action("plugin.capabilities",
            description="列出当前已落地的能力契约（能力名、提供者插件、provider 类型）与版本号，用于判断跨插件依赖是否就绪。",
            category="插件", scope="agent", read_only=True)
    def action_list_capabilities(self) -> dict:
        from core.plugin_registry import contribution_registry
        names = contribution_registry.capability_names()
        items = [{"name": name,
                  "owner": contribution_registry.capability_owner(name),
                  "provider": type(contribution_registry.capability(name)).__name__}
                 for name in names]
        return {"count": len(items), "revision": contribution_registry.capability_revision(),
                "capabilities": items}

    @action("plugin.services",
            description="列出已注册的具名服务键（域.名字），可传前缀只看某个域，如 annotation。",
            category="插件", scope="agent",
            params={"prefix": "str：服务键前缀，留空=全部"}, read_only=True)
    def action_list_services(self, prefix: str = "") -> dict:
        keys = self.context.list_services((prefix or "").strip())
        return {"count": len(keys), "services": keys}

    @action("plugin.enable",
            description="启用插件（写入 plugins.json，重启程序后生效）。",
            category="插件", scope="agent",
            params={"plugin_id": "str：插件 id（插件目录名）"})
    def action_enable_plugin(self, plugin_id: str = "") -> dict:
        return self._set_enabled(plugin_id, True)

    @action("plugin.disable",
            description="禁用插件（写入 plugins.json，重启程序后生效）。",
            category="插件", scope="agent",
            params={"plugin_id": "str：插件 id（插件目录名）"})
    def action_disable_plugin(self, plugin_id: str = "") -> dict:
        return self._set_enabled(plugin_id, False)

    @action("plugin.reload",
            description=("热重载一个已加载插件：先卸载（撤销其全部贡献点）再重新加载，"
                         "用于插件开发调试；被其他插件依赖时不会卸载。"),
            category="插件", scope="agent",
            params={"plugin_id": "str：插件 id（插件目录名）"})
    def action_reload_plugin(self, plugin_id: str = "") -> dict:
        return self.reload_plugin(plugin_id)

    @action("plugin.inspect_package",
            description="检查 .vm 插件包（不安装）：返回插件 id/名称/版本、文件数、校验和是否通过、非法原因。",
            category="插件", scope="agent",
            params={"path": "str：.vm 插件包路径"}, read_only=True)
    def action_inspect_package(self, path: str = "") -> dict:
        return self.inspect_package(path)

    @action("plugin.install",
            description=("安装 .vm 插件包到用户插件目录并立即加载（升级会先备份旧版本到 .backup/）。"
                         "与内置插件同 id 会被拒绝。"),
            category="插件", scope="agent",
            params={"path": "str：.vm 插件包路径",
                    "enable": "bool：是否在 plugins.json 中启用，默认 True",
                    "load": "bool：是否立即加载，默认 True"})
    def action_install_plugin(self, path: str = "", enable: bool = True,
                              load: bool = True) -> dict:
        return self.install_package(path, enable=bool(enable), load=bool(load))

    @action("plugin.uninstall",
            description="卸载用户插件（删除其目录与配置项）；内置插件与被其他插件依赖时拒绝。",
            category="插件", scope="agent",
            params={"plugin_id": "str：插件 id（插件目录名）",
                    "purge": "bool：是否删除目录，默认 True"})
    def action_uninstall_plugin(self, plugin_id: str = "", purge: bool = True) -> dict:
        return self.uninstall_plugin(plugin_id, purge=bool(purge))

    @action("plugin.export_package",
            description="把已安装插件打包为 .vm（含 checksums.json），返回包路径与文件数。",
            category="插件", scope="agent",
            params={"plugin_id": "str：插件 id",
                    "path": "str：输出路径，留空=当前目录/<id>.vm"})
    def action_export_package(self, plugin_id: str = "", path: str = "") -> dict:
        return self.export_package(plugin_id, path)
