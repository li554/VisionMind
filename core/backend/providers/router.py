# SPDX-License-Identifier: MIT
"""推理路由（packaging-plan.md P6）

对外暴露与 core.backend.unified_inference.unified_inference 同签名的入口，
auto_annotation_service 仅替换 import 指向（predict_current 本体不改动）。

路由规则（§1「文本 / 示例走远端」）：
- 首启动选择（output/state/first_run.json 的 choices.inference）为
  "cloud" 时：文本模式（texts）与示例模式（support_images）走云端 provider；
- 普通模型模式（仅 model_type）恒走本地；
- 交互式输入（points / bboxes / labels）恒走本地；
- 云端未配置 / 不可达 -> 抛 ProviderError（带错误码），不静默降级，
  与 §7「该模式不可用，给错误码」一致。
- choices 读取失败或为其他值 -> 本地（默认安全）。
"""
from .base import ProviderError  # noqa: F401  便捷再导出
from .remote import RemoteProvider

# 与 core.backend.unified_inference.unified_inference 保持逐参一致
_SHARED_PARAMS = (
    "support_images", "support_infos", "query_images", "texts", "bboxes",
    "points", "labels", "conf", "model_type", "rules", "mode", "verbose",
    "refine", "smooth", "smooth_epsilon", "img_size", "geom_label",
)


def _use_cloud() -> bool:
    """首启动选择是否要求云端推理（读取失败按本地处理）。"""
    try:
        from core.common import first_run
        return (first_run.read_choices() or {}).get("inference") == "cloud"
    except Exception:
        return False


def route_decision(texts=None, support_images=None, bboxes=None,
                   points=None, labels=None) -> str:
    """纯函数路由判定：返回 "local" / "remote"（供单测与日志使用）。"""
    if not _use_cloud():
        return "local"
    if points is not None or bboxes is not None or labels is not None:
        return "local"                      # 交互式输入恒本地
    if texts is not None:
        return "remote"                     # 文本模式
    if support_images:
        return "remote"                     # 示例模式
    return "local"                          # 普通模型模式


def _remote_provider() -> RemoteProvider:
    from core.backend import model_store
    cfg = model_store.cloud_endpoint()
    return RemoteProvider(endpoint=cfg.get("endpoint"), token=cfg.get("token"))


def unified_inference(support_images=None, support_infos=None, query_images=None,
                      texts=None, bboxes=None, points=None, labels=None,
                      conf=0.5, model_type=None, rules=None, mode="reuse",
                      verbose=True, refine=True, smooth=False,
                      smooth_epsilon=0.001, img_size=640, geom_label=None,
                      **kwargs):
    """统一推理路由入口（签名与本地实现一致，返回结构一致）。"""
    if not model_type:
        from core.backend.core import default_model_for
        model_type = default_model_for("example")
    kind = route_decision(texts=texts, support_images=support_images,
                          bboxes=bboxes, points=points, labels=labels)
    if kind == "remote":
        if verbose:
            print("[providers.router] 文本/示例推理 -> 云端 provider")
        provider = _remote_provider()
        return provider.unified_inference(
            support_images=support_images, support_infos=support_infos,
            query_images=query_images, texts=texts, bboxes=bboxes,
            points=points, labels=labels, conf=conf, model_type=model_type,
            rules=rules, mode=mode, verbose=verbose, refine=refine,
            smooth=smooth, smooth_epsilon=smooth_epsilon, img_size=img_size,
            geom_label=geom_label, **kwargs)

    from core.backend.unified_inference import unified_inference as _local
    return _local(
        support_images=support_images, support_infos=support_infos,
        query_images=query_images, texts=texts, bboxes=bboxes, points=points,
        labels=labels, conf=conf, model_type=model_type, rules=rules,
        mode=mode, verbose=verbose, refine=refine, smooth=smooth,
        smooth_epsilon=smooth_epsilon, img_size=img_size, geom_label=geom_label,
        **kwargs)
