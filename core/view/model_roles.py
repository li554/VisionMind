# SPDX-License-Identifier: MIT
"""模型角色 → 设置键的映射（设置页「模型配置」卡片的唯一事实来源）。

以前每个角色要手工在 core/core.json 里写一串键、再在两版设置页里写一遍取键
逻辑，结果就是「新加一个角色不建页、页面只认写死的几个角色」——图像理解模型、
文本标注模型因此长期没法在设置界面里配置。

这里改成：角色来自 core.model_api.list_roles()（含插件通过 modelRoles 贡献的角色），
每个角色一张卡片，卡片里的键由本模块按命名规则推导：

    <role>_model     模型下拉
    <role>_img_size  输入尺寸

老的四组键（interactive/example/refine/plain）名字是历史遗留，用显式映射保留，
保证已有配置与推理代码不用改。
"""

from typing import Any, Dict, Iterable, List, Optional

#: 角色 → 模型键（历史命名，保留兼容）
ROLE_MODEL_KEYS: Dict[str, str] = {
    "interactive": "default_interactive_model",
    "example": "example_model",
    "refine": "refine_method",
    "plain": "plain_model",
}

#: 角色 → 输入尺寸键
ROLE_SIZE_KEYS: Dict[str, str] = {
    "interactive": "default_interactive_img_size",
    "example": "example_img_size",
    "refine": "refine_image_size",
    "plain": "plain_img_size",
}

#: 角色 → 该卡片里的其它参数键（细化模型有 onnx / 速度 / trimap / ROI）
ROLE_EXTRA_KEYS: Dict[str, List[str]] = {
    "refine": ["refine_use_onnx", "refine_fast", "refine_trimap_thickness",
               "refine_use_roi", "refine_roi_margin"],
}

#: 卡片不显示「尺寸」的角色（目前没有，留作扩展点）
ROLE_WITHOUT_SIZE: tuple = ()

DEFAULT_IMG_SIZE = 640
IMG_SIZE_MIN = 64
IMG_SIZE_MAX = 4096


def model_key(role: str) -> str:
    """某角色的模型键：历史角色走显式映射，新角色按 <role>_model 推导。"""
    role = str(role or "").strip()
    if not role:
        return ""
    return ROLE_MODEL_KEYS.get(role) or "%s_model" % role


def size_key(role: str) -> str:
    """某角色的输入尺寸键。"""
    role = str(role or "").strip()
    if not role:
        return ""
    return ROLE_SIZE_KEYS.get(role) or "%s_img_size" % role


def role_for_model_key(key: str) -> str:
    """模型键 → 角色（反查；识别 <role>_model 形式的新角色）。"""
    key = str(key or "").strip()
    if not key:
        return ""
    for role, mapped in ROLE_MODEL_KEYS.items():
        if mapped == key:
            return role
    if key.endswith("_model"):
        return key[: -len("_model")]
    return ""


def role_for_size_key(key: str) -> str:
    """尺寸键 → 角色（反查）。"""
    key = str(key or "").strip()
    if not key:
        return ""
    for role, mapped in ROLE_SIZE_KEYS.items():
        if mapped == key:
            return role
    if key.endswith("_img_size"):
        return key[: -len("_img_size")]
    return ""


def ordered_roles(roles: Optional[Iterable[Any]]) -> List[Any]:
    """交互式 / 示例 / 细化固定在前，其余角色按注册顺序跟在后面。"""
    ordered = list(roles or [])
    head_order = ("interactive", "example", "refine")
    head, tail = [], []
    for spec in ordered:
        role_id = getattr(spec, "id", "") or (spec.get("id", "") if isinstance(spec, dict) else "")
        (head if role_id in head_order else tail).append(spec)
    head.sort(key=lambda s: head_order.index(
        getattr(s, "id", "") or (s.get("id", "") if isinstance(s, dict) else "")))
    return head + tail


def _spec_field(spec: Any, name: str, default: str = "") -> str:
    if isinstance(spec, dict):
        return str(spec.get(name) or default)
    return str(getattr(spec, name, "") or default)


def _choices(role: str) -> List[str]:
    """该角色当前可选的模型 id（延迟导入，避免与 model_choices 循环依赖）。"""
    try:
        from core.view import model_choices
        return list(model_choices.choices_for(role))
    except Exception as exc:  # noqa: BLE001 - 取不到候选不该让设置页打不开
        print("[ModelRoles] 读取角色 %s 的候选失败：%s" % (role, exc))
        return []


