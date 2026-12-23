# SPDX-License-Identifier: MIT
"""通用扩展点注册表：插件声明扩展点，其他插件向其贡献条目（纯 Python，不依赖 Qt）。

为什么这层在 core 而领域内容不在 core
--------------------------------------
本模块只提供机制：命名空间、排序、契约校验、生命周期回收、变更广播。它不知道
「标注」是什么，也不 import 任何插件。**有哪些扩展点、载荷长什么样、怎么校验，
全部由声明它的插件决定**，所以新增一个可扩展能力不需要改 core。

三层角色
--------
声明方（declarer）：declare(owner, 短名, contract=...) 得到完整 id
    「自己的插件 id.短名」，并给出契约（唯一性 / 校验函数 / hook 事件名）。
贡献方（contributor）：contribute(owner, 完整 id, 条目 id, 载荷) 提交一条载荷；
    载荷类型由声明方解释，注册表只按不透明度保存。
宿主（core）：只做按 owner 的批量回收与诊断查询。

加载顺序无关
------------
贡献先于声明到达时，注册表建立一个「隐式扩展点」（owner 为空）暂存条目；声明方
到达后认领该点，已收录条目保留、不回溯校验，此后新条目按契约校验。因此插件加载
顺序、热重载顺序都不影响结果。
"""
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple


class ExtensionMissing(LookupError):
    """请求一个不存在（或未声明）的扩展点 / 单值提供者。"""


@dataclass
class ExtensionContract:
    """声明方对条目提出的要求。三项都有安全默认值，插件可只声明关心的部分。"""

    #: 条目 id 跨 owner 唯一（先到者占住）；False 时不同插件可用同一 id
    unique_ids: bool = True
    #: 同一 owner 重复提交同一 id 时是否允许覆盖
    allow_override: bool = True
    #: (payload) -> 错误原因 or None；返回非空字符串即拒绝该条目
    validate: Optional[Callable[[Any], Optional[str]]] = None
    #: hook 类扩展点的合法事件名；None 表示不限（不推荐）
    events: Optional[Sequence[str]] = None


@dataclass
class ExtensionPoint:
    """一个已声明（或隐式）的扩展点。"""

    id: str
    #: 声明者插件 id；隐式点为 ""
    owner: str = ""
    #: item=普通条目 | hook=按事件派发的回调 | provider=单值提供者
    kind: str = "item"
    title: str = ""
    #: 这个点给谁用、起什么作用（比 title 长一点的说明，给界面与诊断读）
    purpose: str = ""
    #: 贡献时载荷里建议带哪些字段；只是自描述，不参与校验
    registration: Tuple[str, ...] = ()
    #: 条目 id 的取值范围说明；空串表示开放，随便写
    key_domain: str = ""
    #: 覆盖或替换既有条目的后果提示
    replace_risk: str = ""
    #: 是否允许同一扩展点存在多条条目
    multi: bool = True
    order: int = 100
    contract: ExtensionContract = field(default_factory=ExtensionContract)
    #: True 表示还没人认领，条目只是暂存
    implicit: bool = False
    #: 最近一次变更序号，界面可据此判断是否需要重建
    revision: int = 0

    def accepts_event(self, event: str) -> bool:
        events = self.contract.events
        if events is None:
            return True
        return (event or "").strip() in tuple(events)


@dataclass
class ExtensionEntry:
    """贡献方提交的一条载荷。载荷类型由声明方解释，这里不做任何转换。"""

    point_id: str
    item_id: str
    owner: str
    payload: Any = None
    order: int = 100
    meta: Dict[str, Any] = field(default_factory=dict)


def _as_contract(value) -> ExtensionContract:
    """接受 ExtensionContract / dict / None 三种写法。"""
    if isinstance(value, ExtensionContract):
        return value
    if isinstance(value, dict):
        events = value.get("events")
        return ExtensionContract(
            unique_ids=bool(value.get("unique_ids", True)),
            allow_override=bool(value.get("allow_override", True)),
            validate=value.get("validate"),
            events=tuple(events) if events else None,
        )
    return ExtensionContract()


