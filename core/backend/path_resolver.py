# SPDX-License-Identifier: MIT
"""模型路径解析器 - 从 core.json 读取模型路径配置，替代 config.py"""
import json
import os
from typing import Optional, Dict, Any

# 资源根：相对路径（weights/xxx 等）基于资源根解析；配置文件走 app_paths（打包态落 userdata）
from core.common.app_paths import resource_root, user_config_path


def _config_path() -> str:
    """core.json 路径（惰性求值，确保 --userdata 初始化后再解析）。"""
    return user_config_path(os.path.join("core", "core.json"))

# 缓存
_data: Dict[str, Any] = {}
_loaded = False


def _load_config():
    """加载 core.json 中的 model_paths 配置"""
    global _data, _loaded
    if _loaded:
        return
    _loaded = True
    _CONFIG_PATH = _config_path()
    if not os.path.exists(_CONFIG_PATH):
        print(f"[path_resolver] 配置文件不存在: {_CONFIG_PATH}")
        return
    try:
        with open(_CONFIG_PATH, 'r', encoding='utf-8-sig') as f:
            full_data = json.load(f)
        # core.json 支持两种格式：
        # 1. 扁平数组 [{key, value}, ...]（model_paths 段落）
        # 2. 嵌套对象 {model_paths: {files: {...}}}
        if isinstance(full_data, list):
            # 扁平数组格式：转为 {files: {key: value, ...}}
            files = {}
            for item in full_data:
                if isinstance(item, dict) and "key" in item:
                    files[item["key"]] = item.get("value", item.get("default", ""))
            _data = {"files": files}
        else:
            _data = full_data.get("model_paths", {})
        # 用户设置覆盖文件（~/.vm-settings.json）优先于只读模板 core.json。
        # 尤其是 custom_models 实例表/模型路径，运行期间只写用户文件。
        from core.common.app_paths import user_settings_path
        user_path = user_settings_path()
        if os.path.normcase(os.path.abspath(user_path)) != os.path.normcase(os.path.abspath(_CONFIG_PATH)):
            if os.path.isfile(user_path):
                try:
                    with open(user_path, "r", encoding="utf-8-sig") as uf:
                        user_loaded = json.load(uf)
                    entries = []
                    if isinstance(user_loaded, list):
                        entries = [it for it in user_loaded
                                   if isinstance(it, dict) and it.get("key")]
                    elif isinstance(user_loaded, dict):
                        entries = [{"key": k, "value": v}
                                   for k, v in user_loaded.items()]
                    files = _data.setdefault("files", {})
                    for item in entries:
                        files[item["key"]] = item.get("value", item.get("default"))
                except Exception as exc:
                    print(f"[path_resolver] 加载用户设置失败: {exc}")
    except Exception as e:
        print(f"[path_resolver] 加载配置失败: {e}")


def _resolve_path(relative_or_absolute: str) -> str:
    """将路径解析为绝对路径。相对路径基于资源根目录（打包态为 <install>\\app）。"""
    if not relative_or_absolute:
        return ""
    if os.path.isabs(relative_or_absolute):
        return relative_or_absolute
    return os.path.join(resource_root(), relative_or_absolute)


def _ensure_dir(path: str):
    """确保目录存在"""
    if path:
        dir_path = path if os.path.isdir(path) or path.endswith('/') or path.endswith('\\') else os.path.dirname(path)
        if dir_path:
            os.makedirs(dir_path, exist_ok=True)


def get_path(key: str) -> str:
    """获取模型文件路径（绝对路径）"""
    _load_config()
    files = _data.get("files", {})
    relative = files.get(key, "")
    return _resolve_path(relative)


def get_dir(key: str) -> str:
    """获取模型目录路径（绝对路径），并确保目录存在"""
    _load_config()
    # 优先从 dirs 子对象取，其次从 files 取（扁平数组格式兼容）
    dirs = _data.get("dirs", {})
    relative = dirs.get(key, "")
    if not relative:
        files = _data.get("files", {})
        relative = files.get(key, "")
    abs_path = _resolve_path(relative)
    _ensure_dir(abs_path)
    return abs_path


def get_url(filename: str) -> Optional[str]:
    """获取模型文件下载 URL"""
    _load_config()
    urls = _data.get("download_urls", {})
    if not urls:
        # 扁平数组格式兼容：download_urls 可能存在 files 中
        files = _data.get("files", {})
        dl = files.get("download_urls", {})
        if isinstance(dl, dict):
            return dl.get(filename)
    return urls.get(filename)


