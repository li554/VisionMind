# SPDX-License-Identifier: MIT
"""导入期的类别注册表：名称 → id，只追加不重排。

导入改成「边导入边识别类别」之后，类别集合会在逐图处理的过程中增长。
已落盘的标注用当时分配的 id 记录，因此必须保证：一个名称一旦拿到 id，
后续任何操作都不能改变它 —— 新类别只能追加到末尾；重排会让先写出的
标注指向错误的类别。
"""
from typing import Dict, Iterable, List, Optional


class ClassRegistry:
    """名称到 id 的单调映射；重复 add 返回同一个 id。"""

    def __init__(self, initial: Iterable[str] = ()) -> None:
        self._names: List[str] = []
        self._ids: Dict[str, int] = {}
        self._revision = 0
        for name in initial or ():
            self.add(name)

    def add(self, name) -> int:
        """登记一个类别名，返回它的 id。已存在则原样返回，绝不重排。"""
        key = str(name).strip() if name is not None else ""
        if not key:
            key = "class_0"  # 空名不能进注册表：否则 classes.txt 会多出空行
        existing = self._ids.get(key)
        if existing is not None:
            return existing
        cid = len(self._names)
        self._names.append(key)
        self._ids[key] = cid
        self._revision += 1
        return cid

    def id_of(self, name) -> Optional[int]:
        """按名称查 id；不存在返回 None（调用方决定是否 add）。"""
        key = str(name).strip() if name is not None else ""
        return self._ids.get(key)

    def name_of(self, class_id) -> Optional[str]:
        """按 id 查名称；越界或非法值返回 None。"""
        try:
            cid = int(class_id)
        except (TypeError, ValueError):
            return None
        if 0 <= cid < len(self._names):
            return self._names[cid]
        return None

    def names(self) -> List[str]:
        """当前全部类别名（按 id 顺序）。"""
        return list(self._names)

    def snapshot(self) -> List[Dict[str, object]]:
        """当前类别快照，形状与标注格式的 categories 一致。"""
        return [{"id": i, "name": name} for i, name in enumerate(self._names)]

    @property
    def revision(self) -> int:
        """新增次数；只增不减，供调用方判断类别集合是否变化。"""
        return self._revision

    def __len__(self) -> int:
        return len(self._names)

    def __contains__(self, name) -> bool:
        return self.id_of(name) is not None

    def __iter__(self):
        return iter(list(self._names))

    def __repr__(self) -> str:
        return "ClassRegistry(%d) %s" % (len(self._names), self._names)