class ExtensionRegistry:
    """全局扩展点表。plugins 通过 PluginContext 访问，不直接持有本类。"""

    def __init__(self):
        self._points: Dict[str, ExtensionPoint] = {}
        self._entries: Dict[str, List[ExtensionEntry]] = {}
        self._listeners: List[Callable[[str], Any]] = []
        self._issues: List[str] = []
        self._revision = 0

    # ---- 诊断 --------------------------------------------------------
    def _issue(self, msg: str) -> None:
        self._issues.append(msg)
        print("[ExtensionPoints] %s" % msg)

    def issues(self) -> List[str]:
        return list(self._issues)

    def _touch(self, point_id: str = "") -> None:
        self._revision += 1
        point = self._points.get(point_id)
        if point is not None:
            point.revision = self._revision
        for cb in list(self._listeners):
            try:
                cb(point_id)
            except Exception as exc:  # noqa: BLE001
                print("[ExtensionPoints] 变更通知失败: %r" % (exc,))

    # ---- 声明方 ------------------------------------------------------
    def declare(self, owner: str, name: str, *, kind: str = "item",
                title: str = "", contract=None, multi: bool = True,
                order: int = 100, purpose: str = "",
                registration: Sequence[str] = (), key_domain: str = "",
                replace_risk: str = "") -> str:
        """声明（或更新）一个扩展点，返回完整 id；失败返回空串。

        name 不含点号时拼成 owner.name；含点号时视为完整 id，其前缀必须等于
        owner —— 这样别的插件无法用别人名字声明扩展点。

        purpose / registration / key_domain / replace_risk 是给人看的自描述：
        说明这个点干什么、条目里该带哪些字段、条目 id 能取什么、覆盖有什么后果。
        它们不参与校验，重复声明时传空串表示保留旧值。
        """
        owner = (owner or "").strip()
        raw = (name or "").strip()
        if not owner:
            self._issue("声明扩展点必须带 owner（name=%r）" % raw)
            return ""
        if not raw:
            self._issue("扩展点名称不能为空（owner=%s）" % owner)
            return ""
        if "." in raw:
            prefix = raw.split(".", 1)[0]
            if prefix != owner:
                self._issue("扩展点 id %r 的前缀必须是声明者 %r，拒绝冒名声明"
                            % (raw, owner))
                return ""
            point_id = raw
        else:
            point_id = owner + "." + raw

        incoming = _as_contract(contract)
        point = self._points.get(point_id)
        if point is not None and not point.implicit and point.owner != owner:
            self._issue("扩展点 %r 已由 %s 声明，%s 不能重复声明"
                        % (point_id, point.owner, owner))
            return ""
        if point is None or point.implicit:
            kept = list(self._entries.get(point_id) or [])
            point = ExtensionPoint(
                id=point_id, owner=owner, kind=(kind or "item"), title=title or "",
                purpose=purpose or "",
                registration=tuple(registration or ()),
                key_domain=key_domain or "",
                replace_risk=replace_risk or "",
                multi=bool(multi), order=int(order), contract=incoming)
            self._points[point_id] = point
            self._entries[point_id] = kept
            if point is not None and kept:
                self._issue("扩展点 %r 由 %s 认领，保留此前提交的 %d 条（不回溯校验）"
                            % (point_id, owner, len(kept)))
        else:
            point.kind = kind or point.kind
            point.title = title or point.title
            point.purpose = purpose or point.purpose
            point.registration = tuple(registration or ()) or point.registration
            point.key_domain = key_domain or point.key_domain
            point.replace_risk = replace_risk or point.replace_risk
            point.multi = bool(multi)
            point.order = int(order)
            point.contract = incoming
        self._touch(point_id)
        return point_id

    def retract(self, point_id: str, owner: str = "") -> int:
        """撤销扩展点及其全部条目，返回撤销的条目数。"""
        pid = (point_id or "").strip()
        point = self._points.get(pid)
        if point is None:
            return 0
        if owner and point.owner and point.owner != owner:
            self._issue("越权撤销扩展点 %r（操作者 %s，声明者 %s）"
                        % (pid, owner, point.owner))
            return 0
        removed = len(self._entries.pop(pid, []))
        self._points.pop(pid, None)
        self._touch(pid)
        return removed

    def point(self, point_id: str) -> Optional[ExtensionPoint]:
        return self._points.get((point_id or "").strip())

    def points(self, owner: str = "", kind: str = "") -> List[ExtensionPoint]:
        items = [p for p in self._points.values()
                 if (not owner or p.owner == owner)
                 and (not kind or p.kind == kind)]
        return sorted(items, key=lambda p: (p.order, p.id))

    # ---- 贡献方 ------------------------------------------------------
    def contribute(self, owner: str, point_id: str, item_id: str, payload: Any,
                   *, order: int = 100, meta: Optional[dict] = None) -> bool:
        """向扩展点提交一条载荷。扩展点未声明时暂存为隐式扩展点并返回 True。"""
        owner = (owner or "").strip()
        pid = (point_id or "").strip()
        if not owner or not pid:
            self._issue("贡献条目缺少 owner 或 point_id（owner=%r, point=%r）"
                        % (owner, pid))
            return False
        iid = (item_id or "").strip() or "@%d" % id(payload)
        point = self._points.get(pid)
        if point is None:
            point = ExtensionPoint(id=pid, owner="", implicit=True)
            self._points[pid] = point
            self._entries[pid] = []
            self._issue("扩展点 %r 尚未声明，%s 的条目 %r 暂存（声明后自动生效）"
                        % (pid, owner, iid))
        contract = point.contract or ExtensionContract()
        if contract.events is not None:
            event = str((meta or {}).get("event") or "")
            if not point.accepts_event(event):
                self._issue("扩展点 %r 不接受事件 %r（可用: %s）"
                            % (pid, event, "/".join(contract.events)))
                return False
        if contract.validate is not None:
            try:
                reason = contract.validate(payload)
            except Exception as exc:  # noqa: BLE001
                self._issue("扩展点 %r 校验条目 %r 抛错: %r" % (pid, iid, exc))
                return False
            if reason:
                self._issue("扩展点 %r 拒绝条目 %r: %s" % (pid, iid, reason))
                return False
        bucket = self._entries.setdefault(pid, [])
        for idx, entry in enumerate(bucket):
            if entry.item_id != iid:
                continue
            if contract.unique_ids and entry.owner != owner:
                self._issue("扩展点 %r 的条目 id %r 已被 %s 占用"
                            % (pid, iid, entry.owner))
                return False
            if not contract.allow_override and entry.owner == owner:
                self._issue("扩展点 %r 的条目 %r 已存在，声明方不允许覆盖" % (pid, iid))
                return False
            bucket[idx] = ExtensionEntry(
                point_id=pid, item_id=iid, owner=owner, payload=payload,
                order=int(order), meta=dict(meta or {}))
            self._touch(pid)
            return True
        bucket.append(ExtensionEntry(
            point_id=pid, item_id=iid, owner=owner, payload=payload,
            order=int(order), meta=dict(meta or {})))
        self._touch(pid)
        return True

    def withdraw(self, point_id: str, item_id: str, owner: str = "") -> bool:
        """撤销单条贡献；给了 owner 时只允许撤自己的。"""
        pid = (point_id or "").strip()
        bucket = self._entries.get(pid)
        if not bucket:
            return False
        iid = (item_id or "").strip()
        for idx, entry in enumerate(bucket):
            if entry.item_id != iid:
                continue
            if owner and entry.owner != owner:
                return False
            bucket.pop(idx)
            self._touch(pid)
            return True
        return False

    def items(self, point_id: str, owner: str = "") -> List[ExtensionEntry]:
        """按 (order, item_id) 返回条目；owner 非空时只该插件提交的。"""
        pid = (point_id or "").strip()
        bucket = self._entries.get(pid) or []
        picked = [e for e in bucket if not owner or e.owner == owner]
        return sorted(picked, key=lambda e: (e.order, e.item_id))

    def item(self, point_id: str, item_id: str) -> Optional[ExtensionEntry]:
        iid = (item_id or "").strip()
        for entry in self.items(point_id):
            if entry.item_id == iid:
                return entry
        return None

    def count(self, point_id: str, event: str = "") -> int:
        """条目数；给 event 时只数该事件（hook 类扩展点用）。"""
        name = (event or "").strip()
        if not name:
            return len(self.items(point_id))
        return len([e for e in self.items(point_id)
                    if str(e.meta.get("event") or "") == name])

    def provider(self, point_id: str):
        """取单值提供者；未声明或没有条目时抛 ExtensionMissing。"""
        pid = (point_id or "").strip()
        if pid not in self._points:
            raise ExtensionMissing("扩展点 %r 尚未声明" % pid)
        entries = self.items(pid)
        if not entries:
            raise ExtensionMissing("扩展点 %r 还没有提供者" % pid)
        return entries[-1].payload

    def emit(self, point_id: str, event: str, payload: Any = None) -> List[Any]:
        """触发 hook：调用该事件下的全部回调，单个异常只记问题不打断。"""
        pid = (point_id or "").strip()
        name = (event or "").strip()
        arg = dict(payload) if isinstance(payload, dict) else payload
        if arg is None:
            arg = {}
        results: List[Any] = []
        point = self._points.get(pid)
        if point is not None and not point.accepts_event(name):
            self._issue("扩展点 %r 不接受事件 %r（可用: %s）"
                        % (pid, name, "/".join(point.contract.events or ())))
            return results
        for entry in self.items(pid):
            if str(entry.meta.get("event") or "") != name:
                continue
            cb = entry.payload
            if not callable(cb):
                self._issue("扩展点 %r 的条目 %r 不是可调用对象，已跳过"
                            % (pid, entry.item_id))
                continue
            try:
                results.append(cb(arg))
            except Exception as exc:  # noqa: BLE001
                print("[ExtensionPoints] 扩展点 %s 事件 %s 回调（%s）失败: %r"
                      % (pid, name, entry.owner, exc))
        return results

    # ---- 生命周期与通知 ----------------------------------------------
    def unregister_owner(self, owner: str) -> int:
        """撤销某插件提交的全部条目 + 它声明的扩展点，返回撤销条目数。"""
        owner = (owner or "").strip()
        if not owner:
            return 0
        removed = 0
        for pid in list(self._entries):
            bucket = self._entries[pid]
            keep = [e for e in bucket if e.owner != owner]
            if len(keep) != len(bucket):
                removed += len(bucket) - len(keep)
                self._entries[pid] = keep
                self._touch(pid)
        owned = [p.id for p in self._points.values() if p.owner == owner]
        for pid in owned:
            removed += len(self._entries.pop(pid, []))
            self._points.pop(pid, None)
            self._touch(pid)
        return removed

    def on_changed(self, callback: Callable[[str], Any]) -> Callable[[], None]:
        """订阅变更（回调收到 point_id），返回退订函数。"""
        if not callable(callback):
            return lambda: None
        self._listeners.append(callback)

        def _off():
            try:
                self._listeners.remove(callback)
            except ValueError:
                pass

        return _off

    def revision(self, point_id: str = "") -> int:
        """全局或某扩展点的最近变更序号（界面用它决定是否重建）。"""
        pid = (point_id or "").strip()
        if not pid:
            return self._revision
        point = self._points.get(pid)
        return point.revision if point is not None else 0

    def snapshot(self) -> Dict[str, Any]:
        """诊断快照：扩展点与条目（不含载荷内容，避免日志过大）。"""
        return {
            "points": [{"id": p.id, "owner": p.owner, "kind": p.kind,
                        "title": p.title, "purpose": p.purpose,
                        "registration": list(p.registration),
                        "key_domain": p.key_domain, "replace_risk": p.replace_risk,
                        "implicit": p.implicit, "entries": len(self._entries.get(p.id) or [])}
                       for p in self.points()],
            "entries": [{"point": e.point_id, "id": e.item_id, "owner": e.owner,
                         "order": e.order, "event": e.meta.get("event", "")}
                        for pid in sorted(self._entries)
                        for e in self.items(pid)],
        }


#: 全局单例（与 core.plugin_registry.contribution_registry 并列，由宿主直接使用）
extension_points = ExtensionRegistry()