def get_weights_dir() -> str:
    """获取权重根目录（绝对路径）"""
    # 打包/部署可通过 VISIONMIND_WEIGHTS_DIR 重定向权重目录
    _override = os.environ.get("VISIONMIND_WEIGHTS_DIR")
    if _override:
        os.makedirs(_override, exist_ok=True)
        return _override
    _load_config()
    # 优先从顶层取，其次从 files 取
    relative = _data.get("weights_dir", "")
    if not relative:
        files = _data.get("files", {})
        relative = files.get("weights_dir", "weights")
    abs_path = _resolve_path(relative)
    _ensure_dir(abs_path)
    return abs_path


def get_custom_models_value() -> dict:
    """读取 core.json 中 custom_models 的原始值（dict）。

    新格式为 {"instances": [...]}，旧格式按角色分组（{"interactive": [...]}）。
    两种都原样返回，由调用方决定如何迁移。
    """
    _load_config()
    value = _data.get("custom_models")
    if not isinstance(value, dict):
        files = _data.get("files", {})
        value = files.get("custom_models")
    return value if isinstance(value, dict) else {}


def save_custom_models_value(value: dict) -> None:
    """把 custom_models 的完整值写入用户设置覆盖文件（绝不改写 core.json）。"""
    _load_config()
    from core.common.settings import settings
    settings.last_error = ""
    settings.set("custom_models", value)
    if settings.last_error:
        raise RuntimeError(settings.last_error or "保存用户设置失败")
    files = _data.setdefault("files", {})
    files["custom_models"] = value
    _data["custom_models"] = value


def get_custom_models(role: str = "interactive") -> list:
    """获取某角色下的自定义模型实例（兼容旧签名，数据源已改为实例表）。"""
    try:
        from core.backend.model_instances import instance_store
        out = []
        for rec in instance_store.by_role(role):
            item = dict(rec)
            item["category"] = rec.get("type", "")
            out.append(item)
        return out
    except Exception:  # noqa: BLE001
        return []


def _get_custom_models_legacy(role: str = "interactive") -> list:
    """旧实现（按角色分组的 custom_models 键），仅供迁移排查。"""
    _load_config()
    custom = _data.get("custom_models", {})
    if not custom:
        # 扁平数组格式兼容
        files = _data.get("files", {})
        cm = files.get("custom_models", {})
        if isinstance(cm, dict):
            return cm.get(role, [])
    return custom.get(role, [])


def save_custom_models(role, models):
    """已废弃：自定义模型统一由 instance_store 管理，保留空实现兼容旧调用点。"""
    print("[CustomModel] save_custom_models 已废弃，请改用 instance_store.add/remove")
    return None


def _save_custom_models_legacy(role, models):
    """旧实现：保存按角色分组的列表（仅迁移期保留，勿调用）。"""
    _load_config()
    _CONFIG_PATH = _config_path()
    try:
        with open(_CONFIG_PATH, 'r', encoding='utf-8-sig') as f:
            full_data = json.load(f)
    except Exception:
        full_data = {}

    if isinstance(full_data, list):
        # schema 数组格式：不转 dict、不丢元数据，仅更新 key='custom_models' 的条目
        item = None
        for it in full_data:
            if isinstance(it, dict) and it.get("key") == "custom_models":
                item = it
                break
        if item is None:
            item = {"key": "custom_models", "title": "自定义模型", "type": "object",
                    "value": {"interactive": [], "auto": [], "plain": [], "refine": []}}
            full_data.append(item)
        cm = item.setdefault("value", {})
        if not isinstance(cm, dict):
            cm = {"interactive": [], "auto": [], "plain": [], "refine": []}
            item["value"] = cm
        for r in ("interactive", "auto", "plain", "refine"):
            cm.setdefault(r, [])
        cm[role] = models
        # 同步内存缓存（files 路径供 get_custom_models 读取）
        files = _data.setdefault("files", {})
        files["custom_models"] = cm
        _data["custom_models"] = cm
    else:
        # dict（旧格式）：保持 model_paths 结构
        if "model_paths" not in full_data:
            full_data["model_paths"] = {}
        if "custom_models" not in full_data["model_paths"]:
            full_data["model_paths"]["custom_models"] = {"interactive": [], "auto": [], "plain": [], "refine": []}
        full_data["model_paths"]["custom_models"][role] = models
        _data["custom_models"] = full_data["model_paths"]["custom_models"]

    with open(_CONFIG_PATH, 'w', encoding='utf-8') as f:
        json.dump(full_data, f, indent=4, ensure_ascii=False)


def get_all_download_urls() -> Dict[str, str]:
    """获取所有下载 URL 映射"""
    _load_config()
    urls = _data.get("download_urls", {})
    if not urls:
        # 扁平数组格式兼容
        files = _data.get("files", {})
        dl = files.get("download_urls", {})
        if isinstance(dl, dict):
            return dl
    return urls
