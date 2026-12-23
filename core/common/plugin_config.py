# SPDX-License-Identifier: MIT
import json
import os
import threading
from typing import Any, Dict, Optional

from .config_io import atomic_copy_file, atomic_write_json, backup_corrupt_file

# 多个插件实例可能写同一路径：同进程内串行化"读改写整文件"。
_save_lock = threading.Lock()


class PluginConfig:
    """
    插件配置基类，从 config.json 加载配置（包含schema定义和值）

    config.json 格式:
    [
        {"key": "setting_key", "title": "设置名称", "type": "combo|int|bool|string",
         "options": [...], "min": 0, "max": 100, "default": "默认值", "value": "当前值"}
    ]

    可靠性约定：
    - 保存为原子写（同目录临时文件 + fsync + os.replace），写失败/中断不破坏原文件；
    - 加载解析失败时：把原文件备份为 ``<config_path>.corrupt-<timestamp>``、
      原文件保持不动、记录可读错误到 ``last_error``，并停止自动保存（默认拒绝覆盖）；
      首次加载失败时内存 schema 回退到只读模板（值取默认），便于 UI 展示；
    - 修复/确认后可用 ``save(force=True)`` 以内存配置覆盖（覆盖前先备份损坏文件）。

    用法:
        config = PluginConfig("/path/to/plugins/annotation")
        config.get("interactive_model", "<模型 id>")
        config.set("interactive_model", "mobilesam_onnx")
        config.save()
    """

    def __init__(self, plugin_dir: str):
        """
        Args:
            plugin_dir: 插件根目录路径（只读资源根下的插件模板目录）
        """
        from .app_paths import resource_root, settings_dir
        self.plugin_dir = plugin_dir
        template_path = os.path.join(plugin_dir, "config.json")
        self.template_path = template_path
        target_root = settings_dir()
        if target_root == resource_root():
            # 仅当 userdata 与资源根重合（显式配置的旧布局）：读写插件模板路径
            self.config_path = template_path
        else:
            # 默认：模板在只读插件目录，读写走 <用户数据根>/settings/plugins/<id>/config.json
            plugin_id = os.path.basename(os.path.normpath(plugin_dir))
            self.config_path = os.path.join(target_root, "plugins", plugin_id, "config.json")
            if not os.path.exists(self.config_path) and os.path.exists(template_path):
                try:
                    atomic_copy_file(template_path, self.config_path)
                except Exception as e:
                    print(f"[PluginConfig] 初始化用户配置失败，回退模板: {e}")
                    self.config_path = template_path
            elif not os.path.exists(self.config_path):
                os.makedirs(os.path.dirname(self.config_path), exist_ok=True)
        self._data: Dict[str, Any] = {}
        self._schema_data: list = []
        #: 加载是否失败（失败期间默认拒绝自动保存，需 save(force=True) 显式恢复）
        self.load_failed: bool = False
        #: 最近一次加载/保存错误的可读描述（成功加载后清空）
        self.last_error: str = ""
        #: 损坏配置的备份路径（未发生过损坏备份时为空串）
        self.corrupt_backup: str = ""
        self.load()

    @staticmethod
    def _extract_values(schema: list) -> Dict[str, Any]:
        data: Dict[str, Any] = {}
        for item in schema:
            if not isinstance(item, dict):
                continue
            key = item.get('key')
            if key:
                data[key] = item.get('value', item.get('default'))
        return data

    def _load_template_schema(self) -> None:
        """首次加载失败时，内存回退到只读模板 schema（仅当模板不同于损坏的用户文件）。"""
        template = self.template_path
        if os.path.abspath(template) == os.path.abspath(self.config_path):
            return
        try:
            with open(template, 'r', encoding='utf-8-sig') as f:
                loaded = json.load(f)
            if isinstance(loaded, list) and all(isinstance(it, dict) for it in loaded):
                self._schema_data = loaded
                self._data = self._extract_values(loaded)
        except Exception as exc:
            print(f"[PluginConfig] 读取模板 schema 失败（已忽略）: {template}: {exc}")

    def load(self) -> bool:
        """从 config.json 加载配置（包含schema和值）。

        解析失败返回 False：不修改损坏的原文件，先备份为 .corrupt-<timestamp>，
        保留内存中上次成功加载的数据（首次加载则回退只读模板 schema/默认值），
        并通过 ``last_error`` 暴露可读错误。成功返回 True。
        """
        path = self.config_path
        if not os.path.exists(path):
            self._data = {}
            self._schema_data = []
            self.load_failed = False
            self.last_error = ""
            return True
        try:
            with open(path, 'r', encoding='utf-8-sig') as f:
                loaded = json.load(f)
            if not isinstance(loaded, list) or not all(isinstance(it, dict) for it in loaded):
                raise ValueError("config.json 顶层应为对象数组")
        except Exception as exc:
            backup = backup_corrupt_file(path)
            if backup:
                self.corrupt_backup = backup
            self.load_failed = True
            self.last_error = (
                f"读取插件配置失败（原文件已保留，未覆盖）: {path}: {exc}"
                + (f"；损坏副本: {backup}" if backup else "；损坏副本备份失败")
            )
            print(f"[PluginConfig] {self.last_error}")
            # 保留上次成功加载的内存数据；首次加载失败回退只读模板（值取默认）
            if not self._schema_data:
                self._load_template_schema()
            return False
        self._schema_data = loaded
        self._data = self._extract_values(loaded)
        self.load_failed = False
        self.last_error = ""
        return True

    def save(self, force: bool = False) -> bool:
        """保存配置到 config.json（更新value字段）。

        - 原子写：临时文件 + fsync + os.replace；写失败/中断时原文件不变；
        - 加载曾失败时默认拒绝写入并返回 False（避免用空/默认配置覆盖用户数据）；
        - ``force=True`` 时先备份损坏文件再以当前内存值覆盖，成功后解除保护状态；
        - 写盘 I/O 失败时记录 ``last_error`` 并继续抛出异常（与旧行为一致）。
        """
        if self.load_failed and not force:
            previous = self.last_error
            self.last_error = (
                f"插件配置加载失败，已阻止覆盖原文件: {self.config_path}；"
                "请修复或删除损坏文件后重试，或调用 save(force=True) 显式恢复"
                + (f"（上次错误: {previous}）" if previous else "")
            )
            print(f"[PluginConfig] {self.last_error}")
            return False
        # 更新 schema 中的值（内存视图与旧行为一致）
        for item in self._schema_data:
            if isinstance(item, dict):
                key = item.get('key')
                if key and key in self._data:
                    item['value'] = self._data[key]
        payload = []
        for item in self._schema_data:
            if isinstance(item, dict):
                payload.append(dict(item))
            else:
                payload.append(item)
        with _save_lock:
            try:
                if self.load_failed and force:
                    backup = backup_corrupt_file(self.config_path)
                    if backup:
                        self.corrupt_backup = backup
                atomic_write_json(self.config_path, payload, indent=2, ensure_ascii=False)
            except Exception as exc:
                self.last_error = f"保存插件配置失败（原文件未改动）: {self.config_path}: {exc}"
                print(f"[PluginConfig] {self.last_error}")
                raise
        self.load_failed = False
        self.last_error = ""
        return True

    def get(self, key: str, default: Any = None) -> Any:
        """获取配置值"""
        return self._data.get(key, default)

    def set(self, key: str, value: Any):
        """设置配置值（需调用 save() 持久化）"""
        self._data[key] = value

    def update(self, data: Dict[str, Any]):
        """批量更新配置"""
        self._data.update(data)

    def to_dict(self) -> Dict[str, Any]:
        """返回配置的完整字典"""
        return dict(self._data)

    def get_schema(self) -> list:
        """获取配置schema（用于UI生成）"""
        return self._schema_data

    def __contains__(self, key: str) -> bool:
        return key in self._data

    def __getitem__(self, key: str) -> Any:
        return self._data[key]

    def __setitem__(self, key: str, value: Any):
        self._data[key] = value
