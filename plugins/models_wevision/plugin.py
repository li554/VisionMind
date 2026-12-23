# SPDX-License-Identifier: MIT
"""WeViSion 插件入口。

演示四件事：

1. 模型在清单里声明 capabilities / adapter（见 plugin.json），注册即被消费点识别；
2. 插件自己注册消费点：promptgen（图生提示词）+ 计数 / OCR / 抠图（见 consumers.py，
   都按模型能力 availability 显示，不与某个模型绑定）；
3. 插件往标注界面注入生命周期 hook（本插件不注册界面动作与菜单项）；
4. 推理能力走统一模型接口（模型类型 + 能力 + 消费点）：WeViSion 只是一个模型类型，
   不提供专属 Agent 动作，也不往标注界面扩展菜单塞菜单项。

所有注册都做了幂等处理：on_load 被重复调用不会产生重复项，
on_unload 会显式按 owner 清理（PluginManager 之后还会统一再清一遍，安全）。
"""

from core.plugin_manager import IPlugin
from core.model_api import get_adapter

from plugins.models_wevision.consumers import (
    ANNOTATION_CONSUMERS,
    ANNOTATION_HOOKS,
    OWNER,
    register_wevision_consumers,
)

MODEL_ID = "wevision"

_HOOK_REGISTERED = False


# ---------------------------------------------------------------------- 消费点
def _promptgen(payload):
    """消费点 promptgen 的执行体：把模型能力转成提示词。

    模型选择顺序：调用方显式指定 → 设置页「图像理解模型」（understand_model）
    → 本插件的示范模型。这样用户在设置里换理解模型就能生效，而不用改代码。
    """
    model_id = str(payload.get("model_id") or "").strip()
    if not model_id:
        try:
            from core.common.settings import settings
            model_id = str(settings.get("understand_model", "") or "").strip()
        except Exception:  # noqa: BLE001 - 设置读不到时用示范模型
            model_id = ""
    model_id = model_id or MODEL_ID
    adapter = get_adapter(model_id)
    if adapter is None or not hasattr(adapter, "prompt_from_image"):
        return {"status": "error", "message": "当前模型不支持图生提示词（缺少适配器）"}
    if hasattr(adapter, "available") and not adapter.available():
        return {"status": "error", "message": "模型 %s 尚未就绪（缺少权重）" % model_id}
    image = payload.get("image")
    prompts = adapter.prompt_from_image(image) if image is not None else []
    return {"status": "success", "prompts": list(prompts or [])}


# ---------------------------------------------------------------------- 生命周期 hook
def _on_annotation_finished(payload):
    # 示范 hook：真实插件可以在这里做复核、上传或质量统计。
    print("[WeViSion] annotation_finished: %s" % (payload.get("mode"),))


# ---------------------------------------------------------------------- 幂等辅助
def _ensure_promptgen_consumer(ctx):
    """幂等贡献 promptgen 消费点（同 owner 覆盖、他人占用跳过）。"""
    from core.extension_points import extension_points as _points

    existing = _points.item(ANNOTATION_CONSUMERS, "promptgen")
    if existing is not None and existing.owner != OWNER:
        print("[WeViSion] 消费点 promptgen 已被 %s 占用，跳过" % existing.owner)
        return False
    try:
        return bool(
            ctx.contribute(
                ANNOTATION_CONSUMERS,
                "promptgen",
                {
                    "label": "看图生成提示词",
                    "executor": _promptgen,
                    "scope": "current",
                    "required_capability": "prompt_gen",
                    "description": "由具备 prompt_gen 能力的模型生成提示词（WeViSion 示范）",
                    "task_types": None,
                },
                order=40,
            )
        )
    except Exception as exc:  # noqa: BLE001
        print("[WeViSion] 贡献消费点 promptgen 失败: %r" % (exc,))
        return False


def _ensure_hook(ctx):
    global _HOOK_REGISTERED
    if _HOOK_REGISTERED:
        return
    try:
        _HOOK_REGISTERED = bool(
            ctx.contribute(
                ANNOTATION_HOOKS,
                "wevision_annotation_finished",
                _on_annotation_finished,
                order=100,
                meta={"event": "annotation_finished"},
            )
        )
    except Exception as exc:  # noqa: BLE001
        print("[WeViSion] 贡献 hook 失败: %r" % (exc,))
        _HOOK_REGISTERED = False


class WeViSionPlugin(IPlugin):
    @staticmethod
    def plugin_id() -> str:
        return OWNER

    @staticmethod
    def plugin_name() -> str:
        return "WeViSion 多任务模型（示范）"

    @staticmethod
    def plugin_icon() -> str:
        return "ROBOT"

    def on_load(self, ctx):
        # 1) 既有能力：图生提示词消费点 + 生命周期 hook（不注册动作与菜单项）
        _ensure_promptgen_consumer(ctx)
        _ensure_hook(ctx)

        # 2) 新增：计数 / OCR / 抠图三个消费点（幂等，见 consumers.py）
        try:
            report = register_wevision_consumers(ctx, MODEL_ID)
            if report.get("registered"):
                print("[WeViSion] 已注册消费点：%s" % ", ".join(report["registered"]))
        except Exception as exc:  # noqa: BLE001 - on_load 抛异常会让插件加载失败
            print("[WeViSion] 注册消费点失败: %r" % (exc,))

    def on_unload(self, ctx):
        """只重置本地状态：贡献的消费点/hook 由宿主按 owner 统一回收。

        宿主在 on_unload 之后必然执行 extension_points.unregister_owner(plugin_id)，
        插件不必知道自己的东西被记在哪个扩展点上——这正是贡献点协议的意义。
        """
        global _HOOK_REGISTERED
        _HOOK_REGISTERED = False
