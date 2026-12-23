# SPDX-License-Identifier: MIT
"""「设置」页的 QML 外观（编辑器外壳 + schema 驱动的设置表单）。

设计取舍：
  * 分组与页面清单来自 core.json 的 schema + 插件 config.json，本页不建任何
    QWidget 控件，界面全部由 ConfigPage.qml 渲染。
  * 编辑即保存：改一个值就写回 settings/PluginConfig。
  * 需要副作用的动作（写项目设置、通知标注界面刷新）走 core/view/config_actions，
    不依赖任何控件，也没有「经典界面」回退入口。
"""

import os

from PySide6.QtCore import Property, QObject, Qt, Signal, Slot
from PySide6.QtWidgets import QVBoxLayout

from core.common.plugin_config import PluginConfig
from core.common.settings import settings
from core.common.widgets.base import Interface
from core.qml_support import DictListModel, QmlHost, ThemeBridge

from . import config_actions, config_catalog, format_choices, model_choices

_ROLE = Qt.ItemDataRole.UserRole

# 开发示例插件：默认关闭；禁用且未加载时从普通插件列表隐藏（列表会标注
# 已启用的这类插件）。开发者/QA 可设 VISIONMIND_DEV_PLUGINS=1 查看全部。
# 自动化测试（testing）不在此列：它是内置功能插件，即使被禁用也要在「已安装
# 插件」中列出并显示为未启用，用户才能直接在界面里重新启用它。
DEV_PLUGIN_LABELS = {
    'hello_demo': '开发示例',
    'example_model': '开发示例',
    'example_task': '开发示例',
}


def _show_dev_plugins() -> bool:
    return os.environ.get('VISIONMIND_DEV_PLUGINS', '').strip().lower() in (
        '1', 'true', 'yes', 'on')


def _browse_directory(parent, start):
    """只弹出目录选择框（取消返回空串，不回落文件选择框）。"""
    from PySide6.QtWidgets import QFileDialog
    return QFileDialog.getExistingDirectory(
        parent, '选择目录', start, QFileDialog.Option.ShowDirsOnly)


def _browse_file(parent, start):
    """弹出单文件选择框（取消返回空串）。"""
    from PySide6.QtWidgets import QFileDialog
    path, _ = QFileDialog.getOpenFileName(parent, '选择文件', start)
    return path


def _index_of(values, target):
    try:
        return list(values or []).index(target)
    except (ValueError, TypeError):
        return -1


def _port_open(host, port, timeout=0.05):
    """毫秒级的端口探测：只判断本机端口是否有服务在听，不做 HTTP。"""
    import socket

    try:
        port = int(port)
    except (TypeError, ValueError):
        return False
    if not host or not port:
        return False
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(timeout)
            return sock.connect_ex((host, port)) == 0
    except OSError:
        return False

# 键分组、分组顺序、页面来源都只有一份：core/view/config_catalog.py
# 这里保留别名是为了让页面内部的判断读起来短一些，且与 catalog 同源。
_PANEL_PAGES = config_catalog.PANEL_PAGE_IDS
# 权重/ONNX 路径不再单列：每个模型卡展开后就能设置自己的文件（模型管理页）


class _RowsModel(DictListModel):
    """设置项（一行一个键）。"""

    _roles = {
        _ROLE + 1: 'rkey',
        _ROLE + 2: 'rtitle',
        _ROLE + 3: 'rdesc',
        _ROLE + 4: 'rkind',
        _ROLE + 5: 'rvalue',
        _ROLE + 6: 'roptions',
        _ROLE + 7: 'rmin',
        _ROLE + 8: 'rmax',
        _ROLE + 9: 'rsection',
        _ROLE + 10: 'rmono',
        _ROLE + 11: 'rindex',
    }


class _NavModel(DictListModel):
    """左导航（分组标题 + 页面按钮合并成一个扁平列表）。"""

    _roles = {
        _ROLE + 1: 'nid',
        _ROLE + 2: 'ntitle',
        _ROLE + 3: 'nkind',
        _ROLE + 4: 'ndesc',
        _ROLE + 5: 'ncollapsed',
        _ROLE + 6: 'nsrc',
        _ROLE + 7: 'ncount',
    }


class _SectionsModel(DictListModel):
    """设置分组卡片（一个 section 一项，字段放在 sfields 里）。

    原版配置页的视觉单元是「分组卡片」而不是扁平的行：每张卡片有 40px 的
    可折叠卡头，卡片里每一项之间用 1px 分隔线。QML 用 ListView 渲染卡片、
    卡片内部用 Repeater 渲染 sfields，才能做到和原版一致的圆角与分隔线。
    """

    _roles = {
        _ROLE + 1: 'sid',
        _ROLE + 2: 'stitle',
        _ROLE + 3: 'sdesc',
        _ROLE + 4: 'scollapsed',
        _ROLE + 5: 'sfields',
    }


class _PluginsModel(DictListModel):
    """已安装插件（插件管理页）。"""

    _roles = {
        _ROLE + 1: 'pid',
        _ROLE + 2: 'pname',
        _ROLE + 3: 'pdesc',
        _ROLE + 4: 'penabled',
        _ROLE + 5: 'ploaded',
        _ROLE + 6: 'psource',
        _ROLE + 7: 'pversion',
        _ROLE + 8: 'pcontrib',
    }


# 语义值与候选文案的对应（theme 的 schema 值是 light/dark，候选是中文）
_VALUE_ALIASES = {'light': '亮色主题', 'dark': '暗色主题',
                  'Light': '亮色主题', 'Dark': '暗色主题'}


def _kind_of(item, key):
    """把 schema 的 type 归一成 QML 认识的控件类型。"""
    setting_type = (item.get('type') or 'string').lower()
    options = [str(o) for o in (item.get('options') or [])]
    if setting_type == 'bool':
        return 'bool'
    if setting_type == 'combo':
        if options and set(options) <= {'打开', '关闭'}:
            return 'bool'
        return 'combo'
    if setting_type == 'int':
        return 'int'
    if setting_type == 'float':
        return 'float'
    if any(token in key for token in ('_path', '_dir', 'dir_', 'root')):
        return 'path'
    return 'string'


def _value_of(item, key):
    """读当前值，并转成 QML 侧好用的原始类型。"""
    kind = _kind_of(item, key)
    raw = settings.get(key, item.get('value', item.get('default')))
    if kind == 'bool':
        if isinstance(raw, bool):
            return raw
        return str(raw) in ('打开', '打开/关闭', 'True', 'true', '1')
    if kind == 'int':
        try:
            return int(raw)
        except (TypeError, ValueError):
            return int(item.get('min') or 0)
    if kind == 'float':
        try:
            return float(raw)
        except (TypeError, ValueError):
            return float(item.get('min') or 0.0)
    if raw is None:
        return ''
    return str(raw)


def _coerce(kind, value):
    if kind == 'bool':
        return bool(value)
    if kind == 'int':
        try:
            return int(float(value))
        except (TypeError, ValueError):
            return 0
    if kind == 'float':
        try:
            return float(value)
        except (TypeError, ValueError):
            return 0.0
    return '' if value is None else str(value)


