# SPDX-License-Identifier: MIT
"""自动化测试页的 QML 桥接层

QML 不直接调用界面方法，一律通过这里暴露的模型与槽：
    step_model   QML ListView 的步骤列表
    action_model 左侧动作库（含分类头行）
    param_model  右侧参数表单
    log_model    底部日志抽屉
    Theme        色表（跟随 qconfig 深浅主题）

步骤数据沿用旧格式（扁平键：{"action": ..., "description": ..., <参数名>: 值}），
和 TestInterface._steps、flow_configs/scenario_*.json、agent action 完全一致，
所以两种界面可以共用同一份数据。
"""

import inspect
import json
import os
from datetime import datetime

from PySide6.QtCore import (
    QAbstractListModel,
    QMetaObject,
    QModelIndex,
    QObject,
    Property,
    QThread,
    Qt,
    QTimer,
    Signal,
    Slot,
)

from core.common import action_groups
from core.common.action_registry import ActionRegistry

from .builtin_suite_controller import BuiltinSuiteController


STATE_PENDING = '待运行'
STATE_RUNNING = '运行中'
STATE_OK = '成功'
STATE_FAIL = '失败'

# 参数名的中文兜底表：动作定义里大多只有英文 key，界面直接显示英文不好读。
PARAM_LABELS = {
    'path': '路径',
    'file': '文件',
    'dir': '目录',
    'directory': '目录',
    'src': '源路径',
    'dst': '目标路径',
    'timeout': '超时',
    'interval': '间隔',
    'wait': '等待',
    'wait_after': '等待',
    'check': '判定表达式',
    'condition': '条件表达式',
    'expr': '表达式',
    'label': '类别',
    'labels': '类别列表',
    'query': '查询',
    'keyword': '关键词',
    'mode': '模式',
    'expected': '期望值',
    'actual': '实际值',
    'index': '序号',
    'count': '数量',
    'name': '名称',
    'text': '文本',
    'title': '标题',
    'image': '图像',
    'image_index': '图像序号',
    'image_path': '图像路径',
    'project': '项目',
    'project_name': '项目名',
    'project_index': '项目序号',
    'task': '任务类型',
    'task_type': '任务类型',
    'action': '动作',
    'params': '参数',
    'model': '模型',
    'model_id': '模型',
    'model_name': '模型',
    'confidence': '置信度',
    'threshold': '阈值',
    'value': '值',
    'key': '键',
    'format': '格式',
    'role': '角色',
    'type': '类型',
    'shape_type': '形状类型',
    'enabled': '是否启用',
    'auto_save': '自动保存',
    'loop': '循环次数',
    'repeat': '重复次数',
    'output': '输出',
    'json': 'JSON',
    'rect': '矩形',
    'points': '点集',
    'split': '划分比例',
    'recipe': '配方',
    'step': '步骤',
    'row': '行号',
    'column': '列号',
}

PARAM_HINTS = {
    'check': 'Python 表达式，变量 e 是引擎上下文，返回 True 视为断言通过',
    'condition': 'Python 表达式，可用 e 访问引擎上下文',
    'wait': '毫秒；留空用默认 200ms',
    'timeout': '毫秒',
    'label': '必须与标注界面里已有的类别名一致',
    'expected': '与实际值比较的期望结果',
}

PARAM_UNITS = {'wait': 'ms', 'timeout': 'ms', 'interval': 'ms'}

# 左侧动作库的分类顺序（原型里定的顺序，其余分类按字母排在后面）
#: 步骤对象的内部字段，不是动作的输入参数
INTERNAL_STEP_KEYS = ('action', 'description', 'category', 'state', 'elapsed',
                      'error', 'output', 'wait_after', 'params', 'expected_result')

def param_label(key: str) -> str:
    """参数名的中文展示名，没有词条时返回空串。"""
    return PARAM_LABELS.get(str(key), '')


def _short(text, limit=46):
    text = ' '.join(str(text or '').split())
    if len(text) <= limit:
        return text
    return text[:limit - 1] + '…'


def _category_of(action_name: str) -> str:
    try:
        meta = ActionRegistry.instance().get_meta(action_name)
    except Exception:
        meta = None
    return meta.category if meta else ''


def _resolve_action_name(action_name: str) -> str:
    """把短名（去掉首段的别名）还原成注册时的全名。"""
    try:
        return ActionRegistry.instance()._aliases.get(action_name, action_name)
    except Exception:
        return action_name


def _bound_of(action_name: str):
    """动作绑定的方法对象，用来在缺少显式 schema 时读签名。"""
    try:
        entry = ActionRegistry.instance()._actions.get(_resolve_action_name(action_name))
        if entry:
            return entry[1]
    except Exception:
        pass
    return None


# 签名里不属于“输入参数”的名字（self、包装器内部形参）
_SIGNATURE_SKIP = ('self', 'cls', 'params', 'kwargs', 'args')


def _signature_specs(action_name: str):
    """从方法签名推导参数表：{参数名: spec}。

    绝大多数 @action 没有显式声明 params，但方法签名里带着参数名、类型注解
    与默认值，界面照这个渲染输入区才不会出现“该动作没有输入参数”。
    """
    bound = _bound_of(action_name)
    if bound is None:
        return {}
    try:
        sig = inspect.signature(bound)
    except (TypeError, ValueError):
        return {}
    specs = {}
    for pname, param in sig.parameters.items():
        if pname in _SIGNATURE_SKIP:
            continue
        if param.kind in (inspect.Parameter.VAR_KEYWORD, inspect.Parameter.VAR_POSITIONAL):
            continue
        spec = {}
        annotation = param.annotation
        type_name = ''
        if annotation is not inspect.Parameter.empty:
            type_name = getattr(annotation, '__name__', '')
        ptype = {'int': 'int', 'float': 'float', 'bool': 'bool', 'str': 'str',
                 'list': 'json', 'dict': 'json'}.get(type_name)
        if ptype:
            spec['type'] = ptype
        if param.default is inspect.Parameter.empty:
            spec['required'] = True
        else:
            spec['default'] = param.default
        specs[pname] = spec
    return specs


def _params_of(action_name: str):
    """动作参数名列表（保持声明顺序）：优先显式 schema，其次方法签名。"""
    try:
        meta = ActionRegistry.instance().get_meta(_resolve_action_name(action_name))
    except Exception:
        meta = None
    if meta and meta.params:
        return list(meta.params.keys())
    return list(_signature_specs(action_name).keys())


def _spec_of(action_name: str, key: str):
    try:
        meta = ActionRegistry.instance().get_meta(_resolve_action_name(action_name))
    except Exception:
        meta = None
    if meta:
        try:
            spec = meta.param_spec(key) or {}
        except Exception:
            spec = {}
        if spec:
            return spec
    return _signature_specs(action_name).get(key) or {}


