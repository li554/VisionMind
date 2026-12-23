# SPDX-License-Identifier: MIT
import os
import json
import sys
import threading
import warnings
import multiprocessing
from PySide6.QtCore import QObject, Signal
from .config import Config

def is_main_process():
    """Checks if the current process is the main GUI process."""
    return multiprocessing.current_process().name == 'MainProcess'

if not is_main_process():
    sys.stdout = open(os.devnull, 'w')
    sys.stderr = open(os.devnull, 'w')


# 会话/运行时状态前缀：这些键**不落盘**。
#
# 原因（审计 D30）：`core/core.json` 是**受版本控制**的配置文件，而 `set()` 会整文件
# 重写它。把"上次看到第几张图""上次打开的目录"这类纯运行时状态写进去，有两个后果：
#   1. 每次切图都触发一次整文件落盘（切图是热路径）；
#   2. 该文件永久 dirty —— 会话状态混进受版本控制的配置，git diff 全是噪声，还可能被误提交。
# 用户选择的模型路径等属于跨会话有意保留的用户选择，因此不在前缀列表内。
SESSION_KEY_PREFIXES = ("last_idx_", "last_opened_dir")

# 配置文件保存的串行化锁：`settings.set()` 可能从多个线程调用，而保存是
# "读改写整文件" —— 没有这把锁时并发保存会互相覆盖（审计 D30 第二层）。
_save_lock = threading.Lock()