class ConfigBridge(QObject):
    """设置页与 QML 之间的桥。"""

    pageChanged = Signal()
    statusChanged = Signal()
    panelChanged = Signal()   # 专用面板（项目设置 / 快捷键 / AI 提供商 / 远程服务器）的数据变了
    _localDone = Signal(bool, str)   # 本机服务端启动线程的回调（成功, 提示文本）
    providerModelsFetched = Signal(str, str)   # (请求键, JSON: {ok,message,models})
    pendingDisableChanged = Signal()  # 需要用户确认「强制停用」的插件变了

    def __init__(self, page):
        super().__init__(page)
        self._page = page
        self._nav = _NavModel(self)
        self._rows = _RowsModel(self)
        self._sections = _SectionsModel(self)
        self._plugins = _PluginsModel(self)
        self._catalog = []      # [{id,group,title,desc,items}]
        self._current = ''
        self._search = ''
        self._search_hits = {}   # {page_id: 命中字段数}，搜索时给导航与空态用
        self._status = ''
        # 被依赖挡住即时卸载时，暂存待确认的插件（QML 弹二次确认）
        self._pending_disable_id = ''
        self._pending_disable_text = ''
        self._collapsed_sections = set()   # 被折叠的卡片 id
        self._collapsed_groups = set()     # 被折叠的导航分组标题
        self._mcp_running = False          # 探活结果缓存：getter 里绝不做网络/IO
        self._mcp_text = 'MCP 服务未启动'
        # 专用面板缓存（getter 只读缓存，读取成本都在 reloadPanels 里）
        self._project_names = []
        self._project_current = ''
        self._task_types = []
        self._cur_task = ''
        self._formats = []
        self._cur_format = ''
        self._roi = ['', '', '', '']
        self._categories = []
        self._prompts = []
        self._examples = []
        self._shortcut_groups = []
        self._providers = []
        # 远程服务器面板的缓存（getter 只读缓存，读取成本都在 reloadServers 里）
        self._servers = []
        self._servers_summary = ''
        self._servers_hint = ''
        self._local_text = '本机服务器：状态未知'
        self._local_running = False
        self._local_busy = False
        self._localDone.connect(self._on_local_done)
        self._build_catalog()
        self._nav.set_rows(self._nav_rows())
        self.selectPage(self._first_page_id())

    # ── 属性 ──
    def get_nav(self):
        return self._nav

    nav = Property(QObject, get_nav, constant=True)

    def get_rows(self):
        return self._rows

    rows = Property(QObject, get_rows, constant=True)

    def get_sections(self):
        return self._sections

    sections = Property(QObject, get_sections, constant=True)

    def get_plugins(self):
        return self._plugins

    plugins = Property(QObject, get_plugins, constant=True)

    @Property(str, notify=pageChanged)
    def pageTitle(self):
        entry = self._entry()
        return entry.get('title', '') if entry else ''

    @Property(str, notify=pageChanged)
    def pageDesc(self):
        entry = self._entry()
        return entry.get('desc', '') if entry else ''

    @Property(str, notify=pageChanged)
    def currentPage(self):
        return self._current

    @Property(bool, notify=pageChanged)
    def isPluginPage(self):
        return self._current == 'plugins_toggle'

    @Property(bool, notify=pageChanged)
    def isMcpPage(self):
        return self._current == 'ai_mcp'

    @Property(bool, notify=statusChanged)
    def busy(self):
        return False

    @Property(str, notify=statusChanged)
    def statusText(self):
        return self._status

    @Property(str, notify=pendingDisableChanged)
    def pendingDisableId(self):
        return self._pending_disable_id

    @Property(str, notify=pendingDisableChanged)
    def pendingDisableText(self):
        return self._pending_disable_text

    @Property(str, notify=pageChanged)
    def searchText(self):
        return self._search

    @Property(bool, notify=pageChanged)
    def navEmpty(self):
        """搜索中没有任何页面命中（QML 在导航区显示占位提示）。"""
        return bool(self._search.strip()) and not self._search_hits

    @Property(bool, notify=pageChanged)
    def isEmpty(self):
        rows = self._sections.rows() if hasattr(self._sections, 'rows') else []
        return not any((section.get('sfields') or []) for section in rows)

    @Property(str, notify=statusChanged)
    def mcpText(self):
        return self._mcp_text

    @Property(bool, notify=statusChanged)
    def mcpRunning(self):
        # 只读缓存：QML 绑定会在每次刷新/输入变化时求值，这里做 HTTP 探活会卡住 GUI
        # （实测 launcher.status() 里 urlopen 超时 2.4 秒，点一下输入框就冻结）。
        return self._mcp_running

    def _refresh_mcp_state(self):
        """刷新 MCP 运行状态缓存：只做一次毫秒级端口探测。"""
        running, text = False, 'MCP 服务未启动'
        try:
            host = str(settings.get('mcp_core_host') or '127.0.0.1')
            port = int(settings.get('mcp_core_port') or 0)
            running = _port_open(host, port)
            if running:
                text = 'MCP 服务运行中：http://%s:%s' % (host, port)
        except Exception as exc:  # noqa: BLE001
            text = 'MCP 状态不可用：%s' % exc
        changed = (running != self._mcp_running) or (text != self._mcp_text)
        self._mcp_running, self._mcp_text = running, text
        if changed:
            self.statusChanged.emit()

    # ── 目录 ──
    def _build_catalog(self):
        """设置页目录的唯一来源是 core/view/config_catalog.py。

        这里只负责把「当前 schema / 模型角色 / 已装插件」喂进去；分组、页序、
        来源标注全部由 catalog 决定，QWidget 版同样读它，两版不再各写一遍。
        """
        # 模型/格式下拉的候选来自实时注册表（model_choices / format_choices），
        # schema 里的 options 只是兜底
        self._catalog = config_catalog.build(
            format_choices.apply(model_choices.apply(settings.get_schema() or [])),
            roles=self._model_roles(),
            plugins=self._plugin_infos(),
        )

    @staticmethod
    def _model_roles():
        try:
            from core import model_api
            return list(model_api.list_roles())
        except Exception:  # noqa: BLE001
            from core.model_api import BUILTIN_ROLE_SPECS
            return list(BUILTIN_ROLE_SPECS)

    def _plugin_infos(self):
        """已加载且目录存在的插件（供插件配置页生成）。"""
        manager = getattr(self._page, 'plugin_manager', None)
        if manager is None:
            return []
        try:
            infos = manager.get_plugin_list()
        except Exception:  # noqa: BLE001
            return []
        plugins = []
        for info in infos:
            if not info.get('loaded'):
                continue
            path = info.get('path') or ''
            if not path or not os.path.isdir(path):
                continue
            plugins.append({
                'id': info.get('id') or '',
                'name': info.get('name') or info.get('id') or '',
                'path': path,
                'loaded': True,
            })
        return plugins

    def _plugin_dirs(self):
        """{plugin_id: 插件目录}，来源是插件管理器（没有管理器时为空）。"""
        return {p['id']: p['path'] for p in self._plugin_infos()}

    def _nav_rows(self):
        """左侧导航行。搜索中只保留有命中的页面，并忽略分组折叠状态。"""
        query = self._search.strip()
        hits = self._search_hits if query else {}
        entries = [e for e in self._catalog if not query or hits.get(e['id'], 0) > 0]
        counts = {}
        for entry in entries:
            gid = entry.get('group_id') or entry['group']
            counts[gid] = counts.get(gid, 0) + 1
        rows = []
        last_group = None
        for entry in entries:
            group = entry['group']
            if group != last_group:
                rows.append({'nid': '', 'ntitle': group, 'nkind': 'group',
                             'ndesc': '', 'nsrc': '',
                             'ncount': counts.get(entry.get('group_id') or group, 0),
                             'ncollapsed': False})
                last_group = group
            if not query and group in self._collapsed_groups:
                continue
            rows.append({'nid': entry['id'], 'ntitle': entry['title'],
                         'nkind': 'page',
                         'ndesc': entry.get('desc', ''),
                         'nsrc': entry.get('source_label', ''),
                         'ncount': 0, 'ncollapsed': False})
        return rows

    def _entry(self):
        for entry in self._catalog:
            if entry['id'] == self._current:
                return entry
        return None

    def _first_page_id(self):
        return self._catalog[0]['id'] if self._catalog else ''

    def _plugin_value(self, plugin_id, key, default):
        if plugin_id == 'annotation':
            return settings.get(key, default)
        path = self._plugin_dirs().get(plugin_id)
        if not path:
            return default
        try:
            return PluginConfig(path).get(key, default)
        except Exception:  # noqa: BLE001
            return default

    def _save_plugin_value(self, plugin_id, key, value):
        if plugin_id == 'annotation':
            settings.set(key, value)
            return
        path = self._plugin_dirs().get(plugin_id)
        if not path:
            return
        try:
            config = PluginConfig(path)
            config.set(key, value)
            config.save()
        except Exception as exc:  # noqa: BLE001
            print('[ConfigQml] 保存插件配置 %s.%s 失败: %s' % (plugin_id, key, exc))

    def _sections_of(self, entry):
        """把当前页的字段按 section 收成卡片（一个 section 一张卡）。"""
        rows = self._matching_rows(self._rows_of(entry))
        if not rows:
            return []
        cards = []
        index = {}
        for row in rows:
            title = row.get('rsection') or (entry.get('title') or '设置')
            sid = '%s#%s' % (entry.get('id', ''), title)
            card = index.get(sid)
            if card is None:
                card = {'sid': sid, 'stitle': title,
                        'sdesc': row.get('rsdesc') or entry.get('desc', ''),
                        'scollapsed': sid in self._collapsed_sections,
                        'sfields': []}
                index[sid] = card
                cards.append(card)
            card['sfields'].append(row)
        return cards

    def _rebuild_rows(self):
        """重建字段行与卡片（搜索词变化时卡片只剩命中的字段）。"""
        entry = self._entry()
        rows = self._matching_rows(self._rows_of(entry)) if entry else []
        self._rows.set_rows(rows)
        self._sections.set_rows(self._sections_of(entry) if entry else [])
        self._refresh_search_hits()

    def _page_hit_count(self, entry):
        """某页的搜索命中数。

        只匹配条目的 key/title/description（与 QWidget 版 SettingControl.filter_text
        一致），不读取运行值——否则每次按键都要对每页每个字段查一次模型状态。
        专用面板页（项目设置/快捷键/AI 提供商/远程服务器）没有 items，按页标题匹配。
        """
        query = self._search.strip().lower()
        if not query:
            return 0
        count = 0
        for item in entry.get('items') or []:
            key = str(item.get('key') or '')
            if not key:
                continue
            blob = ' '.join((key, str(item.get('title') or key),
                             str(item.get('description') or ''))).lower()
            if query in blob:
                count += 1
        if not count and entry.get('id') in _PANEL_PAGES:
            blob = ' '.join((str(entry.get('title') or ''),
                             str(entry.get('desc') or ''))).lower()
            if query in blob:
                count = 1
        return count

    def _refresh_search_hits(self):
        """刷新 {page_id: 命中字段数}；不搜索时清空。"""
        query = self._search.strip()
        if not query:
            self._search_hits = {}
            return
        hits = {}
        for entry in self._catalog:
            count = self._page_hit_count(entry)
            if count:
                hits[entry['id']] = count
        self._search_hits = hits

    def _first_hit_page_id(self):
        """按目录顺序返回第一个有命中的页面 id（无命中返回空串）。"""
        for entry in self._catalog:
            if entry['id'] in self._search_hits:
                return entry['id']
        return ''

    @Slot(str)
    def toggleSection(self, section_id):
        """折叠/展开一张分组卡片（搜索中不折叠，避免看不到命中项）。"""
        if not section_id or self._search.strip():
            return
        if section_id in self._collapsed_sections:
            self._collapsed_sections.discard(section_id)
        else:
            self._collapsed_sections.add(section_id)
        entry = self._entry()
        self._sections.set_rows(self._sections_of(entry) if entry else [])
        self.pageChanged.emit()

    @Slot(str)
    def toggleGroup(self, group_title):
        """折叠/展开左侧导航的一个分组（与原版分类树一致）。"""
        if not group_title:
            return
        if group_title in self._collapsed_groups:
            self._collapsed_groups.discard(group_title)
        else:
            self._collapsed_groups.add(group_title)
        self._nav.set_rows(self._nav_rows())
        self.pageChanged.emit()

    def _rows_of(self, entry):
        rows = []
        plugin_id = entry.get('owner') or ''
        for item in entry.get('items') or []:
            key = str(item.get('key') or '')
            if not key:
                continue
            kind = _kind_of(item, key)
            if plugin_id:
                raw = self._plugin_value(plugin_id, key,
                                         item.get('value', item.get('default')))
                if kind == 'bool' and not isinstance(raw, bool):
                    raw = str(raw) in ('打开', 'True', 'true', '1')
                elif kind == 'int':
                    try:
                        raw = int(raw)
                    except (TypeError, ValueError):
                        raw = int(item.get('default') or 0)
                elif kind == 'float':
                    try:
                        raw = float(raw)
                    except (TypeError, ValueError):
                        raw = float(item.get('default') or 0.0)
                elif raw is None:
                    raw = ''
                elif kind in ('combo', 'string', 'path'):
                    raw = str(raw)
                value = raw
            else:
                value = _value_of(item, key)
            options = [str(o) for o in (item.get('options') or [])]
            if kind == 'combo' and str(value) not in options:
                # 当前值不在候选里（插件被停用后旧值残留等）时补进列表，
                # 否则下拉会静默显示成第一项，用户会以为配置被改掉了。
                # 能被语义别名解释的值（theme 的 light/dark）不补，避免多出一项英文。
                if str(value).strip() and not _VALUE_ALIASES.get(str(value)):
                    options = options + [str(value)]
            # 该行是模型下拉、但当前值已不可用（类型未注册/未选中）时，界面上
            # 标一个灰色「不可用」，避免它看起来和正常模型一样可选。
            runavailable = False
            try:
                status = model_choices.key_status(key)
                if status.get('role'):
                    if not status.get('available'):
                        runavailable = True
                    else:
                        cand = model_choices.choices_for(status['role'])
                        runavailable = bool(cand) and str(value) not in cand
                else:
                    # 导出格式/任务类型下拉：格式插件被停用后旧值同样要标不可用
                    fmt_status = format_choices.key_status(key)
                    if fmt_status.get('kind') and not fmt_status.get('available'):
                        runavailable = True
            except Exception:  # noqa: BLE001
                runavailable = False
            row = {
                'rkey': key,
                'rtitle': str(item.get('title') or key),
                'rdesc': str(item.get('description') or ''),
                'rkind': kind,
                'rvalue': value,
                'roptions': options,
                'rindex': self._combo_index(item, kind, value, options),
                'rmin': float(item.get('min')) if item.get('min') is not None else 0.0,
                'rmax': float(item.get('max')) if item.get('max') is not None else 0.0,
                # 一页多卡：模型配置页里每个角色一张卡片，条目自带 section；
                # 其它页没有 section 字段，回落到页面标题（仍是单卡）。
                'rsection': str(item.get('section') or entry.get('title') or ''),
                'rsdesc': str(item.get('section_desc') or ''),
                'rmono': kind in ('path', 'int', 'float'),
                'runavailable': runavailable,
            }
            rows.append(row)
        return rows

    @staticmethod
    def _combo_index(item, kind, value, options=None):
        """combo 当前值在候选里的下标；值不是候选时按语义/默认值兜底。

        回归背景：theme 的 schema 值是 light/dark，而候选写的是「亮色主题/暗色主题」，
        直接 indexOf('light') 会得到 -1（旧 QWidget 版因此常年显示成第一项）。
        """
        if kind != 'combo':
            return 0
        if options is None:
            options = [str(o) for o in (item.get('options') or [])]
        else:
            options = [str(o) for o in options]
        text = str(value)
        if text in options:
            return options.index(text)
        alias = _VALUE_ALIASES.get(text)
        if alias and alias in options:
            return options.index(alias)
        default = str(item.get('default') or '')
        if default in options:
            return options.index(default)
        return 0

    def _matching_rows(self, rows):
        query = self._search.strip().lower()
        if not query:
            return rows
        hits = []
        for row in rows:
            blob = ' '.join(str(row.get(k, '')) for k in ('rkey', 'rtitle', 'rdesc')).lower()
            if query in blob:
                hits.append(row)
        return hits

    # ── 专用面板（项目设置 / 快捷键 / AI 提供商）──
    def get_isProjectPage(self):
        return self._current == 'project'

    isProjectPage = Property(bool, get_isProjectPage, notify=pageChanged)

    def get_isShortcutsPage(self):
        return self._current == 'shortcuts'

    isShortcutsPage = Property(bool, get_isShortcutsPage, notify=pageChanged)

    def get_isProvidersPage(self):
        return self._current == 'ai_providers'

    isProvidersPage = Property(bool, get_isProvidersPage, notify=pageChanged)

    def get_isCustomPanel(self):
        return self._current in _PANEL_PAGES

    isCustomPanel = Property(bool, get_isCustomPanel, notify=pageChanged)

    def get_isRemoteServersPage(self):
        return self._current == 'remote_servers'

    isRemoteServersPage = Property(bool, get_isRemoteServersPage, notify=pageChanged)

    projectNames = Property('QVariantList', lambda self: self._project_names, notify=panelChanged)
    currentProject = Property(str, lambda self: self._project_current, notify=panelChanged)
    taskTypes = Property('QVariantList', lambda self: self._task_types, notify=panelChanged)
    currentTask = Property(str, lambda self: self._cur_task, notify=panelChanged)
    exportFormats = Property('QVariantList', lambda self: self._formats, notify=panelChanged)
    currentFormat = Property(str, lambda self: self._cur_format, notify=panelChanged)
    roiValues = Property('QVariantList', lambda self: self._roi, notify=panelChanged)
    projectCategories = Property('QVariantList', lambda self: self._categories, notify=panelChanged)
    projectPrompts = Property('QVariantList', lambda self: self._prompts, notify=panelChanged)
    projectExamples = Property('QVariantList', lambda self: self._examples, notify=panelChanged)
    shortcutGroups = Property('QVariantList', lambda self: self._shortcut_groups, notify=panelChanged)
    providers = Property('QVariantList', lambda self: self._providers, notify=panelChanged)
    # 下拉框用平面字符串 + 选中索引：QML 里不必再写 JS 映射，索引在 Python 侧算好
    taskTypeNames = Property('QVariantList',
                             lambda self: [t.get('name') or t.get('id') for t in self._task_types],
                             notify=panelChanged)
    projectIndex = Property(int, lambda self: _index_of(self._project_names, self._project_current),
                            notify=panelChanged)
    taskTypeIndex = Property(int, lambda self: _index_of(
        [t.get('id') for t in self._task_types], self._cur_task), notify=panelChanged)
    formatIndex = Property(int, lambda self: _index_of(self._formats, self._cur_format),
                           notify=panelChanged)

    # ── 远程服务器面板 ──
    # 数据层原样复用 core.backend.remote_servers（与 QWidget 卡片 RemoteServersCard 同一份状态），
    # 界面用 QML 重画，避免把 QWidget 塞进 QQuickWidget。
    remoteServers = Property('QVariantList', lambda self: self._servers, notify=panelChanged)
    serverSummary = Property(str, lambda self: self._servers_summary, notify=panelChanged)
    serverHint = Property(str, lambda self: self._servers_hint, notify=panelChanged)
    localServerText = Property(str, lambda self: self._local_text, notify=panelChanged)
    localServerRunning = Property(bool, lambda self: self._local_running, notify=panelChanged)
    localServerBusy = Property(bool, lambda self: self._local_busy, notify=panelChanged)

    def _local_endpoint(self):
        """本机服务端端点 (url, host, port)；读不到配置时返回 ('', '', 0)。

        地址与 core/server/launcher.py 的 settings() 同源，用来判断列表里哪一台
        是本机服务端——它是否在线只取决于端口有没有在监听，不能信磁盘缓存。
        """
        try:
            from core.server import launcher as local

            conf = local.settings()
            host = str(conf.get('host') or '127.0.0.1')
            port = int(conf.get('port') or 0)
        except Exception:  # noqa: BLE001
            return '', '', 0
        url = 'http://%s:%s' % (host, port) if port else ''
        return url, host, port

    def _read_servers(self):
        """读服务器列表 + 每台的在线状态与该面板摘要，返回 (rows, summary)。

        状态用 remote_servers.status_of()：它区分「本次进程刷新成功」与「上次运行
        留下的缓存」，后者只能显示成「上次在线」，否则重启后停掉的本机服务端也会
        被显示成在线（与下面按钮的启停状态自相矛盾）。本机那一台再按端口探活覆盖。
        """
        from core.backend.remote_servers import normalize_base_url, remote_servers

        rows = []
        total_models = 0
        online = 0
        local_url, _lh, _lp = self._local_endpoint()
        # 本机 launcher 地址由本机配置生成（可能是局域网/0.0.0.0），仅用于比对展示。
        local_key = normalize_base_url(local_url, allow_insecure=True) if local_url else ''
        local_running = None
        servers = remote_servers.list() or []
        for server in servers:
            sid = server.get('id', '')
            status = remote_servers.status_of(sid)
            state = status.get('state')
            count = int(status.get('count') or 0)
            total_models += count
            if state == 'online':
                text, kind = '在线 · %d 个模型' % count, 'on'
            elif state == 'offline':
                text, kind = '离线 · 缓存 %d 个模型' % count, 'off'
            elif state == 'stale':
                text, kind = '上次在线 · 缓存 %d 个模型（未刷新）' % count, 'idle'
            else:
                text, kind = '未刷新', 'idle'
            base = normalize_base_url(server.get('base_url') or '', allow_insecure=True)
            if local_key and base == local_key:
                if local_running is None:
                    local_running = _port_open(_lh, _lp)
                if local_running:
                    text = '在线 · 本机服务端 · %d 个模型' % count
                    kind = 'on'
                else:
                    text = '离线 · 本机服务端未运行（缓存 %d 个）' % count
                    kind = 'off'
            if kind == 'on':
                online += 1
            rows.append({
                'sid': sid,
                'name': server.get('name') or sid,
                'url': server.get('base_url') or '',
                'statusText': text,
                'kind': kind,
                'tokenEnv': server.get('token_env') or '',
            })
        summary = ('共 %d 台服务器：%d 台在线，可用模型 %d 个'
                   % (len(servers), online, total_models)) if servers else ''
        return rows, summary

    def _refresh_local_state(self):
        """本机服务端状态：只做毫秒级端口探测，绝不调 launcher.status()（它会 HTTP 探活）。"""
        running = False
        text = '本机服务器：未启动，点「启动本机服务器」会在本机拉起 core/server'
        url, host, port = self._local_endpoint()
        if url:
            try:
                running = _port_open(host, port)
                if running:
                    text = '本机服务器：已运行 http://%s:%s' % (host, port)
            except Exception as exc:  # noqa: BLE001
                text = '本机服务器状态不可用：%s' % exc
        else:
            text = '本机服务器状态不可用：读不到服务端配置'
        self._local_running, self._local_text = running, text

    def reloadServers(self):
        """重读服务器列表与本机服务端状态。"""
        try:
            rows, summary = self._read_servers()
        except Exception as exc:  # noqa: BLE001
            print('[ConfigQml] 读取远程服务器失败: %s' % exc)
            rows, summary = [], ''
        self._servers = rows
        self._servers_summary = summary
        self._refresh_local_state()
        self.panelChanged.emit()

    @Slot()
    def addServer(self):
        from PySide6.QtWidgets import QDialog

        from core.backend.remote_servers import DEFAULT_TOKEN_ENV, remote_servers
        from core.common.widgets.qml_form_dialog import QmlFormDialog

        dialog = QmlFormDialog(
            '添加远程服务器',
            [
                {'key': 'name', 'label': '名称', 'placeholder': '例如：实验室 4090',
                 'required': True},
                {'key': 'url', 'label': '地址', 'placeholder': 'https://192.168.137.1:8000',
                 'required': True},
                {'key': 'token', 'label': '令牌环境变量', 'placeholder': DEFAULT_TOKEN_ENV},
                {'key': 'allow_insecure', 'label': '允许明文 HTTP（不安全，仅可信内网）',
                 'kind': 'bool', 'value': False},
            ],
            parent=self._page,
            desc='地址默认必须使用 HTTPS；明文 HTTP 仅允许 localhost，内网 HTTP 需显式勾选允许不安全。'
                 '令牌只保存环境变量名，不写明文；服务端未开鉴权时留空即可。',
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        data = dialog.values()
        name = str(data.get('name', '')).strip()
        url = str(data.get('url', '')).strip()
        token = str(data.get('token', '')).strip()
        ok, message, sid = remote_servers.add(
            name, url, token, allow_insecure=bool(data.get('allow_insecure')))
        if not ok:
            self._status = message
            self.statusChanged.emit()
            return
        result = remote_servers.refresh(sid)
        self.reloadServers()
        self._servers_hint = '%s。%s' % (message, str(result.get('message') or ''))
        self._status = '已添加远程服务器：%s' % (name or sid)
        self.panelChanged.emit()
        self.statusChanged.emit()

    @Slot(str)
    def refreshServer(self, sid):
        from core.backend.remote_servers import remote_servers

        if not sid:
            return
        try:
            result = remote_servers.refresh(sid)
        except Exception as exc:  # noqa: BLE001
            result = {'message': '刷新失败：%s' % exc}
        self.reloadServers()
        self._servers_hint = str(result.get('message') or '')
        self.panelChanged.emit()

    @Slot()
    def refreshServers(self):
        from core.backend.remote_servers import remote_servers

        try:
            result = remote_servers.refresh()
        except Exception as exc:  # noqa: BLE001
            result = {'message': '刷新失败：%s' % exc}
        self.reloadServers()
        self._servers_hint = str(result.get('message') or '')
        self.panelChanged.emit()

    @Slot(str)
    def removeServer(self, sid):
        from core.backend.remote_servers import remote_servers
        from core.common.widgets.qml_confirm_dialog import ask

        if not sid:
            return
        server = remote_servers.get(sid) or {}
        title = server.get('name') or sid
        if not ask(self._page, '移除服务器',
                   '确定移除「%s」吗？本地的模型菜单里将不再出现它的模型。' % title,
                   ok_text='移除', danger=True):
            return
        ok, message = remote_servers.remove(sid)
        self.reloadServers()
        self._servers_hint = message
        self.statusChanged.emit()

    @Slot()
    def startLocalServer(self):
        import threading

        if self._local_busy:
            return
        self._local_busy = True
        self._local_text = '本机服务器：正在启动（首次启动要加载插件与权重，可能需要十几秒）…'
        self.panelChanged.emit()
        threading.Thread(target=self._start_local_worker, daemon=True).start()

    def _start_local_worker(self):
        try:
            from core.backend.remote_servers import remote_servers
            from core.server.launcher import ensure_registered, start

            info = start()
            sid, created = ensure_registered()
            result = remote_servers.refresh(sid)
            message = '本机服务器已就绪：%s。%s' % (
                info.get('url'), str(result.get('message') or ''))
            if created:
                message += '（已自动添加到服务器列表）'
            self._localDone.emit(True, message)
        except Exception as exc:  # noqa: BLE001
            self._localDone.emit(False, str(exc))

    def _on_local_done(self, ok, message):
        self._local_busy = False
        self.reloadServers()   # reloadServers 会重置状态行，提示必须写在它之后
        self._servers_hint = message if ok else '启动失败：%s' % message
        self._status = self._servers_hint
        self.panelChanged.emit()
        self.statusChanged.emit()

    def _mark_local_offline(self):
        """把本机那一台标成离线：停服后缓存里的「在线」要立刻失效。"""
        try:
            from core.backend.remote_servers import normalize_base_url, remote_servers

            url, _host, _port = self._local_endpoint()
            key = normalize_base_url(url, allow_insecure=True) if url else ''
            if not key:
                return
            for server in remote_servers.list() or []:
                if normalize_base_url(server.get('base_url') or '', allow_insecure=True) == key:
                    remote_servers.mark_offline(server.get('id'), '本机服务端已停止')
        except Exception as exc:  # noqa: BLE001
            print('[ConfigQml] 标记本机服务器离线失败: %s' % exc)

    @Slot()
    def stopLocalServer(self):
        try:
            from core.server.launcher import stop as stop_local

            stopped = stop_local()
        except Exception as exc:  # noqa: BLE001
            self.reloadServers()
            self._servers_hint = '停止失败：%s' % exc
            self.panelChanged.emit()
            return
        self._mark_local_offline()
        self.reloadServers()
        self._servers_hint = '已停止本机服务器' if stopped else '本机服务器没有在运行'
        self.panelChanged.emit()

    def reloadPanels(self):
        """一次性重读三个面板的数据（切页/切项目/改键后调用）。

        每段独立容错：某一项读失败（比如项目信息缺失或损坏）不该让其它面板一起变空。
        """
        from . import config_panels as panels

        errors = []

        def read(label, fn, default):
            try:
                return fn()
            except Exception as exc:  # noqa: BLE001
                errors.append('%s: %s' % (label, exc))
                print('[ConfigQml] 读取%s失败: %s' % (label, exc))
                return default

        service = getattr(self._page, 'project_service', None)
        self._project_names = read('项目列表', lambda: panels.project_names(service), [])
        self._project_current = read('当前项目', panels.current_project_name, '')
        self._task_types = read('任务类型', panels.task_types, [])
        self._cur_task = read('当前任务', panels.current_task_id, '')
        self._formats = read('导出格式', lambda: panels.export_formats(self._cur_task), [])
        self._cur_format = read('当前导出格式',
                               lambda: panels.current_export_format(self._cur_task), '')
        self._roi = read('ROI', panels.roi_values, ['', '', '', ''])
        self._categories = read('类别', lambda: panels.category_rows(self._page), [])
        self._prompts = read('提示词', panels.prompt_rows, [])
        self._examples = read('示例集', lambda: panels.example_rows(self._page), [])
        self._shortcut_groups = read('快捷键', panels.shortcut_groups, [])
        self._providers = read('AI 提供商', panels.provider_rows, [])
        self._servers, self._servers_summary = read('远程服务器', self._read_servers, ([], ''))
        self._refresh_local_state()
        if errors:
            self._status = '部分面板数据读取失败：%s' % errors[0]
            self.statusChanged.emit()
        elif self._status.startswith('部分面板数据读取失败'):
            # 上一次读失败留下的提示要收回，否则修好后状态栏还挂着旧错误
            self._status = ''
            self.statusChanged.emit()
        self.panelChanged.emit()

    @Slot(str)
    def selectProject(self, name):
        if not name or name == self._project_current:
            return
        from core.common.project_settings import project_settings
        try:
            project_settings.load_project(name)
            self._status = '已切换项目：%s' % name
        except Exception as exc:  # noqa: BLE001
            self._status = '切换项目失败：%s' % exc
        self.reloadPanels()
        self.statusChanged.emit()

    @Slot(str)
    def setProjectTask(self, task_id):
        if not task_id:
            return
        from core.common.project_settings import project_settings
        project_settings.set('task_type', task_id)
        self._status = '任务类型已切换为 %s' % task_id
        self.reloadPanels()
        self.statusChanged.emit()

    @Slot(str)
    def setProjectFormat(self, name):
        if not name:
            return
        from core.common.project_settings import project_settings
        project_settings.set('export_format', name)
        self._cur_format = name
        self._status = '导出格式已保存：%s' % name
        self.panelChanged.emit()
        self.statusChanged.emit()

    @Slot(str, str, str, str)
    def setProjectRoi(self, x, y, w, h):
        from . import config_panels as panels
        ok, message = panels.save_roi([x, y, w, h])
        self._status = message
        if ok:
            self._roi = panels.roi_values()
            self.panelChanged.emit()
            try:
                self._page._refresh_annotation_roi()
            except Exception:  # noqa: BLE001
                pass
        self.statusChanged.emit()

    @Slot(str, bool)
    def toggleCategory(self, name, checked):
        try:
            self._page._on_defect_category_changed(name, bool(checked))
            self._status = '%s类别 %s' % ('勾选' if checked else '取消', name)
        except Exception as exc:  # noqa: BLE001
            self._status = '保存类别失败：%s' % exc
        self.reloadPanels()
        self.statusChanged.emit()

    @Slot(str)
    def addPrompt(self, text):
        text = (text or '').strip()
        if not text:
            return
        try:
            from core.service.common_service import PromptManager
            self._page._persist_prompts(PromptManager.add_prompt(self._prompts, text))
            self._status = '已添加提示词：%s' % text
        except Exception as exc:  # noqa: BLE001
            self._status = '添加提示词失败：%s' % exc
        self.reloadPanels()
        self.statusChanged.emit()

    @Slot(str)
    def removePrompt(self, text):
        prompts = [p for p in self._prompts if p.get('text') != text]
        try:
            self._page._persist_prompts(prompts)
            self._status = '已删除提示词：%s' % text
        except Exception as exc:  # noqa: BLE001
            self._status = '删除提示词失败：%s' % exc
        self.reloadPanels()
        self.statusChanged.emit()

    @Slot(str, bool)
    def togglePrompt(self, text, checked):
        prompts = [dict(p) for p in self._prompts]
        for item in prompts:
            if item.get('text') == text:
                item['checked'] = bool(checked)
                break
        try:
            self._page._persist_prompts(prompts)
        except Exception as exc:  # noqa: BLE001
            self._status = '保存提示词失败：%s' % exc
        self.reloadPanels()
        self.statusChanged.emit()

    @Slot(str, bool)
    def toggleExample(self, name, checked):
        # 走数据层按当前项目设置算选择：QML 页没有父类的示例复选框缓存，不能复用
        # _on_example_check_changed（它读 _selected_examples_cache，切换项目后还会写错项目）。
        from . import config_panels as panels
        ok = False
        try:
            ok, message = panels.toggle_example(name, bool(checked), self._page)
            self._status = message
        except Exception as exc:  # noqa: BLE001
            self._status = '保存示例失败：%s' % exc
        if ok:
            self.reloadPanels()
        self.statusChanged.emit()

    @Slot(str, str)
    def setShortcut(self, action_id, key):
        from . import config_panels as panels
        ok, message = panels.set_shortcut(action_id, key)
        self._status = message
        if ok:
            self.reloadPanels()
        self.statusChanged.emit()

    @Slot(str)
    def resetShortcut(self, action_id):
        from . import config_panels as panels
        ok, message = panels.reset_shortcut(action_id)
        self._status = message
        if ok:
            self.reloadPanels()
        self.statusChanged.emit()

    @Slot()
    def resetAllShortcuts(self):
        from . import config_panels as panels
        ok, message = panels.reset_all_shortcuts()
        self._status = message
        if ok:
            self.reloadPanels()
        self.statusChanged.emit()

    @Slot(str, str, str, str, str, str, result=bool)
    def saveProvider(self, pid, name, base_url, api_key, models, default_model):
        from . import config_panels as panels
        # api_key 传空串表示「不修改密钥」（界面留空即保持原值）
        key = api_key if (api_key or '').strip() else None
        ok, message = panels.save_provider(pid, name, base_url, key, models, default_model)
        self._status = message
        if ok:
            self.reloadPanels()
        self.statusChanged.emit()
        return bool(ok)

    @Slot(str, str, str, str, 'QVariantList', str, result=bool)
    def saveProviderModels(self, pid, name, base_url, api_key, models, default_model):
        """逐模型列表版本：models 是 [{name, max_input_tokens, ...}]。"""
        from . import config_panels as panels
        key = api_key if (api_key or '').strip() else None
        items = [dict(m) for m in (models or []) if isinstance(m, dict)]
        ok, message = panels.save_provider(pid, name, base_url, key, items, default_model)
        self._status = message
        if ok:
            self.reloadPanels()
        self.statusChanged.emit()
        return bool(ok)

    @Slot(str, str, str)
    def fetchModels(self, pid, base_url, api_key):
        """后台读取 OpenAI 兼容 /models 列表；完成后发 providerModelsFetched。"""
        import threading
        key = (api_key or '').strip()
        if not key and pid:
            try:
                from core.common import ai_providers
                key = ai_providers.get_provider_api_key(pid)
            except Exception:  # noqa: BLE001
                key = ''
        req_key = str(pid or '__new__')
        threading.Thread(target=self._fetch_models_worker,
                         args=(req_key, str(base_url or ''), key), daemon=True).start()

    def _fetch_models_worker(self, req_key, base_url, api_key):
        import json
        try:
            from core.common import ai_providers
            ok, message, names = ai_providers.fetch_models(base_url, api_key, timeout=8.0)
        except Exception as exc:  # noqa: BLE001
            ok, message, names = False, '获取失败：%s' % exc, []
        payload = json.dumps({'ok': bool(ok), 'message': str(message),
                              'models': list(names or [])}, ensure_ascii=False)
        try:
            self.providerModelsFetched.emit(req_key, payload)
        except RuntimeError:
            pass

    @Slot(str)
    def deleteProvider(self, pid):
        from . import config_panels as panels
        ok, message = panels.delete_provider(pid)
        self._status = message
        if ok:
            self.reloadPanels()
        self.statusChanged.emit()

    @Slot(str)
    def activateProvider(self, pid):
        from . import config_panels as panels
        ok, message = panels.activate_provider(pid)
        self._status = message
        if ok:
            self.reloadPanels()
        self.statusChanged.emit()

    # ── 槽 ──
    def _alias_page(self, page_id):
        """旧页 id → 当前页 id。

        模型角色页从「每个角色一页」合并成「一页多卡」后，老的
        models_interactive / models_example / models_refine / models_plain
        仍可能被脚本或旧书签调用，统一重定向到 models_roles。
        """
        pid = str(page_id or '')
        if not pid:
            return pid
        ids = {str(c.get('id') or '') for c in (self._catalog or [])}
        if pid in ids:
            return pid
        if pid.startswith('models_') and 'models_roles' in ids:
            return 'models_roles'
        return pid

    @Slot(str)
    def selectPage(self, page_id):
        page_id = self._alias_page(page_id)
        if not page_id or page_id == self._current:
            if page_id and page_id == self._current:
                return
        entry = None
        for candidate in self._catalog:
            if candidate['id'] == page_id:
                entry = candidate
                break
        if entry is None:
            return
        self._current = page_id
        if entry['id'] in _PANEL_PAGES:
            self.reloadPanels()
        self._rebuild_rows()
        if entry['id'] == 'plugins_toggle':
            self.reloadPlugins()
        elif entry['id'] == 'ai_mcp':
            self._refresh_mcp_state()
        self._status = ''
        self.pageChanged.emit()

    @Slot(str)
    def setSearch(self, text):
        """搜索框输入：过滤当前页字段，收敛左侧导航，必要时跳到第一个命中页。"""
        text = text or ''
        if text == self._search:
            return
        self._search = text
        self._rebuild_rows()
        self._nav.set_rows(self._nav_rows())
        if text.strip() and self._search_hits:
            entry = self._entry()
            if not entry or entry['id'] not in self._search_hits:
                first = self._first_hit_page_id()
                if first:
                    self.selectPage(first)
                    return
        self.pageChanged.emit()

    @Slot(str, 'QVariant')
    def setValue(self, key, value):
        entry = self._entry()
        if not entry or not key:
            return
        plugin_id = entry.get('owner') or ''
        kind = 'string'
        default = None
        for item in entry.get('items') or []:
            if str(item.get('key') or '') == key:
                kind = _kind_of(item, key)
                default = item.get('default')
                break
        final = _coerce(kind, value)
        if plugin_id:
            self._save_plugin_value(plugin_id, key, final)
        else:
            settings.set(key, final)
            if key == 'outputs_root':
                project_service = getattr(self._page, 'project_service', None)
                if project_service is not None and hasattr(project_service, 'set_projects_root'):
                    project_service.set_projects_root(final)
        # 主题类改动立即广播给主窗口（与 QWidget 版一致）
        try:
            from core.common.settings import settings as _settings
            if key == 'theme':
                from core.common.theme_manager import theme_manager
                theme_manager.apply_from_settings()
            _settings.settings_changed.emit(key, final)
        except Exception:  # noqa: BLE001
            pass
        self._status = '已保存：%s' % key
        self.statusChanged.emit()

    @Slot(str)
    def pickPath(self, key):
        key = str(key or '')
        is_file = key.endswith('_path')
        start = ''
        try:
            start = str(settings.get(key) or '').strip()
        except Exception:  # noqa: BLE001
            start = ''
        if not start and not is_file:
            try:
                if key == 'outputs_root':
                    from core.common.app_paths import default_projects_dir
                    start = default_projects_dir()
                else:
                    start = os.path.expanduser('~')
            except Exception:  # noqa: BLE001
                start = ''
        if not is_file:
            # 目录选择框的起点必须存在；配置值首次使用（或已失效）时向上找最近的父目录。
            start = os.path.abspath(os.path.expanduser(start)) if start else ''
            while start and not os.path.isdir(start):
                parent = os.path.dirname(start)
                if parent == start:
                    start = ''
                    break
                start = parent
        if is_file:
            path = _browse_file(self._page, start)
        else:
            path = _browse_directory(self._page, start)
        if path:
            self.setValue(key, path)
            self._rebuild_rows()

    def reloadPlugins(self):
        manager = getattr(self._page, 'plugin_manager', None)
        rows = []
        show_dev = _show_dev_plugins()
        if manager is not None:
            try:
                infos = manager.get_plugin_list()
            except Exception as exc:  # noqa: BLE001
                print('[ConfigQml] 读取插件列表失败: %s' % exc)
                infos = []
            for info in infos:
                pid = info.get('id', '')
                dev_label = DEV_PLUGIN_LABELS.get(pid)
                if (dev_label and not show_dev
                        and not info.get('enabled') and not info.get('loaded')):
                    # 正式界面不把开发示例/测试插件当成普通功能列出；
                    # 已启用或已加载的保留并标注「开发示例 / 开发测试」。
                    continue
                rows.append({
                    'pid': pid,
                    'pname': info.get('name') or info.get('id', ''),
                    'pdesc': info.get('description') or info.get('path', ''),
                    'penabled': bool(info.get('enabled')),
                    'ploaded': bool(info.get('loaded')),
                    'psource': dev_label or (
                        '内置' if info.get('source') == 'builtin' else '用户安装'),
                    'pversion': str(info.get('version') or ''),
                    'pcontrib': '',
                })
        self._plugins.set_rows(rows)

    @Slot(str, bool)
    def togglePlugin(self, plugin_id, enabled):
        manager = getattr(self._page, 'plugin_manager', None)
        if manager is None or not plugin_id:
            return
        try:
            if enabled:
                manager.enable_plugin(plugin_id)
                loader = getattr(manager, 'load_plugin', None)
                if not callable(loader):
                    self._status = '已启用插件 %s（下次启动生效）' % plugin_id
                else:
                    result = loader(plugin_id) or {}
                    if result.get('status') == 'ok':
                        self._status = '已启用并加载插件 %s' % plugin_id
                    else:
                        # 加载失败则回滚启用，避免配置里留下一个永远不生效的 true
                        manager.disable_plugin(plugin_id)
                        self._status = '已启用插件 %s，但加载失败：%s' % (
                            plugin_id, result.get('message') or '未知原因')
            else:
                stopper = getattr(manager, 'deactivate_plugin', None)
                if not callable(stopper):
                    manager.disable_plugin(plugin_id)
                    self._status = '已禁用插件 %s，重启后停止加载' % plugin_id
                else:
                    result = stopper(plugin_id) or {}
                    if result.get('status') == 'error':
                        self._status = '停用插件 %s 失败：%s' % (
                            plugin_id, result.get('message') or '未知原因')
                    else:
                        self._status = result.get('message') or (
                            '已停用并卸载插件 %s' % plugin_id if result.get('unloaded')
                            else '已禁用插件 %s' % plugin_id)
                        if result.get('status') == 'blocked':
                            # 被依赖挡住：保留「重启后停止加载」，并询问是否级联停用
                            self._pending_disable_id = plugin_id
                            self._pending_disable_text = (
                                '插件 %s 正被 %s 使用，立即停用会一并停用它（它们也将不再自动加载）。'
                                % (plugin_id, '、'.join(result.get('blockers') or [])))
                            self.pendingDisableChanged.emit()
        except Exception as exc:  # noqa: BLE001
            self._status = '切换插件失败：%s' % exc
        self.refresh()
        self.statusChanged.emit()

    @Slot(str)
    def reloadPlugin(self, plugin_id):
        manager = getattr(self._page, 'plugin_manager', None)
        if manager is None or not plugin_id:
            return
        try:
            loaded_before = plugin_id in (getattr(manager, 'plugins', None) or {})
            if loaded_before:
                result = manager.reload_plugin(plugin_id)
            else:
                loader = getattr(manager, 'load_plugin', None)
                if callable(loader):
                    result = loader(plugin_id)
                else:
                    result = {'status': 'error', 'message': '该插件管理器不支持即时加载'}
            self._status = '%s %s：%s' % (
                '重载' if loaded_before else '加载', plugin_id,
                (result or {}).get('message') or '完成')
        except Exception as exc:  # noqa: BLE001
            self._status = '重载失败：%s' % exc
        self.refresh()
        self.statusChanged.emit()

    @Slot()
    def forceDisablePlugin(self):
        """用户确认强制停用：级联停用依赖方后卸载本插件。"""
        plugin_id = self._pending_disable_id
        self._clearPendingDisable()
        manager = getattr(self._page, 'plugin_manager', None)
        if manager is None or not plugin_id:
            return
        try:
            stopper = getattr(manager, 'deactivate_plugin', None)
            if callable(stopper):
                result = stopper(plugin_id, force=True) or {}
                self._status = result.get('message') or ('已停用插件 %s' % plugin_id)
            else:
                manager.disable_plugin(plugin_id)
                self._status = '已禁用插件 %s，重启后停止加载' % plugin_id
        except Exception as exc:  # noqa: BLE001
            self._status = '强制停用失败：%s' % exc
        self.refresh()
        self.statusChanged.emit()

    @Slot()
    def dismissPendingDisable(self):
        """用户取消强制停用（插件保持「重启后停止加载」）。"""
        self._clearPendingDisable()

    def _clearPendingDisable(self):
        if not self._pending_disable_id and not self._pending_disable_text:
            return
        self._pending_disable_id = ''
        self._pending_disable_text = ''
        self.pendingDisableChanged.emit()

    @Slot()
    def startMcp(self):
        try:
            from core.mcp import launcher as mcp_launcher
            state = mcp_launcher.start()
            self._status = 'MCP 服务已启动：http://%s:%s' % (state.get('host'), state.get('port'))
        except Exception as exc:  # noqa: BLE001
            self._status = '启动 MCP 失败：%s' % exc
        self._refresh_mcp_state()
        self.statusChanged.emit()

    @Slot()
    def stopMcp(self):
        try:
            from core.mcp import launcher as mcp_launcher
            mcp_launcher.stop()
            self._status = 'MCP 服务已停止'
        except Exception as exc:  # noqa: BLE001
            self._status = '停止 MCP 失败：%s' % exc
        self._refresh_mcp_state()
        self.statusChanged.emit()

    @Slot()
    def refresh(self):
        self._build_catalog()
        self._nav.set_rows(self._nav_rows())
        entry = self._entry()
        if entry is None:
            self._current = self._first_page_id()
            entry = self._entry()
        self._rebuild_rows()
        self.reloadPlugins()
        self.reloadPanels()
        self._refresh_mcp_state()
        self.pageChanged.emit()


class ConfigQmlPage(Interface):
    """QML 外观的设置页：分组导航 + schema 表单，值改即存。"""

    _qml_page = True

    def __init__(self, parent=None):
        super().__init__('ConfigInterface', parent)
        self.plugin_manager = None
        self.project_service = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self._bridge = ConfigBridge(self)
        self._theme = ThemeBridge(self)
        qml_file = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            'qml', 'AppUi', 'ConfigPage.qml')
        self._host = QmlHost(qml_file, self._bridge, parent=self,
                             object_name='ConfigQmlView', tokens=self._theme)
        if not self._host.load_ok:
            raise RuntimeError(self._host.load_error or 'QML 加载失败')
        layout.addWidget(self._host, 1)

    def set_plugin_manager(self, pm):
        self.plugin_manager = pm
        bridge = getattr(self, '_bridge', None)
        if bridge is not None:
            bridge.refresh()

    def set_project_service(self, service):
        self.project_service = service

    # ── 与设置面板共享的纯数据动作（bridge / config_panels 直接调这些名字）──
    def _annotation_auto(self):
        return config_actions.annotation_auto(self.plugin_manager)

    def _is_active_project(self) -> bool:
        return config_actions.is_active_project()

    def _save_project_setting(self, key, value):
        config_actions.save_project_setting(key, value)

    def _persist_prompts(self, prompts):
        config_actions.persist_prompts(prompts, self.plugin_manager)

    def _persist_examples(self, names):
        config_actions.persist_examples(names, self.plugin_manager)

    def _on_defect_category_changed(self, cat_name, checked):
        config_actions.on_defect_category_changed(cat_name, checked)

    def _refresh_annotation_roi(self):
        config_actions.refresh_annotation_roi(self.plugin_manager)

    def _load_examples_for_project(self, project_name):
        return config_actions.list_examples_for_project(project_name)