def _model_item(existing: Optional[dict], role: str, label: str,
                role_desc: str = "") -> dict:
    """模型下拉条目：已有 schema 条目就复用并补齐，没有就合成。"""
    item = dict(existing or {})
    item.setdefault("key", model_key(role))
    item.setdefault("title", label)
    item["type"] = "combo"
    options = [str(x) for x in (item.get("options") or []) if str(x).strip()]
    if not options:
        options = _choices(role)
    item["options"] = options
    default = str(item.get("default") or "")
    if not default and options:
        default = options[0]
    item["default"] = default
    if not str(item.get("value") or "") and default:
        item["value"] = default
    if not str(item.get("description") or ""):
        text = "选择用于「%s」的模型" % label
        if role_desc:
            text += "：%s" % role_desc
        item["description"] = text
    return item


def _size_item(existing: Optional[dict], role: str, label: str,
               role_desc: str = "") -> dict:
    """输入尺寸条目（整数）。"""
    item = dict(existing or {})
    item.setdefault("key", size_key(role))
    item.setdefault("title", "%s尺寸" % label)
    item["type"] = "int"
    item.setdefault("min", IMG_SIZE_MIN)
    item.setdefault("max", IMG_SIZE_MAX)
    if item.get("default") in (None, ""):
        item["default"] = DEFAULT_IMG_SIZE
    if item.get("value") in (None, ""):
        item["value"] = item["default"]
    if not str(item.get("description") or ""):
        text = "%s：推理时把图片缩放到的边长（%d-%d）" % (label, IMG_SIZE_MIN, IMG_SIZE_MAX)
        if role_desc:
            text += "；%s" % role_desc
        item["description"] = text
    return item


def cards(schema: Optional[Iterable[dict]] = None,
          roles: Optional[Iterable[Any]] = None) -> List[dict]:
    """按角色生成卡片列表：每张卡 = 模型下拉 + 输入尺寸 + 角色专属参数。

    返回 [{"role","label","desc","items":[{...schema 条目..., "section","section_desc"}]}]。
    已有 schema 条目会被复用（不重复定义），缺的按命名规则合成，因此插件新增的
    角色不需要改代码、也不需要改 core.json 就能出现在设置界面里。
    """
    by_key = {}
    for item in (schema or []):
        if isinstance(item, dict) and item.get("key"):
            by_key[str(item["key"])] = item

    result: List[dict] = []
    for spec in ordered_roles(roles):
        role = _spec_field(spec, "id")
        if not role:
            continue
        label = _spec_field(spec, "label") or role
        desc = _spec_field(spec, "description") or "绑定模型与输入尺寸"
        items: List[dict] = [_model_item(by_key.get(model_key(role)), role, label, desc)]
        if role not in ROLE_WITHOUT_SIZE:
            items.append(_size_item(by_key.get(size_key(role)), role, label, desc))
        for key in ROLE_EXTRA_KEYS.get(role, []):
            extra = by_key.get(key)
            if extra is not None:
                items.append(dict(extra))
        for item in items:
            item["section"] = label
            item["section_desc"] = desc
        result.append({"role": role, "label": label, "desc": desc, "items": items})
    return result


def ensure_schema_items(items: Optional[Iterable[dict]], persist: bool = False,
                        synthetic: bool = True) -> List[str]:
    """把合成出来的键登记进 settings schema，避免改值时被降级成文本输入框。

    persist=False（默认）只登记到内存：启动与测试都**不会**改写 core/core.json。
    synthetic=True（默认）把这些键标记为运行时合成键：即使其它设置触发 save()，
    它们也不会被写进配置文件；用户真正改值时 set() 会升格成普通键再落盘。
    """
    from core.common.settings import settings

    known = {str(i.get("key") or "") for i in (settings.get_schema() or []) if isinstance(i, dict)}
    added: List[str] = []
    for item in (items or []):
        if not isinstance(item, dict):
            continue
        key = str(item.get("key") or "")
        if not key or key in known:
            continue
        clean = {k: v for k, v in item.items() if k not in ("section", "section_desc")}
        settings.ensure_schema_item(clean, persist=persist, synthetic=synthetic)
        known.add(key)
        added.append(key)
    return added


def drop_role_settings(role: str, persist: bool = True) -> List[str]:
    """角色被卸载时清掉它的派生设置键（模型 + 尺寸）。

    键由本模块按命名规则合成、再由 save() 补登进 schema，角色消失后不会
    自动清理；不删就会在 core.json 里长期留下 <role>_model 这类字符串条目。
    内置四个角色的键有真实消费方，这里只处理插件注册的角色（调用方判断）。
    """
    from core.common.settings import settings

    role_id = str(role or "").strip()
    if not role_id:
        return []
    removed = settings.drop_keys([model_key(role_id), size_key(role_id)], persist=persist)
    if removed:
        print(f"[ModelRoles] 已移除角色 {role_id} 的设置项: {removed}")
    return removed