class StepModel(QAbstractListModel):
    """步骤列表模型"""

    IndexRole = Qt.UserRole + 1
    ActionRole = Qt.UserRole + 2
    DescRole = Qt.UserRole + 3
    CatRole = Qt.UserRole + 4
    SummaryRole = Qt.UserRole + 5
    StateRole = Qt.UserRole + 6
    ElapsedRole = Qt.UserRole + 7
    ErrorRole = Qt.UserRole + 8
    OutputRole = Qt.UserRole + 9
    HasOutputRole = Qt.UserRole + 10

    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows = []

    # ── Qt 模型接口 ──
    def roleNames(self):
        return {
            self.IndexRole: b'index',
            self.ActionRole: b'action',
            self.DescRole: b'desc',
            self.CatRole: b'cat',
            self.SummaryRole: b'summary',
            self.StateRole: b'state',
            self.ElapsedRole: b'elapsed',
            self.ErrorRole: b'error',
            self.OutputRole: b'output',
            self.HasOutputRole: b'hasOutput',
        }

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._rows)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self._rows)):
            return None
        row = self._rows[index.row()]
        return {
            self.IndexRole: index.row(),
            self.ActionRole: row.get('action', ''),
            self.DescRole: row.get('description', ''),
            self.CatRole: row.get('category', ''),
            self.SummaryRole: self._summary(row),
            self.StateRole: row.get('state', STATE_PENDING),
            self.ElapsedRole: row.get('elapsed', 0),
            self.ErrorRole: row.get('error', ''),
            self.OutputRole: row.get('output'),
            self.HasOutputRole: row.get('output') is not None,
        }.get(role, None)

    # ── 数据访问 ──
    @staticmethod
    def _normalize(step):
        row = dict(step or {})
        row.setdefault('action', '')
        row.setdefault('description', '')
        row['category'] = _category_of(row['action'])
        row['state'] = STATE_PENDING
        row['elapsed'] = 0
        row['error'] = ''
        row['output'] = None
        return row

    @staticmethod
    def _summary(row):
        keys = _params_of(row.get('action', ''))
        nested = row.get('params') if isinstance(row.get('params'), dict) else {}
        if not keys:
            # 未知动作：退回原始键（含旧格式的 params 子字典）
            keys = list(nested.keys()) or [k for k in row.keys()
                                           if k not in INTERNAL_STEP_KEYS]
        parts = []
        for key in keys:
            value = row.get(key, '')
            if value in ('', None) and key in nested:
                value = nested.get(key, '')
            if value in ('', None, [], {}):
                continue
            if isinstance(value, (dict, list)):
                value = json.dumps(value, ensure_ascii=False)
            parts.append('%s=%s' % (key, _short(value, 18)))
            if len(parts) >= 3:
                break
        return ' '.join(parts)

    def rows(self):
        return list(self._rows)

    @Slot(result=int)
    def row_count(self):
        return len(self._rows)

    @Slot(result=int)
    def count(self):
        return len(self._rows)

    def step(self, index):
        if 0 <= index < len(self._rows):
            return dict(self._rows[index])
        return None

    def steps(self):
        """导出为可保存/可运行的扁平步骤列表"""
        out = []
        for row in self._rows:
            step = {k: v for k, v in row.items()
                    if k not in ('category', 'state', 'elapsed', 'error', 'output')}
            out.append(step)
        return out

    # ── 编辑 ──
    def set_steps(self, steps):
        self.beginResetModel()
        self._rows = [self._normalize(s) for s in (steps or [])]
        self.endResetModel()
        self.changed.emit()

    def add_action(self, action_name):
        if not action_name:
            return -1
        try:
            meta = ActionRegistry.instance().get_meta(action_name)
        except Exception:
            meta = None
        step = {'action': action_name,
                'description': (meta.description if meta else '') or action_name}
        # 参数名来自显式 schema 或方法签名，先补空值占位，界面才有输入行
        for key in _params_of(action_name):
            step[key] = ''
        row = self._normalize(step)
        position = len(self._rows)
        self.beginInsertRows(QModelIndex(), position, position)
        self._rows.append(row)
        self.endInsertRows()
        self.changed.emit()
        return position

    def remove(self, index):
        if not (0 <= index < len(self._rows)):
            return False
        self.beginRemoveRows(QModelIndex(), index, index)
        self._rows.pop(index)
        self.endRemoveRows()
        self.changed.emit()
        return True

    def duplicate(self, index):
        """复制一行，插到原行之后，返回新行下标（失败 -1）"""
        if not (0 <= index < len(self._rows)):
            return -1
        source = self._rows[index]
        copy = {k: v for k, v in source.items()
                if k not in ('state', 'elapsed', 'error', 'output')}
        params = copy.get('params')
        if isinstance(params, dict):
            copy['params'] = dict(params)
        row = self._normalize(copy)
        position = index + 1
        self.beginInsertRows(QModelIndex(), position, position)
        self._rows.insert(position, row)
        self.endInsertRows()
        self.changed.emit()
        return position

    def move(self, index, delta):
        target = index + int(delta or 0)
        if not (0 <= index < len(self._rows)) or not (0 <= target < len(self._rows)):
            return False
        row = self._rows.pop(index)
        self._rows.insert(target, row)
        self.beginResetModel()
        self.endResetModel()
        self.changed.emit()
        return True

    def clear(self):
        self.set_steps([])

    def reset_states(self):
        for row in self._rows:
            row['state'] = STATE_PENDING
            row['elapsed'] = 0
            row['error'] = ''
            row['output'] = None
        if self._rows:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self._rows) - 1, 0))
        self.changed.emit()

    def set_state(self, index, state):
        if not (0 <= index < len(self._rows)):
            return False
        self._rows[index]['state'] = state
        if state == STATE_RUNNING:
            self._rows[index]['elapsed'] = 0
            self._rows[index]['error'] = ''
        self._emit_row(index)
        return True

    def set_result(self, index, ok, elapsed_ms=0, error='', output=None):
        if not (0 <= index < len(self._rows)):
            return False
        row = self._rows[index]
        row['state'] = STATE_OK if ok else STATE_FAIL
        row['elapsed'] = int(elapsed_ms or 0)
        row['error'] = '' if ok else (error or '执行失败')
        row['output'] = output
        self._emit_row(index)
        return True

    def set_param(self, index, key, value):
        if not (0 <= index < len(self._rows)):
            return False
        self._rows[index][str(key)] = value
        self._emit_row(index)
        return True

    def set_description(self, index, text):
        if not (0 <= index < len(self._rows)):
            return False
        self._rows[index]['description'] = str(text or '')
        self._emit_row(index)
        return True

    def _emit_row(self, index):
        if 0 <= index < len(self._rows):
            idx = self.index(index, 0)
            self.dataChanged.emit(idx, idx)
        self.changed.emit()


