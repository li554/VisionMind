# SPDX-License-Identifier: MIT
"""标注格式注册表：插件在 `plugin.json` 的 `contributes.formats` 里声明后登记于此。

- 注册表只做登记与查询，不内置任何具体格式；格式实现属于插件；
- `priority` 取清单值，缺省 500，按 (priority, 注册顺序) 排序决定探测先后；
- 格式的元数据（导出目录、目录别名、格式别名、是否通用、优先任务、加载参数）
  也在这里登记，`export_dispatcher` 只查注册表，不再自带对照表。
"""
from typing import Any, Dict, List, Optional


def _norm(value) -> str:
    return str(value or "").strip().lower()


class _FormatEntry:
    __slots__ = ("handler", "priority", "seq", "owner", "format_id", "extensions",
                 "subdir", "subdir_aliases", "aliases", "universal",
                 "preferred_task", "load_kwargs", "patterns", "ui_order")

    def __init__(self, handler, priority, seq, owner, format_id, extensions,
                 subdir="", subdir_aliases=None, aliases=None, universal=False,
                 preferred_task=None, load_kwargs=None, patterns=None, ui_order=0):
        self.handler = handler
        self.priority = priority
        self.seq = seq
        self.owner = owner
        self.format_id = format_id
        self.extensions = extensions
        self.subdir = str(subdir or "")
        self.subdir_aliases = tuple(_norm(a) for a in (subdir_aliases or []) if _norm(a))
        self.aliases = tuple(_norm(a) for a in (aliases or []) if _norm(a))
        self.universal = bool(universal)
        self.preferred_task = _norm(preferred_task) or None
        self.load_kwargs = tuple(str(k) for k in (load_kwargs or []) if str(k or "").strip())
        self.patterns = tuple(
            (str(p.get("subdir") or ""), str(p.get("glob") or ""))
            for p in (patterns or []) if isinstance(p, dict) and p.get("glob"))
        try:
            self.ui_order = int(ui_order or 0)
        except (TypeError, ValueError):
            self.ui_order = 0