class CoreSettingsManager(QObject):
    """
    核心配置管理器，从 core/core.json 加载配置。
    支持新的 schema 格式（数组）和旧的 key-value 格式。
    """
    settings_changed = Signal(str, object)

    def __init__(self, filename="core/core.json"):
        super().__init__()
        from .app_paths import user_config_path
        # 打包态：模板（只读资源根）+ 用户目录副本（可写）。开发态两者相同，行为不变。
        self.filepath = user_config_path(filename)
        self._schema_data: list = []
        self._data: dict = {}
        # 运行时合成键（插件角色 <role>_model / <role>_img_size）：
        # 只在内存 schema 里登记，save() 时不落盘，避免污染受版本控制的 core.json；
        # 用户真正改值时 set() 会把它升格成普通键并持久化。
        self._synthetic_keys: set = set()
        #: 加载是否失败（失败期间默认拒绝自动保存，需 save(force=True) 显式恢复）
        self.load_failed: bool = False
        #: 最近一次加载/保存错误的可读描述（成功加载/保存后清空）
        self.last_error: str = ""
        #: 损坏配置的备份路径（未发生过损坏备份时为空串）
        self.corrupt_backup: str = ""
        self.load()

    @staticmethod
    def is_session_key(key) -> bool:
        """该键是否是"只在本次运行内有效"的运行时状态（不落盘，审计 D30）。"""
        return isinstance(key, str) and key.startswith(SESSION_KEY_PREFIXES)

    def load(self) -> bool:
        """从 core.json 加载配置（支持新旧格式）。

        解析/编码/结构错误时返回 False：先备份损坏文件为 ``.corrupt-<timestamp>``，
        原文件保持不动，不覆盖内存中上次成功加载的数据；`load_failed=True` 期间
        save() 默认拒绝写入（需显式 save(force=True)），并通过 ``last_error``
        给出可读错误。成功（含文件不存在）返回 True。
        """
        from .config_io import backup_corrupt_file
        self.last_error = ""
        if not os.path.exists(self.filepath):
            self.load_failed = False
            if is_main_process():
                print(f"[CoreSettingsManager] No settings file found at {self.filepath}, using defaults")
            return True
        try:
            with open(self.filepath, 'r', encoding='utf-8-sig') as f:
                loaded = json.load(f)
            if isinstance(loaded, list):
                # 新格式：schema 数组
                for item in loaded:
                    if not isinstance(item, dict):
                        raise ValueError("schema 数组条目必须为 JSON 对象")
                schema = loaded
                data = {}
                for item in schema:
                    key = item.get('key')
                    if key:
                        data[key] = item.get('value', item.get('default'))
            elif isinstance(loaded, dict):
                # 旧格式：简单 key-value
                schema = self._convert_old_to_schema(loaded)
                data = dict(loaded)
            else:
                raise ValueError("顶层应为 JSON 数组或对象")
        except Exception as e:
            backup = backup_corrupt_file(self.filepath)
            if backup:
                self.corrupt_backup = backup
            self.load_failed = True
            self.last_error = (
                f"读取设置失败（原文件已保留，未覆盖，自动保存已暂停）: {self.filepath}: {e}"
                + (f"；损坏副本: {backup}" if backup else "；损坏副本备份失败")
            )
            if is_main_process():
                print(f"[CoreSettingsManager] {self.last_error}")
            if self.DEBUG:
                raise
            return False
        self._schema_data = schema
        self._data = data
        self.load_failed = False
        if is_main_process():
            print(f"[CoreSettingsManager] Loaded settings from {self.filepath}")
            # 诊断：schema 元数据大面积丢失（只剩纯值条目）时给出明确提示。
            # 这种情况下设置界面只能降级显示（曾导致启动时 KeyError: 'title'），
            # 文件可用 `git checkout core/core.json` 恢复元数据。
            titled = sum(1 for it in self._schema_data
                         if isinstance(it, dict) and it.get('title'))
            untitled = sum(1 for it in self._schema_data if isinstance(it, dict)) - titled
            if untitled > 0 and untitled > titled:
                print("[CoreSettingsManager] !! core.json 的 schema 元数据疑似丢失"
                      "（%d/%d 条目没有 title）：设置界面将降级显示，"
                      "建议用 git checkout core/core.json 恢复"
                      % (untitled, len(self._schema_data)))
        return True

    def _convert_old_to_schema(self, old_data: dict) -> list:
        """将旧格式转换为新 schema 格式（兼容用）"""
        schema = []
        for key, value in old_data.items():
            if isinstance(value, (dict, list)):
                continue  # 跳过复杂对象
            item = {"key": key, "title": key, "type": "string", "default": value, "value": value}
            schema.append(item)
        return schema

    def save(self, force: bool = False) -> bool:
        """保存配置到 core.json

        **会话态键一律跳过**（审计 D30）：它们只存在于内存里的 `_data`，因此"上次看到
        第几张图"这类状态仍然可用，但不会污染受版本控制的配置文件，也不会让每次切图都
        落一次盘。若这些键此前已经被写进文件，这里会顺带把它们清理掉。

        原子写（临时文件 + fsync + os.replace）。加载曾失败时默认拒绝写入并返回
        False（避免用缺省/空配置覆盖用户数据）；``force=True`` 先备份损坏文件再以
        当前内存值覆盖。写盘失败时原文件不变、记录 ``last_error`` 并返回 False
        （DEBUG 下抛出）。
        """
        from .config_io import backup_corrupt_file
        if self.load_failed and not force:
            self.last_error = (
                f"设置加载失败，已阻止覆盖原文件: {self.filepath}；请修复或删除损坏文件后重试，"
                "或调用 save(force=True) 显式恢复"
                + (f"（损坏副本: {self.corrupt_backup}）" if self.corrupt_backup else "")
            )
            if is_main_process():
                print(f"[CoreSettingsManager] {self.last_error}")
            if self.DEBUG:
                raise RuntimeError(self.last_error)
            return False
        for item in self._schema_data:
            key = item.get('key')
            if key and key in self._data:
                item['value'] = self._data[key]
        # 动态键（不在 schema 里的）也持久化，但排除会话态键。
        # 必须补上 title/type：设置界面按 `item['title']` 渲染分组项，纯 {"key","value"}
        # 条目会让 ConfigInterface 启动即 KeyError: 'title'（core.json 一旦丢了 schema
        # 元数据，每次启动都会崩在设置界面上）。
        schema_keys = {item.get('key') for item in self._schema_data}
        for key, value in self._data.items():
            if key not in schema_keys and not self.is_session_key(key):
                self._schema_data.append({
                    "key": key,
                    "title": key,
                    # dict/list 值不是可编辑控件，标记 hidden 避免渲染出错误控件
                    "type": "hidden" if isinstance(value, (dict, list)) else "string",
                    "value": value,
                })
        # 清理历史遗留：旧版本可能已把会话态键写进文件
        before = len(self._schema_data)
        self._schema_data = [item for item in self._schema_data
                             if not self.is_session_key(item.get('key'))]
        if len(self._schema_data) != before and is_main_process():
            print("[CoreSettingsManager] 已从配置文件中移除 %d 个会话态键（D30）"
                  % (before - len(self._schema_data)))
        # 运行时合成键不落盘：它们由注册表/角色动态合成，只属于内存 schema。
        payload = []
        for item in self._schema_data:
            if not isinstance(item, dict):
                payload.append(item)
                continue
            if item.get("key") in self._synthetic_keys:
                continue
            payload.append({k: v for k, v in item.items() if not str(k).startswith("_")})
        try:
            os.makedirs(os.path.dirname(os.path.abspath(self.filepath)), exist_ok=True)
            # 原子写 + 串行化：core.json 是**跨线程共享**的配置文件
            # （工作线程里也有 settings.set 调用，例如模型训练路径），
            # 原先直接 open("w") 既不原子也不互斥 —— 并发保存会互相截断/交错。
            from core.common.atomic_io import atomic_write_text
            with _save_lock:
                if self.load_failed and force:
                    backup = backup_corrupt_file(self.filepath)
                    if backup:
                        self.corrupt_backup = backup
                atomic_write_text(self.filepath, json.dumps(
                    payload, indent=2, ensure_ascii=False), fsync=True)
            self.load_failed = False
            self.last_error = ""
            if is_main_process():
                print(f"[CoreSettingsManager] Saved settings to {self.filepath}")
            return True
        except Exception as e:
            self.last_error = f"保存设置失败（原文件未改动）: {self.filepath}: {e}"
            if self.DEBUG:
                raise
            if is_main_process():
                print(f"[CoreSettingsManager] {self.last_error}")
            return False

    def get(self, key, default=None):
        """获取配置值，自动转换 '打开'/'关闭' 为布尔值"""
        value = self._data.get(key, default)
        # 兼容：将 '打开'/'关闭' 转换为 True/False
        if value == '打开':
            return True
        elif value == '关闭':
            return False
        return value

    def set(self, key, value):
        """设置配置值并自动保存，自动转换布尔值为 '打开'/'关闭'

        会话态键（见 `SESSION_KEY_PREFIXES`）只更新内存，**不落盘**；想显式表达
        "这是本次运行内的状态"请直接用 `set_session()`。
        """
        # 兼容：将 True/False 转换为 '打开'/'关闭'
        if isinstance(value, bool):
            value = '打开' if value else '关闭'
        if self._data.get(key) != value:
            # 用户显式改值：合成键升格为普通键，允许落盘（否则改完就丢）
            self._synthetic_keys.discard(key)
            self._data[key] = value
            if self.is_session_key(key):
                # 会话态：不落盘（切图热路径每次都会调用到这里）
                self.settings_changed.emit(key, value)
                return
            self.save()
            self.settings_changed.emit(key, value)

    def set_session(self, key, value):
        """写入**只在本次运行内有效**的状态（不落盘）。

        用于"上次看到第几张图/上次打开的目录"这类每次切图都会变的状态：既保留
        跨切图的行为，又不改写受版本控制的 `core/core.json`（审计 D30）。
        """
        if isinstance(value, bool):
            value = '打开' if value else '关闭'
        if self._data.get(key) != value:
            self._data[key] = value
            self.settings_changed.emit(key, value)

    def get_session(self, key, default=None):
        """读取会话态（内存优先，兼容旧版本已落盘的值）。"""
        return self.get(key, default)

    def get_schema(self) -> list:
        """获取配置 schema（用于 UI 生成）"""
        return self._schema_data

    def set_schema_item(self, key, field, value):
        """修改 schema 中某个字段（如 description）"""
        for item in self._schema_data:
            if item.get('key') == key:
                item[field] = value
                break

    def ensure_schema_item(self, item: dict, persist: bool = False,
                           synthetic: bool = False) -> dict:
        """登记一条 schema 条目（设置页「动态角色卡片」用）。

        为什么需要：save() 遇到「不在 schema 里的动态键」会补一条
        ``{"title": key, "type": "string"}``（见本文件 save 的说明）。插件新增的
        模型角色（如 understand_model）一旦被用户改值，就会从下拉框退化成
        文本输入框。先调本方法把完整元数据登记进 schema，写值时就不会再降级。

        默认 persist=False：只登记到内存，启动与测试都不会改写 core/core.json。
        synthetic=True 表示这是运行时合成的键（如插件角色派生键）：它连 save()
        也不会被写入文件，只有用户真正改值时才升格成普通键随文件落盘。
        """
        if not isinstance(item, dict):
            return {}
        key = str(item.get("key") or "").strip()
        if not key:
            return {}
        fields = ("title", "type", "options", "min", "max", "default", "description")
        for existing in self._schema_data:
            if str(existing.get("key") or "") == key:
                for field in fields:
                    if field in item and field not in existing:
                        existing[field] = item[field]
                return existing
        entry = dict(item)
        entry["key"] = key
        if entry.get("value") is None:
            entry["value"] = entry.get("default", "")
        self._schema_data.append(entry)
        if synthetic:
            entry["_synthetic"] = True
            self._synthetic_keys.add(key)
        if persist:
            self.save()
        return entry

    def drop_keys(self, keys, persist: bool = True) -> list:
        """删除若干设置键（数据与 schema 条目各删一份），返回真正删掉的键。

        用于插件卸载后清理该插件注册的模型角色派生键（<role>_model /
        <role>_img_size）：这些键由 model_roles 动态合成、由 save() 补登到
        schema，角色消失后仍会以 type=string 的形式长期留在 core.json 里，
        界面重启后还会冒出一个字符串输入框。
        """
        wanted = [str(k) for k in (keys or []) if str(k or "").strip()]
        if not wanted:
            return []
        removed = []
        for key in wanted:
            hit = False
            if key in self._data:
                self._data.pop(key, None)
                hit = True
            keep = []
            for item in self._schema_data:
                if str(item.get("key") or "") == key:
                    hit = True
                    continue
                keep.append(item)
            if len(keep) != len(self._schema_data):
                self._schema_data = keep
            if hit:
                self._synthetic_keys.discard(key)
                removed.append(key)
                try:
                    self.settings_changed.emit(key, None)
                except Exception:  # noqa: BLE001
                    pass
        if removed and persist:
            self.save()
        return removed

    @property
    def DEBUG(self):
        debug_setting = self._data.get('debug', None)
        if debug_setting is not None:
            return bool(debug_setting)
        return Config.DEBUG

    def set_debug(self, enabled: bool):
        self.set('debug', enabled)


SettingsManager = CoreSettingsManager
settings = CoreSettingsManager()