class ParamModel(QAbstractListModel):
    """右侧参数表单模型"""

    KeyRole = Qt.UserRole + 1
    LabelRole = Qt.UserRole + 2
    TypeRole = Qt.UserRole + 3
    RequiredRole = Qt.UserRole + 4
    ValueRole = Qt.UserRole + 5
    ChoicesRole = Qt.UserRole + 6
    HintRole = Qt.UserRole + 7
    IsExprRole = Qt.UserRole + 8
    IsPathRole = Qt.UserRole + 9
    IsJsonRole = Qt.UserRole + 10
    GroupRole = Qt.UserRole + 11
    DefaultTextRole = Qt.UserRole + 12
    UnitRole = Qt.UserRole + 13

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows = []
        self._action = ''

    def roleNames(self):
        return {
            self.KeyRole: b'pkey',
            self.LabelRole: b'plabel',
            self.TypeRole: b'ptype',
            self.RequiredRole: b'required',
            self.ValueRole: b'pvalue',
            self.ChoicesRole: b'choices',
            self.HintRole: b'phint',
            self.IsExprRole: b'isExpr',
            self.IsPathRole: b'isPath',
            self.IsJsonRole: b'isJson',
            self.GroupRole: b'pgroup',
            self.DefaultTextRole: b'defaultText',
            self.UnitRole: b'unit',
        }

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._rows)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self._rows)):
            return None
        row = self._rows[index.row()]
        return {
            self.KeyRole: row['key'],
            self.LabelRole: row['label'],
            self.TypeRole: row['type'],
            self.RequiredRole: row['required'],
            self.ValueRole: row['value'],
            self.ChoicesRole: row['choices'],
            self.HintRole: row['hint'],
            self.IsExprRole: row['is_expr'],
            self.IsPathRole: row['is_path'],
            self.IsJsonRole: row['is_json'],
            self.GroupRole: row['group'],
            self.DefaultTextRole: row['default_text'],
            self.UnitRole: row['unit'],
        }.get(role, None)

    # ── 数据访问 ──
    @property
    def action(self):
        return self._action

    def rows(self):
        return list(self._rows)

    @Slot(result='QVariantList')
    def required_labels(self):
        return [r['label'] for r in self._rows if r['required']]

    @Slot(result=int)
    def row_count(self):
        return len(self._rows)

    @Slot(result=bool)
    def has_params(self):
        return bool(self._rows)

    def set_step(self, step):
        """按一个步骤重建参数行"""
        self.beginResetModel()
        self._rows = []
        self._action = (step or {}).get('action', '') if step else ''
        if step:
            # 只按 action 的 params schema 列参数；无 schema 时用步骤里的扁平键兜底，
            # 但必须排除步骤内部字段（否则 category/state/elapsed/error/output
            # 会被当成输入参数显示出来）
            nested = step.get('params') if isinstance(step.get('params'), dict) else {}
            keys = _params_of(self._action) or list(nested.keys()) or [
                k for k in step.keys() if k not in INTERNAL_STEP_KEYS]
            for key in keys:
                self._rows.append(self._build_row(step, key))
        self.endResetModel()

    def _build_row(self, step, key):
        spec = _spec_of(self._action, key)
        nested = step.get('params') if isinstance(step.get('params'), dict) else {}
        value = step.get(key, '')
        if value in ('', None) and key in nested:
            value = nested.get(key, '')
        if value in ('', None) and spec.get('default') is not None:
            value = spec.get('default')
        ptype = str(spec.get('type', 'str') or 'str')
        choices = spec.get('enum') or []
        is_expr = bool(self._action.startswith('assert.') and key in ('check', 'condition'))
        default = spec.get('default')
        default_text = '' if default is None else (
            json.dumps(default, ensure_ascii=False) if isinstance(default, (dict, list)) else str(default))
        label = param_label(key) or key
        hint = spec.get('description') or PARAM_HINTS.get(key, '')
        if not choices and ptype == 'bool':
            choices = ['true', 'false']
        return {
            'key': key,
            'label': label,
            'type': ptype,
            'required': bool(spec.get('required')),
            'value': '' if value is None else value,
            'choices': list(choices),
            'hint': hint,
            'is_expr': is_expr,
            'is_path': ptype in ('path', 'file', 'dir', 'directory'),
            'is_json': ptype in ('json', 'list', 'dict'),
            'group': 'advanced' if (not spec.get('required') and default not in (None, '')) else 'basic',
            'default_text': default_text,
            'unit': PARAM_UNITS.get(key, ''),
        }

    def refresh_values(self):
        if self._rows:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self._rows) - 1, 0))


class LogModel(QAbstractListModel):
    """日志抽屉模型（最新的追在末尾，QML 自己滚到底）"""

    TimeRole = Qt.UserRole + 1
    LevelRole = Qt.UserRole + 2
    TextRole = Qt.UserRole + 3

    MAX_ROWS = 400

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows = []
        try:
            from core.common.test_engine import log_row_limit
            self.MAX_ROWS = log_row_limit()
        except Exception:  # noqa: BLE001
            self.MAX_ROWS = 400

    def roleNames(self):
        return {
            self.TimeRole: b'time',
            self.LevelRole: b'level',
            self.TextRole: b'text',
        }

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._rows)

    @Slot(result=int)
    def row_count(self):
        return len(self._rows)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self._rows)):
            return None
        row = self._rows[index.row()]
        return {self.TimeRole: row['time'],
                self.LevelRole: row['level'],
                self.TextRole: row['text']}.get(role, None)

    @Slot(str, str)
    def append(self, text, level='info'):
        position = len(self._rows)
        self.beginInsertRows(QModelIndex(), position, position)
        self._rows.append({'time': datetime.now().strftime('%H:%M:%S'),
                           'level': level or 'info',
                           'text': str(text)})
        self.endInsertRows()
        if len(self._rows) > self.MAX_ROWS:
            drop = len(self._rows) - self.MAX_ROWS
            self.beginRemoveRows(QModelIndex(), 0, drop - 1)
            del self._rows[:drop]
            self.endRemoveRows()

    def clear(self):
        self.beginResetModel()
        self._rows = []
        self.endResetModel()

    @Slot(result=str)
    def as_text(self):
        return '\n'.join('%s  %s  %s' % (r['time'], r['level'].upper(), r['text'])
                         for r in self._rows)