class FormatRegistry:
    """格式处理器登记与顺序查询（含格式元数据）。"""

    def __init__(self):
        self._entries: List[_FormatEntry] = []
        self._seq = 0

    # -- 注册/反注册 ------------------------------------------------
    def _add(self, handler, priority, owner, format_id, extensions, subdir="",
             subdir_aliases=None, aliases=None, universal=False,
             preferred_task=None, load_kwargs=None, patterns=None, ui_order=0):
        self._seq += 1
        self._entries.append(_FormatEntry(
            handler, priority, self._seq, owner,
            format_id or handler.__name__, list(extensions or []),
            subdir=subdir, subdir_aliases=subdir_aliases, aliases=aliases,
            universal=universal, preferred_task=preferred_task,
            load_kwargs=load_kwargs, patterns=patterns, ui_order=ui_order))

    def register(self, handler, priority: int = 500, owner: str = "core",
                 format_id: str = "", extensions: Optional[List[str]] = None,
                 subdir: str = "", subdir_aliases: Optional[List[str]] = None,
                 aliases: Optional[List[str]] = None, universal: bool = False,
                 preferred_task: Optional[str] = None,
                 load_kwargs: Optional[List[str]] = None,
                 patterns: Optional[List[Dict[str, str]]] = None,
                 ui_order: int = 0) -> bool:
        if not isinstance(handler, type):
            print("[FormatRegistry] 注册失败：格式处理器必须是类，收到 %r" % (handler,))
            return False
        if not hasattr(handler, "can_load") or not hasattr(handler, "load"):
            print("[FormatRegistry] 注册失败：%s 缺少 can_load/load" % handler.__name__)
            return False
        for e in self._entries:
            if e.owner == owner and e.format_id == (format_id or handler.__name__):
                # 同一 owner 重复登记同一格式：同处理器视为幂等
                if e.handler is handler:
                    return True
                print("[FormatRegistry] 跳过重复格式 %s（owner=%s）" % (format_id or handler.__name__, owner))
                return False
        self._add(handler, int(priority), owner, format_id, extensions or [],
                  subdir=subdir or "", subdir_aliases=subdir_aliases or [],
                  aliases=aliases or [], universal=universal,
                  preferred_task=preferred_task, load_kwargs=load_kwargs or [],
                  patterns=patterns or [], ui_order=ui_order)
        return True

    def unregister_owner(self, owner: str) -> int:
        if owner == "core":
            return 0
        before = len(self._entries)
        self._entries = [e for e in self._entries if e.owner != owner]
        return before - len(self._entries)

    # -- 查询 -------------------------------------------------------
    def handlers(self) -> List[type]:
        return [e.handler for e in sorted(self._entries, key=lambda e: (e.priority, e.seq))]

    def _entry(self, format_id) -> Optional[_FormatEntry]:
        """按 id 或别名找条目（别名归一，供 yolodet 等历史写法使用）。"""
        fid = _norm(format_id)
        if not fid:
            return None
        for e in self._entries:
            if e.format_id == fid:
                return e
        for e in self._entries:
            if fid in e.aliases:
                return e
        return None

    def family(self, format_id) -> str:
        """格式所属的规范格式 id（yoloseg/yoloobb -> yolo），未知格式原样返回。"""
        fid = _norm(format_id)
        if not fid:
            return ""
        e = self._entry(fid)
        if e is not None:
            return e.format_id
        for e in self._entries:
            if fid in e.subdir_aliases:
                return e.format_id
        return fid

    def get_by_id(self, format_id: str) -> Optional[type]:
        e = self._entry(format_id)
        return e.handler if e is not None else None

    def get_by_extension(self, ext) -> Optional[type]:
        """按扩展名找处理器（历史调用方会传 json/txt/xml/png 这类扩展名）。"""
        token = _norm(ext)
        if not token:
            return None
        if not token.startswith("."):
            token = "." + token
        for e in sorted(self._entries, key=lambda e: (e.priority, e.seq)):
            if token in [str(x).lower() for x in e.extensions]:
                return e.handler
        return None

    def canonical(self, format_id) -> str:
        """别名 → 规范格式 id；未知格式原样返回小写。"""
        e = self._entry(format_id)
        return e.format_id if e is not None else _norm(format_id)

    def aliases_of(self, format_id) -> set:
        """格式的等价写法集合（规范 id + 声明的别名）。"""
        e = self._entry(format_id)
        if e is None:
            return {_norm(format_id)} - {""}
        return {e.format_id, *e.aliases}

    def is_universal(self, format_id) -> bool:
        """通用格式：不绑定任务，导出时沿用项目自身任务类型。"""
        e = self._entry(format_id)
        return bool(e is not None and e.universal)

    def preferred_task(self, format_id) -> Optional[str]:
        """格式反查任务时的优先任务声明（未声明返回 None）。"""
        e = self._entry(format_id)
        return e.preferred_task if e is not None else None

    def load_kwargs_of(self, format_id) -> List[str]:
        """加载该格式时需要透传的参数名（如 image_path）。"""
        e = self._entry(format_id)
        return list(e.load_kwargs) if e is not None else []

    def subdir_of(self, format_id, default=None) -> Optional[str]:
        """格式的导出目录名；先按规范 id 查，再按目录别名家族查。"""
        fid = _norm(format_id)
        if not fid:
            return default
        for e in self._entries:
            if e.format_id == fid and e.subdir:
                return e.subdir
        for e in self._entries:
            if e.subdir and fid in e.subdir_aliases:
                return e.subdir
        return default

    def set_subdir(self, format_id, subdir) -> bool:
        """插件可覆盖/新增导出目录名。"""
        e = self._entry(format_id)
        if e is not None and subdir:
            e.subdir = str(subdir)
            return True
        return False

    def universal_ids(self) -> List[str]:
        """通用格式 id 列表，按声明的界面顺序（uiOrder）排列，供界面下拉使用。"""
        ordered = sorted(self._entries, key=lambda e: (e.ui_order, e.seq))
        return [e.format_id for e in ordered if e.universal]

    def format_ids(self) -> List[str]:
        return [e.format_id for e in self._entries]

    def patterns_of(self, format_id) -> List[Dict[str, str]]:
        """该格式在目录里的探测规则（subdir + glob），用于自动识别数据集格式。"""
        e = self._entry(format_id)
        if e is None:
            return []
        return [{"subdir": sub, "glob": pat} for sub, pat in e.patterns]

    def scan_patterns(self) -> List[Dict[str, str]]:
        """全部格式的探测规则（含 format id），按注册顺序排列。"""
        out: List[Dict[str, str]] = []
        for e in self._entries:
            for sub, pat in e.patterns:
                out.append({"format": e.format_id, "subdir": sub, "glob": pat})
        return out

    def format_families(self) -> List[str]:
        """规范格式 id + 目录别名，供"逐个格式尝试加载"使用。"""
        out: List[str] = []
        for e in self._entries:
            if e.format_id not in out:
                out.append(e.format_id)
            for alias in e.subdir_aliases:
                if alias not in out:
                    out.append(alias)
        return out

    def describe(self) -> List[Dict[str, Any]]:
        return [
            {"id": e.format_id, "owner": e.owner, "priority": e.priority,
             "extensions": list(e.extensions), "class": e.handler.__name__,
             "subdir": e.subdir, "subdirAliases": list(e.subdir_aliases),
             "aliases": list(e.aliases), "universal": e.universal,
             "preferredTask": e.preferred_task, "loadKwargs": list(e.load_kwargs),
             "patterns": [{"subdir": s, "glob": p} for s, p in e.patterns],
             "uiOrder": e.ui_order}
            for e in sorted(self._entries, key=lambda e: (e.priority, e.seq))
        ]


format_registry = FormatRegistry()