class ActionModel(QAbstractListModel):
    """左侧动作库：分类头行 + 动作行，支持搜索与折叠"""

    KindRole = Qt.UserRole + 1
    CategoryRole = Qt.UserRole + 2
    NameRole = Qt.UserRole + 3
    DescRole = Qt.UserRole + 4
    CountRole = Qt.UserRole + 5
    ExpandedRole = Qt.UserRole + 6

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows = []
        self._query = ''
        #: 展开状态键：组 'g:<插件>'，小节 's:<插件>|<小节>'；默认全收起
        self._expanded = set()
        self._pending = False
        self.reload()

    def roleNames(self):
        return {
            self.KindRole: b'kind',
            self.CategoryRole: b'category',
            self.NameRole: b'name',
            self.DescRole: b'desc',
            self.CountRole: b'count',
            self.ExpandedRole: b'expanded',
        }

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._rows)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self._rows)):
            return None
        row = self._rows[index.row()]
        return {self.KindRole: row['kind'],
                self.CategoryRole: row['category'],
                self.NameRole: row['name'],
                self.DescRole: row['desc'],
                self.CountRole: row['count'],
                self.ExpandedRole: row['expanded']}.get(role, None)

    @Slot()
    def reload(self):
        """从 ActionRegistry 重新读取动作表，按「插件 → 子域 → 动作」三层铺行"""
        try:
            metas = ActionRegistry.instance().list_actions()
        except Exception:
            metas = []
        tree = {}
        for meta in metas:
            pid, label, section = action_groups.resolve(meta)
            node = tree.setdefault(pid, {'label': label, 'sections': {}})
            node['sections'].setdefault(section, []).append(meta)
        search = bool(self._query)
        rows = []
        for pid in action_groups.order_plugins(list(tree)):
            node = tree[pid]
            sections = node['sections']
            total = sum(len(v) for v in sections.values())
            expanded = search or ('g:' + pid) in self._expanded
            rows.append({'kind': 'group', 'category': pid, 'name': node['label'],
                         'desc': pid, 'count': total, 'expanded': expanded})
            if not expanded:
                continue
            for section in action_groups.order_sections(pid, list(sections)):
                items = sections[section]
                skey = 's:%s|%s' % (pid, section)
                sexpanded = search or skey in self._expanded
                rows.append({'kind': 'section', 'category': '%s|%s' % (pid, section),
                             'name': section, 'desc': '', 'count': len(items),
                             'expanded': sexpanded})
                if not sexpanded:
                    continue
                for meta in sorted(items, key=lambda m: m.name):
                    rows.append({'kind': 'action', 'category': section,
                                 'name': meta.name, 'desc': _short(meta.description),
                                 'count': 0, 'expanded': False})
        self.beginResetModel()
        self._rows = rows
        self.endResetModel()

    @Slot()
    def schedule_reload(self):
        """合并同一轮注册的多条变更，等事件循环空闲时只刷一次"""
        if self._pending:
            return
        self._pending = True
        QTimer.singleShot(0, self._do_reload)

    def _do_reload(self):
        self._pending = False
        self.reload()

    @Slot(str)
    def set_query(self, query):
        self._query = str(query or '').strip().lower()
        if not self._query:
            self.reload()
            return
        try:
            metas = ActionRegistry.instance().list_actions()
        except Exception:
            metas = []
        hits = []
        for meta in metas:
            pid, label, section = action_groups.resolve(meta)
            haystack = '%s %s %s %s %s' % (meta.name, meta.description or '',
                                           meta.category or '', label, section)
            if self._query not in haystack.lower():
                continue
            hits.append((pid, section, meta))
        rows = []
        for pid, section, meta in sorted(hits, key=lambda it: (it[0], it[1], it[2].name)):
            label = action_groups.plugin_display(pid)
            rows.append({'kind': 'action', 'category': section, 'name': meta.name,
                         'desc': _short('%s · %s' % (label, section)),
                         'count': 0, 'expanded': False})
        self.beginResetModel()
        self._rows = rows
        self.endResetModel()

    @Slot(str)
    def toggle_group(self, plugin_id):
        key = 'g:' + str(plugin_id or '')
        if key in self._expanded:
            self._expanded.discard(key)
        else:
            self._expanded.add(key)
        self.reload()

    @Slot(str)
    def toggle_section(self, section_key):
        key = 's:' + str(section_key or '')
        if key in self._expanded:
            self._expanded.discard(key)
        else:
            self._expanded.add(key)
        self.reload()

    @Slot(str)
    def toggle_category(self, category):
        """兼容旧入口：'插件' 当作组，'插件|小节' 当作小节"""
        text = str(category or '')
        if '|' in text:
            self.toggle_section(text)
        else:
            self.toggle_group(text)

    @Slot()
    def expand_all(self):
        keys = set()
        try:
            for meta in ActionRegistry.instance().list_actions():
                pid, _label, section = action_groups.resolve(meta)
                keys.add('g:' + pid)
                keys.add('s:%s|%s' % (pid, section))
        except Exception:
            pass
        self._expanded = keys
        self.reload()

    @Slot()
    def collapse_all(self):
        self._expanded = set()
        self.reload()

    @Slot(result=int)
    def row_count(self):
        return len(self._rows)

    @Slot(result=int)
    def total_actions(self):
        try:
            return len(ActionRegistry.instance().list_actions())
        except Exception:
            return 0

    @Slot(result=int)
    def total_groups(self):
        try:
            return len({action_groups.resolve(m)[0]
                        for m in ActionRegistry.instance().list_actions()})
        except Exception:
            return 0

    @Slot(result='QVariantList')
    def group_counts(self):
        counts = {}
        try:
            for meta in ActionRegistry.instance().list_actions():
                pid = action_groups.resolve(meta)[0]
                counts[pid] = counts.get(pid, 0) + 1
        except Exception:
            pass
        return [{'id': pid, 'label': action_groups.plugin_display(pid),
                 'count': counts[pid]}
                for pid in action_groups.order_plugins(list(counts))]


# 色表统一由 core.qml_support.theme 提供：与项目大厅、版本管理、标注、质检用同一套
# 中性色板。这里保留同名导入，历史代码 from .qml_bridge import ThemeBridge 不用改；
# 不要再往本文件写第二份 LIGHT/DARK，否则同一软件会出现两种深色。
from core.qml_support.theme import ThemeBridge  # noqa: E402,F401


class TestQmlBridge(QObject):
    """QML 与引擎 / 文件 / ActionRegistry 之间的唯一通路"""

    sceneNameChanged = Signal()
    dirtyChanged = Signal()
    runStateChanged = Signal()
    statsChanged = Signal()
    selectedIndexChanged = Signal()
    # 参数模型内容变化（换步骤 / 改值 / 恢复默认）：
    # paramCount 这类 Property 只靠这个信号刷新，否则 QML 会一直显示旧计数。
    paramChanged = Signal()
    outputChanged = Signal()
    busyChanged = Signal()
    toastRequested = Signal(str, str)  # message, level: info/success/warning/error
    libraryPickChanged = Signal()
    #: 配方对话框的开关与内容（列表 / 选中项 / 描述）一起变化
    recipeChanged = Signal()

    RUN_READY = 'ready'
    RUN_RUNNING = 'running'
    RUN_PASSED = 'passed'
    RUN_FAILED = 'failed'

    def __init__(self, interface, parent=None):
        super().__init__(parent)
        self._interface = interface
        self._main_window = getattr(interface, 'main_window', None)
        self._engine = None
        self._running = False
        self._single = False
        self._active_index = -1
        self._selected = -1
        self._scene_name = ''
        self._library_pick = ''
        self._dirty = False
        self._run_state = self.RUN_READY
        self._pass_count = 0
        self._fail_count = 0
        self._elapsed_ms = 0
        self._output = None
        self._output_ok = None
        self._output_elapsed = 0
        self._output_action = ''
        self._started_at = None
        # 配方管理对话框：界面在 RecipeDialog.qml，数据与动作都在本类
        self._recipe_open = False
        self._recipes = []
        self._recipe_name = ''
        self._recipe_desc = ''

        self._step_model = StepModel(self)
        self._action_model = ActionModel(self)
        self._param_model = ParamModel(self)
        self._log_model = LogModel(self)
        self._theme = ThemeBridge(self)
        self._suite = BuiltinSuiteController(interface, self)

        self._step_model.changed.connect(self._on_steps_changed)
        # 展开/收起只是浏览动作，不能把场景标脏；动作库的刷新改由注册表变更驱动
        self._registry_off = None
        self._listen_registry()

    def _listen_registry(self):
        """订阅动作注册表：新注册/注销的动作能立即出现在动作库里"""
        try:
            if self._registry_off is not None:
                self._registry_off()
                self._registry_off = None
            self._registry_off = ActionRegistry.instance().subscribe(self._on_registry_changed)
        except Exception:  # noqa: BLE001
            self._registry_off = None

    @Slot()
    def _on_registry_changed(self):
        """注册表变更：合并刷新，跨线程时排队回模型所属线程"""
        try:
            if QThread.currentThread() is not self._action_model.thread():
                QMetaObject.invokeMethod(self._action_model, 'schedule_reload',
                                         Qt.QueuedConnection)
                return
            self._action_model.schedule_reload()
        except Exception:  # noqa: BLE001
            return
        self.statsChanged.emit()

    # ───────── 只读属性（QML 绑定） ─────────

    def _notify_all(self):
        self.statsChanged.emit()

    # QML 只能访问 Property，模型对象必须以 Property 暴露
    step_model = Property(QObject, lambda self: self._step_model, notify=statsChanged)
    #: 动作库头部文案：分组数与动作总数（随注册表变更刷新）
    actionSummary = Property(
        str, lambda self: '%d 组 · %d 个动作' % (
            self._action_model.total_groups(), self._action_model.total_actions()),
        notify=statsChanged)
    action_model = Property(QObject, lambda self: self._action_model, notify=statsChanged)
    param_model = Property(QObject, lambda self: self._param_model, notify=statsChanged)
    log_model = Property(QObject, lambda self: self._log_model, notify=statsChanged)
    theme = Property(QObject, lambda self: self._theme, notify=statsChanged)
    #: 内置测试套件：独立协调器，测试只在其子进程中运行（不与本界面共用进程）。
    suite = Property(QObject, lambda self: self._suite, constant=True)
    selectedAction = Property(str, lambda self: self._selected_step_value('action'),
                              notify=selectedIndexChanged)
    selectedCategory = Property(str, lambda self: self._selected_step_value('category', True),
                                notify=selectedIndexChanged)
    selectedDescription = Property(str, lambda self: self._selected_step_value('description'),
                                   notify=selectedIndexChanged)
    # 参数个数/必填个数：QML 直接调用 row_count() 不会建立绑定依赖，
    # 必须走带 notify 的 Property，否则切换步骤后计数一直停在首次求值的结果。
    paramCount = Property(int, lambda self: self._param_model.row_count(),
                          notify=paramChanged)
    paramRequired = Property(int, lambda self: len(self._param_model.required_labels()),
                             notify=paramChanged)

    sceneName = Property(str, lambda self: self._scene_name, notify=sceneNameChanged)
    dirty = Property(bool, lambda self: self._dirty, notify=dirtyChanged)
    runState = Property(str, lambda self: self._run_state, notify=runStateChanged)
    running = Property(bool, lambda self: self._running or self._single, notify=busyChanged)
    passCount = Property(int, lambda self: self._pass_count, notify=statsChanged)
    failCount = Property(int, lambda self: self._fail_count, notify=statsChanged)
    elapsedMs = Property(int, lambda self: self._elapsed_ms, notify=statsChanged)
    selectedIndex = Property(int, lambda self: self._selected, notify=selectedIndexChanged)
    stepCount = Property(int, lambda self: self.step_model.count(), notify=statsChanged)
    outputOk = Property(bool, lambda self: bool(self._output_ok), notify=outputChanged)
    outputFailed = Property(bool, lambda self: self._output_ok is False, notify=outputChanged)
    outputAction = Property(str, lambda self: self._output_action, notify=outputChanged)
    outputElapsed = Property(int, lambda self: self._output_elapsed, notify=outputChanged)
    outputText = Property(str, lambda self: self._output_text(), notify=outputChanged)
    outputKind = Property(str, lambda self: self._output_kind(), notify=outputChanged)
    hasOutput = Property(bool, lambda self: self._output is not None, notify=outputChanged)
    outputRunning = Property(bool, lambda self: self._output_running, notify=outputChanged)

    _output_running = False

    def _output_text(self):
        if isinstance(self._output, dict):
            return str(self._output.get('text', ''))
        if self._output is None:
            return ''
        return str(self._output)

    def _output_kind(self):
        if not isinstance(self._output, dict):
            return ''
        kind = self._output.get('kind', '')
        size = self._output.get('size')
        if size is None:
            return kind
        return '%s(%s)' % (kind, size)

    # ───────── 主题 ─────────

    @Slot(result=QObject)
    def themeObject(self):
        return self.theme

    # ───────── 步骤编辑 ─────────

    def _set_dirty(self, dirty=True):
        if self._dirty == dirty:
            return
        self._dirty = dirty
        self.dirtyChanged.emit()

    def _touch_dirty(self, *_args):
        self._set_dirty(True)

    def _on_steps_changed(self):
        self.statsChanged.emit()
        self._sync_to_interface()
        self._set_dirty(True)
        count = self.step_model.count()
        if count == 0:
            self.selectStep(-1)
        elif self._selected >= count:
            self.selectStep(count - 1)

    def _sync_to_interface(self):
        """把步骤写回 TestInterface._steps，让 agent action 与保存逻辑读到最新数据"""
        try:
            self._interface._steps = self.step_model.steps()
        except Exception:
            pass

    def load_from_interface(self):
        """从 TestInterface._steps 读回（打开文件 / 外部修改后刷新）"""
        steps = getattr(self._interface, '_steps', []) or []
        self._scene_name = self._scene_name or os.path.basename(
            getattr(self._interface, '_current_file_path', '') or '')
        self.step_model.set_steps(steps)
        self._set_dirty(False)
        self.sceneNameChanged.emit()
        if self.step_model.count():
            self.selectStep(0)

    # 动作库当前聚焦的动作名（对齐原版：单击只选中，双击才添加）
    libraryPick = Property(str, lambda self: self._library_pick,
                           notify=libraryPickChanged)

    @Slot(str)
    def pickAction(self, name):
        name = str(name or '')
        if name != self._library_pick:
            self._library_pick = name
            self.libraryPickChanged.emit()

    @Slot(str)
    def addAction(self, name):
        if self._running or self._single:
            self._toast('正在运行，先停止再编辑', 'warning')
            return
        index = self.step_model.add_action(str(name or ''))
        if index >= 0:
            self.selectStep(index)
            self._toast('已添加 %s' % name, 'info')

    @Slot(int)
    def removeStep(self, index):
        index = int(index)
        if index < 0 or not self.step_model.remove(index):
            return
        # 删除后把选中行收敛到合法位置：删中间行停在同一位置，删末尾行回退一格
        count = self.step_model.count()
        self.selectStep(min(index, count - 1) if count > 0 else -1)

    @Slot(int)
    def duplicateStep(self, index):
        if self._running or self._single:
            self._toast('正在运行，先停止再编辑', 'warning')
            return
        position = self.step_model.duplicate(int(index))
        if position >= 0:
            self.selectStep(position)
            self._toast('已复制步骤', 'info')

    @Slot(int, int)
    def moveStep(self, index, delta):
        index = int(index)
        delta = int(delta)
        if index < 0 or not self.step_model.move(index, delta):
            return
        self.selectStep(index + delta)

    @Slot()
    def clearSteps(self):
        if not self.step_model.count():
            return
        self.step_model.clear()
        self.selectStep(-1)
        self._toast('已清空步骤', 'info')

    @Slot(int)
    def selectStep(self, index):
        index = int(index)
        if index >= self.step_model.count():
            index = -1
        self._selected = index
        self.selectedIndexChanged.emit()
        self.param_model.set_step(self.step_model.step(index) if index >= 0 else None)
        self.paramChanged.emit()
        if index >= 0:
            step = self.step_model.step(index) or {}
            if step.get('output') is not None or step.get('state') in (STATE_OK, STATE_FAIL):
                self._set_output(step.get('output'), step.get('state') == STATE_OK,
                                 step.get('elapsed', 0), step.get('action', ''))

    @Slot(str, 'QVariant')
    def setParam(self, key, value):
        if self._selected < 0:
            return
        self.step_model.set_param(self._selected, str(key), self._coerce_param(key, value))
        self.param_model.set_step(self.step_model.step(self._selected))
        self.paramChanged.emit()

    def _coerce_param(self, key, value):
        """把 QML 传来的字符串还原成参数声明的类型（int/float/bool/json/list）"""
        spec = _spec_of((self.step_model.step(self._selected) or {}).get('action', ''), str(key))
        ptype = str(spec.get('type', 'str') or 'str')
        if isinstance(value, (int, float, bool)) or value is None:
            return value
        text = '' if value is None else str(value)
        try:
            if ptype in ('int', 'integer'):
                return int(float(text)) if text.strip() else 0
            if ptype in ('float', 'double', 'number'):
                return float(text) if text.strip() else 0.0
            if ptype == 'bool':
                lowered = text.strip().lower()
                return lowered in ('1', 'true', 'yes', 'on', '是', '打开', '开启')
            if ptype in ('json', 'list', 'dict'):
                return json.loads(text) if text.strip() else ([] if ptype == 'list' else {})
        except Exception:
            return text
        return text

    @Slot(str)
    def setDescription(self, text):
        if self._selected >= 0:
            self.step_model.set_description(self._selected, str(text or ''))

    @Slot()
    def resetParams(self):
        if self._selected < 0:
            return
        step = self.step_model.step(self._selected)
        if not step:
            return
        for key in _params_of(step.get('action', '')):
            spec = _spec_of(step.get('action', ''), key)
            default = spec.get('default')
            self.step_model.set_param(self._selected, key, '' if default is None else default)
        self.param_model.set_step(self.step_model.step(self._selected))
        self.paramChanged.emit()
        self._toast('已恢复默认值', 'info')

    @Slot(result=str)
    def param_required_text(self):
        labels = self.param_model.required_labels()
        if not labels:
            return ''
        return '必填 %d 项：%s' % (len(labels), '、'.join(labels))

    # ───────── 动作库 ─────────

    @Slot()
    def refreshActions(self):
        self.action_model.reload()
        self._toast('动作库已刷新', 'success')

    @Slot()
    def refresh_quiet(self):
        """静默刷新：页面首次显示时补一次，不弹提示、不标脏"""
        self.action_model.reload()

    @Slot(str)
    def setActionQuery(self, query):
        self.action_model.set_query(query)

    @Slot(str)
    def toggleCategory(self, category):
        self.action_model.toggle_category(category)

    @Slot(str)
    def toggleGroup(self, plugin_id):
        self.action_model.toggle_group(plugin_id)

    @Slot(str)
    def toggleSection(self, section_key):
        self.action_model.toggle_section(section_key)

    # ───────── 运行 ─────────

    def _set_state(self, state):
        if self._run_state == state:
            return
        self._run_state = state
        self.runStateChanged.emit()

    @Slot(bool)
    def setRunning(self, running):
        """外部驱动的运行状态（例如界面外的回放流程），与 runAll 自动切换一致。"""
        self._set_running(running)

    def _set_running(self, running):
        self._running = bool(running)
        self.busyChanged.emit()
        self._stats_changed()

    def _stats_changed(self):
        self.statsChanged.emit()

    def _set_output(self, output, ok, elapsed_ms=0, action=''):
        self._output = output
        self._output_ok = ok
        self._output_elapsed = int(elapsed_ms or 0)
        self._output_action = action or ''
        self._output_running = False
        self.outputChanged.emit()

    def _toast(self, message, level='info'):
        self.log_model.append(message, level)
        self.toastRequested.emit(str(message), str(level))

    def _match_step(self, action):
        """按顺序找当前步骤行（同名动作按出现顺序推进）"""
        start = max(0, int(self._active_index) + 1) if not self._single else 0
        for i in range(start, self.step_model.count()):
            if (self.step_model.step(i) or {}).get('action') == action:
                return i
        for i in range(self.step_model.count()):
            if (self.step_model.step(i) or {}).get('action') == action:
                return i
        return -1

    @Slot()
    def runAll(self):
        if self._running or self._single:
            return
        if not self.step_model.count():
            self._toast('没有可运行的步骤', 'warning')
            return
        from core.common.test_engine import TestEngine
        engine = TestEngine(self._main_window)
        engine.scenarios = [{
            'name': self._scene_name or '测试流程',
            'description': '',
            'enabled': True,
            'steps': self.step_model.steps(),
        }]
        from plugins.testing.interfaces.test_interface import scenario_defaults
        engine.settings = scenario_defaults()
        engine.settings.update(getattr(self._interface, '_loaded_settings', {}) or {})
        engine.test_started.connect(self._on_scenario_started)
        engine.test_step_started.connect(self._on_step_started)
        engine.test_step_output.connect(self._on_step_output)
        engine.test_step_completed.connect(self._on_step_completed)
        engine.test_completed.connect(self._on_scenario_completed)
        engine.all_tests_completed.connect(self._on_all_completed)
        self._engine = engine
        self._single = False
        self._active_index = -1
        self._pass_count = 0
        self._fail_count = 0
        self._elapsed_ms = 0
        self._started_at = datetime.now()
        self.step_model.reset_states()
        self._set_running(True)
        self._set_state(self.RUN_RUNNING)
        self.log_model.append('开始运行 %d 个步骤' % self.step_model.count(), 'info')
        engine.start_tests()

    @Slot()
    def runStep(self):
        if self._running or self._single:
            return
        index = self._selected
        if index < 0 and self.step_model.count():
            index = 0
        step = self.step_model.step(index)
        if not step:
            self._toast('先选中一个步骤', 'warning')
            return
        from core.common.test_engine import TestEngine
        engine = TestEngine(self._main_window)
        engine.test_step_started.connect(self._on_single_started)
        engine.test_step_output.connect(self._on_step_output)
        engine.test_step_completed.connect(self._on_single_completed)
        engine.test_single_finished.connect(self._on_single_finished)
        self._engine = engine
        self._single = True
        self._single_index = index
        self._output_running = True
        self._output_action = step.get('action', '')
        self.outputChanged.emit()
        self.busyChanged.emit()
        self.step_model.set_state(index, STATE_RUNNING)
        self.log_model.append('只运行第 %d 步：%s' % (index + 1, step.get('action', '')), 'info')
        engine.run_single_step(step)

    @Slot()
    def stop(self):
        if self._engine is None:
            return
        try:
            self._engine.scenarios = []
        except Exception:
            pass
        if self._running:
            self._on_all_completed(self._pass_count, self._pass_count + self._fail_count)
        if self._single:
            self._single = False
            self.busyChanged.emit()
        self._set_state(self.RUN_READY)
        self.log_model.append('已停止', 'warning')

    def _on_scenario_started(self, name):
        self.log_model.append('开始场景：%s' % name, 'info')

    def _on_step_started(self, action, description):
        index = self._match_step(action)
        self._active_index = index
        if index >= 0:
            self.step_model.set_state(index, STATE_RUNNING)
            self.selectStep(index)
        self.log_model.append('▶ %s%s' % (action, (' — ' + description) if description else ''), 'info')
        self._tick_elapsed()

    def _on_single_started(self, action, description):
        # 单步时没有场景推进，_active_index 必须指向被运行的那一行，
        # 否则 _on_step_completed 会把结果写到别的行（或 -1 丢弃）
        index = getattr(self, '_single_index', -1)
        if 0 <= index < self.step_model.count():
            self._active_index = index
            self.step_model.set_state(index, STATE_RUNNING)
        self.log_model.append('▶ %s%s' % (action, (' — ' + description) if description else ''), 'info')

    def _on_step_output(self, action, output):
        index = self._single and getattr(self, '_single_index', -1) or self._active_index
        ok = None
        if 0 <= index < self.step_model.count():
            row = self.step_model.step(index) or {}
            ok = row.get('state') != STATE_FAIL
        self._set_output(output, ok, 0, action)
        kind = self._output_kind()
        self.log_model.append('◀ %s 返回值 %s' % (action, kind or '空'), 'info')

    def _on_step_completed(self, action, description, success):
        index = self._active_index
        row = self.step_model.step(index) if index >= 0 else None
        elapsed = 0
        output = None
        try:
            elapsed = int(self._engine.last_step_elapsed_ms or 0) if self._engine else 0
            output = self._engine.last_step_output if self._engine else None
            error = self._engine.last_step_message if self._engine else ''
        except Exception:
            error = ''
        if index >= 0:
            self.step_model.set_result(index, success, elapsed, error, output)
        if success:
            self._pass_count += 1
            self.log_model.append('✓ %s（%dms）' % (action, elapsed), 'success')
        else:
            self._fail_count += 1
            self.log_model.append('✗ %s：%s' % (action, error or '执行失败'), 'error')
        self._set_output(output, success, elapsed, action)
        self._tick_elapsed()

    def _on_single_completed(self, action, description, success):
        self._on_step_completed(action, description, success)

    def _on_single_finished(self, success):
        self._single = False
        self.busyChanged.emit()
        self._tick_elapsed()
        if success:
            self.log_model.append('单步运行通过（%dms）' % self._elapsed_ms, 'success')
            self._toast('单步运行通过', 'success')
        else:
            self.log_model.append('单步运行失败', 'error')
            self._toast('单步运行失败，原因见日志', 'error')

    def _on_scenario_completed(self, name, success, message):
        self.log_model.append('场景 %s：%s — %s' % (name, '通过' if success else '失败', message),
                              'success' if success else 'error')

    def _on_all_completed(self, success_count, total_count):
        self._set_running(False)
        failed = self._fail_count
        self._set_state(self.RUN_FAILED if failed else self.RUN_PASSED)
        self._tick_elapsed()
        self.log_model.append('运行结束：通过 %d，失败 %d，耗时 %dms'
                              % (self._pass_count, failed, self._elapsed_ms),
                              'success' if not failed else 'error')

    def _tick_elapsed(self):
        if self._started_at is not None:
            self._elapsed_ms = int((datetime.now() - self._started_at).total_seconds() * 1000)
        self.statsChanged.emit()

    # ───────── 文件 ─────────

    @Slot()
    def newScene(self):
        if self.step_model.count() and self._dirty:
            from core.common.widgets.qml_confirm_dialog import ask
            if not ask(self._interface, '新建', '当前步骤未保存，确定清空？', ok_text='清空'):
                return
        self.step_model.clear()
        self.selectStep(-1)
        self.log_model.clear()
        self._scene_name = ''
        self._interface._current_file_path = None
        self._interface._loaded_scenarios = []
        self._set_dirty(False)
        self.sceneNameChanged.emit()
        self._set_state(self.RUN_READY)
        self._pass_count = self._fail_count = self._elapsed_ms = 0
        self._set_output(None, None)
        self._stats_changed()

    @Slot()
    def openFile(self):
        from plugins.testing.interfaces.test_interface import _scenario_config_dir
        from PySide6.QtWidgets import QFileDialog
        path, _ = QFileDialog.getOpenFileName(
            self._interface, '打开测试流程', _scenario_config_dir(),
            'JSON 流程 (*.json);;所有文件 (*)')
        if not path:
            return
        self._interface._load_json_config(path)
        self._scene_name = os.path.splitext(os.path.basename(path))[0]
        self.load_from_interface()
        self.sceneNameChanged.emit()
        self.log_model.append('已打开 %s（%d 步）' % (path, self.step_model.count()), 'success')

    @Slot()
    def save(self):
        path = getattr(self._interface, '_current_file_path', None)
        if not path:
            self.saveAs()
            return
        self._save_to(path)

    @Slot()
    def saveAs(self):
        from plugins.testing.interfaces.test_interface import _scenario_config_dir, scenario_file_name
        from PySide6.QtWidgets import QFileDialog
        suggested = os.path.join(_scenario_config_dir(),
                                 scenario_file_name(self._scene_name or '流程'))
        path, _ = QFileDialog.getSaveFileName(
            self._interface, '保存测试流程', suggested, 'JSON 流程 (*.json)')
        if not path:
            return
        if not path.lower().endswith('.json'):
            path += '.json'
        self._scene_name = os.path.splitext(os.path.basename(path))[0]
        self.sceneNameChanged.emit()
        self._save_to(path)

    def _save_to(self, path):
        self._sync_to_interface()
        try:
            self._interface._current_file_path = path
            data = self._interface.get_current_recipe_data()
            with open(path, 'w', encoding='utf-8') as fh:
                json.dump(data, fh, ensure_ascii=False, indent=2)
        except Exception as exc:
            self._toast('保存失败：%s' % exc, 'error')
            return
        self._set_dirty(False)
        self.log_model.append('已保存到 %s' % path, 'success')
        self._toast('已保存 %s' % os.path.basename(path), 'success')

    @Slot()
    def toggleRecord(self):
        """录制/停止录制（复用 TestInterface 的录制逻辑）"""
        handler = getattr(self._interface, '_record_steps', None)
        if handler is None:
            self._toast('当前界面不支持录制', 'warning')
            return
        result = handler() or {}
        status = result.get('status', '')
        if status == 'recording':
            self._toast('开始录制：%s' % result.get('name', ''), 'info')
        elif status == 'saved':
            self._interface._load_json_config(result.get('path', ''))
            path = result.get('path', '')
            self._scene_name = os.path.splitext(os.path.basename(path))[0]
            self.sceneNameChanged.emit()
            self.load_from_interface()
            self._toast('录制完成：%d 步' % result.get('steps', 0), 'success')
        elif status == 'empty':
            self._toast('录制为空', 'warning')

    @Slot()
    def replayFile(self):
        handler = getattr(self._interface, '_on_replay', None)
        if handler is None:
            return
        handler()
        self.load_from_interface()

    # ───────── 配方管理（RecipeDialog.qml） ─────────

    def _recipe_manager(self):
        return getattr(self._interface, 'recipe_manager', None)

    @Slot()
    def openRecipe(self):
        """打开配方对话框：先把 flow_configs/scenario_*.json 的清单读进来"""
        self.refreshRecipes()
        self._recipe_name = ''
        self._recipe_desc = ''
        self._recipe_open = True
        self.recipeChanged.emit()

    @Slot()
    def closeRecipe(self):
        if self._recipe_open:
            self._recipe_open = False
            self.recipeChanged.emit()

    @Slot()
    def refreshRecipes(self):
        manager = self._recipe_manager()
        try:
            names = list(manager.get_recipe_list()) if manager is not None else []
        except Exception:  # noqa: BLE001
            names = []
        self._recipes = [str(name) for name in names]
        self.recipeChanged.emit()

    @Slot(str)
    def selectRecipe(self, name):
        self._recipe_name = str(name or '')
        self._recipe_desc = ''
        manager = self._recipe_manager()
        if manager is not None and self._recipe_name:
            try:
                data = manager.load_recipe(self._recipe_name) or {}
            except Exception:  # noqa: BLE001
                data = {}
            scenarios = data.get('test_scenarios', []) or []
            steps = sum(len(item.get('steps', []) or []) for item in scenarios)
            if scenarios:
                self._recipe_desc = '%d 个场景，共 %d 个步骤' % (len(scenarios), steps)
        self.recipeChanged.emit()

    @Slot(str)
    def saveRecipe(self, name):
        """把当前步骤存成配方（名称缺 test_ 前缀时由 manager 补）"""
        manager = self._recipe_manager()
        recipe_name = str(name or '').strip()
        if manager is None or not recipe_name:
            self._toast('请先填写配方名称', 'warning')
            return
        self._sync_to_interface()
        try:
            ok = manager.save_recipe(recipe_name, self._interface.get_current_recipe_data())
        except Exception as exc:  # noqa: BLE001
            self._toast('保存配方失败：%s' % exc, 'error')
            return
        if not ok:
            self._toast('保存配方失败', 'error')
            return
        self.refreshRecipes()
        self.selectRecipe(recipe_name)
        self._toast('已保存配方 %s' % recipe_name, 'success')

    @Slot()
    def loadRecipe(self):
        manager = self._recipe_manager()
        if manager is None or not self._recipe_name:
            self._toast('请先选择配方', 'warning')
            return
        try:
            data = manager.load_recipe(self._recipe_name) or {}
        except Exception as exc:  # noqa: BLE001
            self._toast('加载配方失败：%s' % exc, 'error')
            return
        if not data:
            self._toast('加载配方失败', 'error')
            return
        self._interface.apply_recipe(data)
        self.load_from_interface()
        self._toast('已加载配方 %s' % self._recipe_name, 'success')
        self.closeRecipe()

    @Slot()
    def deleteRecipe(self):
        from core.common.widgets.qml_confirm_dialog import ask
        manager = self._recipe_manager()
        if manager is None or not self._recipe_name:
            self._toast('请先选择配方', 'warning')
            return
        if not ask(self._interface, '确认删除',
                   '确定要删除配方 "%s" 吗？' % self._recipe_name,
                   ok_text='确定删除', danger=True):
            return
        try:
            ok = manager.delete_recipe(self._recipe_name)
        except Exception as exc:  # noqa: BLE001
            self._toast('删除配方失败：%s' % exc, 'error')
            return
        if not ok:
            self._toast('删除配方失败', 'error')
            return
        self._recipe_name = ''
        self._recipe_desc = ''
        self.refreshRecipes()
        self._toast('配方已删除', 'success')

    @Slot()
    def exportRecipe(self):
        from PySide6.QtWidgets import QFileDialog
        manager = self._recipe_manager()
        if manager is None or not self._recipe_name:
            self._toast('请先选择配方', 'warning')
            return
        path, _filter = QFileDialog.getSaveFileName(
            self._interface, '导出配方', '%s.json' % self._recipe_name,
            'JSON 文件 (*.json);;所有文件 (*)')
        if not path:
            return
        if not path.lower().endswith('.json'):
            path += '.json'
        try:
            ok = manager.export_recipe(self._recipe_name, path)
        except Exception as exc:  # noqa: BLE001
            self._toast('导出配方失败：%s' % exc, 'error')
            return
        self._toast('已导出 %s' % os.path.basename(path) if ok else '导出配方失败',
                    'success' if ok else 'error')

    @Slot()
    def importRecipe(self):
        from PySide6.QtWidgets import QFileDialog
        manager = self._recipe_manager()
        if manager is None:
            return
        path, _filter = QFileDialog.getOpenFileName(
            self._interface, '导入配方', '', 'JSON 文件 (*.json);;所有文件 (*)')
        if not path:
            return
        try:
            imported = manager.import_recipe(path)
        except Exception as exc:  # noqa: BLE001
            self._toast('导入配方失败：%s' % exc, 'error')
            return
        if not imported:
            self._toast('导入配方失败', 'error')
            return
        self.refreshRecipes()
        self.selectRecipe(imported)
        self._toast('已导入配方 %s' % imported, 'success')

    recipeOpen = Property(bool, lambda self: self._recipe_open, notify=recipeChanged)
    recipes = Property('QVariantList', lambda self: list(self._recipes), notify=recipeChanged)
    recipeName = Property(str, lambda self: self._recipe_name, notify=recipeChanged)
    recipeDesc = Property(str, lambda self: self._recipe_desc, notify=recipeChanged)

    def _selected_step_value(self, key, fallback_to_category=False):
        """选中步骤的某个字段（供 Inspector 标题区绑定）"""
        step = self.step_model.step(self._selected) if self._selected >= 0 else None
        if not step:
            return ''
        if fallback_to_category:
            return str(step.get('category') or _category_of(step.get('action', '')))
        return str(step.get(key, '') or '')

    @Slot()
    def expandAllCategories(self):
        self.action_model.expand_all()

    @Slot()
    def collapseAllCategories(self):
        self.action_model.collapse_all()

    @Slot(str)
    def pickPath(self, key):
        """路径类参数：弹系统文件选择框"""
        if self._selected < 0:
            return
        from PySide6.QtWidgets import QFileDialog
        start = str(self.step_model.step(self._selected).get(key, '') or '')
        parent = self._interface.window() if self._interface is not None else None
        path, _filter = QFileDialog.getOpenFileName(parent, '选择文件', start)
        if path:
            self.step_model.set_param(self._selected, str(key), path)
            self.param_model.set_step(self.step_model.step(self._selected))

    @Slot(result=str)
    def copyOutput(self):
        return self._output_text()

    @Slot(result=str)
    def selectedStepJson(self):
        step = self.step_model.step(self._selected)
        if not step:
            return ''
        return json.dumps(step, ensure_ascii=False, indent=2)


def create_bridge(interface):
    """便捷构造"""
    return TestQmlBridge(interface)
