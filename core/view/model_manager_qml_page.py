# SPDX-License-Identifier: MIT
"""「模型管理」页的 QML 外观。

为什么继承 ModelManagerInterface：清单读取、下载线程、离线导入、CSV 导出全在父类，
子类只换外观（_build_ui 留空 + QmlHost），并把「卡片容器 / 进度 / 搜索」三个界面
耦合点换成 bridge 调用。父类里 self._cards 为空，所以 refresh/_on_search/
_on_file_started/_poll_progress 必须覆盖，否则会去操作不存在的 QWidget 卡片。
"""

import os

from PySide6.QtCore import Property, QObject, Qt, Signal, Slot
from PySide6.QtWidgets import QVBoxLayout

from core.backend import model_store
from core.backend.remote_servers import parse_remote_id, remote_servers
from core.common.widgets.base import Interface
from core.qml_support import DictListModel, QmlHost, ThemeBridge

from .model_manager_actions import _STATUS_TEXT, ModelManagerController

_ROLE = Qt.ItemDataRole.UserRole


class _ModelsModel(DictListModel):
    """模型卡列表（一行一张卡；文件明细在展开时读 _FilesModel）。"""

    _roles = {
        _ROLE + 1: 'mid',
        _ROLE + 2: 'name',
        _ROLE + 3: 'desc',
        _ROLE + 4: 'metaText',
        _ROLE + 5: 'pillKind',
        _ROLE + 6: 'pillText',
        _ROLE + 7: 'noteText',
        _ROLE + 8: 'muted',
        _ROLE + 9: 'expanded',
        _ROLE + 10: 'fileCountText',
        _ROLE + 11: 'canDownloadAll',
        _ROLE + 12: 'downloading',
        _ROLE + 13: 'reuses',
    }


class _FilesModel(DictListModel):
    """选中模型的文件明细。"""

    _roles = {
        _ROLE + 1: 'filename',
        _ROLE + 2: 'sizeText',
        _ROLE + 3: 'pillKind',
        _ROLE + 4: 'pillText',
        _ROLE + 5: 'sourceText',
        _ROLE + 6: 'targetText',
        _ROLE + 7: 'hintText',
        _ROLE + 8: 'mismatchText',
        _ROLE + 9: 'canDownload',
        _ROLE + 10: 'canAccept',
        _ROLE + 11: 'canDelete',
    }


class _CloudModel(DictListModel):
    """云端推理区（P6 接线前恒为「云端·需连接」）。"""

    _roles = {
        _ROLE + 1: 'name',
        _ROLE + 2: 'statusText',
        _ROLE + 3: 'note',
        _ROLE + 4: 'pillKind',
    }


def _size_text(f):
    if f.get('exists'):
        return model_store.human_size(f.get('size'))
    if f.get('expected'):
        return '待下载 ' + model_store.human_size(f.get('expected'))
    if f.get('size_hint'):
        return '待下载 ' + str(f['size_hint'])
    return '体积未知'


def _file_pill(f, downloading, not_applicable):
    if not_applicable:
        return 'na', '不适用'
    if downloading:
        return 'downloading', '下载中'
    if f.get('ok'):
        return 'ready', ('已就绪（可选）' if f.get('optional') else '已就绪')
    if f.get('optional'):
        return 'optional', '可选·未下载'
    return 'missing', '缺失'


class ModelManagerBridge(QObject):
    """QML 与清单/下载线程之间的唯一通路。"""

    changed = Signal()
    progressChanged = Signal()

    def __init__(self, page):
        super().__init__(page)
        self._page = page
        self._models = _ModelsModel(self)
        self._files = _FilesModel(self)
        self._cloud = _CloudModel(self)
        self._search = ''
        self._expanded = ''
        self._remote_total = 0
        self._cloud_total = 0
        self._status = '就绪'
        self._busy = False
        self._percent = 0
        self._progress_text = ''

    # ── QML 绑定 ──
    models = Property(QObject, lambda self: self._models, notify=changed)
    files = Property(QObject, lambda self: self._files, notify=changed)
    cloud = Property(QObject, lambda self: self._cloud, notify=changed)
    searchText = Property(str, lambda self: self._search, notify=changed)
    expandedId = Property(str, lambda self: self._expanded, notify=changed)
    modelCount = Property(int, lambda self: self._models.row_count(), notify=changed)
    remoteCount = Property(int, lambda self: self._remote_count(), notify=changed)
    cloudCount = Property(int, lambda self: self._cloud_total, notify=changed)
    isEmpty = Property(bool, lambda self: self._models.is_empty(), notify=changed)
    statusText = Property(str, lambda self: self._status, notify=progressChanged)
    busy = Property(bool, lambda self: self._busy, notify=progressChanged)
    percent = Property(int, lambda self: self._percent, notify=progressChanged)
    progressText = Property(str, lambda self: self._progress_text, notify=progressChanged)

    # ── 数据重建 ──
    def reload(self):
        manifest = model_store.load_manifest(refresh=True)
        model_store.runtime_snapshot(refresh=True)
        rows = []
        for m in manifest.get('models', []):
            mid = m.get('id')
            if not mid:
                continue
            rows.append(self._model_row(mid))
        self._models.set_rows(self._filter(rows))
        # 远端服务器提供的模型不再混进本地模型列表：本页上方是「本机可用的
        # 模型」，远端模型放到下面的「云端推理」区，只在服务器确认在线时出现。
        cloud_rows = self._cloud_rows()
        self._cloud_total = len(cloud_rows)
        self._cloud.set_rows(cloud_rows)
        self._refresh_files()
        self.changed.emit()

    # ── 云端推理区：远端服务器当前可用的模型 ──
    def _cloud_rows(self):
        """云端推理区的行：清单里的云端模型 + 在线服务器提供的远端模型。

        只读本地缓存（remote_servers.catalog），不在这里联网刷新：刷新由
        「远程服务器」卡片或启动本机服务器时完成，避免打开本页卡 5 秒。
        判定「在线」要求本次运行确认过 ok 且不是 offline —— 服务器没启动时
        这里不出现任何远端模型。
        """
        rows = [{'name': c.get('name', ''), 'statusText': c.get('status', ''),
                 'note': c.get('note') or '',
                 # 清单里的云端模型还没接后端，灰徽标；远端模型按在线与否着色
                 'pillKind': 'na'}
                for c in model_store.cloud_status()]
        self._remote_total = 0
        try:
            servers = remote_servers.list()
        except Exception as exc:  # noqa: BLE001
            print('[ModelManager] 读取远端服务器列表失败: %s' % exc)
            return rows
        for server in servers or []:
            if not server.get('enabled', True):
                continue
            sid = server.get('id') or ''
            name = server.get('name') or sid
            try:
                state = remote_servers.catalog(sid)
            except Exception as exc:  # noqa: BLE001
                print('[ModelManager] 读取服务器 %s 的模型目录失败: %s' % (sid, exc))
                continue
            if not state.get('ok') or state.get('offline'):
                continue  # 未启动 / 离线：按用户要求不显示
            for item in state.get('models') or []:
                real = str(item.get('id') or '').strip()
                if not real:
                    continue
                ready = bool(item.get('ready', True))
                roles = ','.join(item.get('roles') or []) or '-'
                tasks = ','.join(item.get('tasks') or []) or '-'
                rows.append({
                    'name': '%s（%s）' % (real, name),
                    'statusText': '远端可用' if ready else '服务端待补权重',
                    'pillKind': 'remote' if ready else 'warn',
                    'note': '角色 %s · 任务 %s · %s'
                            % (roles, tasks, server.get('base_url') or ''),
                })
                self._remote_total += 1
        return rows

    def _remote_count(self):
        return int(getattr(self, '_remote_total', 0))
    
    def _filter(self, rows):
        q = (self._search or '').strip().lower()
        if not q:
            return rows
        keep = []
        for row in rows:
            hay = ' '.join([row.get('mid', ''), row.get('name', ''),
                            row.get('desc', ''), row.get('metaText', '')]).lower()
            if not parse_remote_id(row['mid']):
                try:
                    st = model_store.model_status(row['mid'])
                except Exception:  # noqa: BLE001
                    st = {}
                hay += ' ' + ' '.join(
                    f.get('filename', '') for f in st.get('files', [])).lower()
            if q in hay:
                keep.append(row)
        return keep

    def _model_row(self, mid):
        downloading = self._page.active_download(mid)
        st = model_store.model_status(mid, downloading=downloading)
        model = st.get('model') or {}
        bundled = bool(model.get('bundled_in_setup'))
        status = st['status']
        owner = st.get('owner') or {}
        reuses = st.get('reuses')

        kind, text = _STATUS_TEXT.get(status, ('missing', '缺失'))
        if bundled and status == 'ready':
            text = '内置·已就绪'

        total, unknown = 0, 0
        for f in st['files']:
            v = f.get('size') or f.get('expected')
            if v:
                total += v
            else:
                unknown += 1
        if not st['files']:
            size_text = '无独立权重'
        elif total:
            size_text = '体积约 %s%s' % (model_store.human_size(total),
                                        '（含未知项）' if unknown else '')
        else:
            size_text = '体积未知'

        if reuses:
            src_text = '复用：%s' % (owner.get('name') or reuses)
        elif bundled:
            src_text = '来源：安装包内置'
        elif model.get('auto_download'):
            src_text = '来源：%s 自动下载' % model['auto_download']
        else:
            srcs = []
            for f in st['files']:
                if f.get('source') and f['source'] not in srcs:
                    srcs.append(f['source'])
            if not srcs:
                src_text = '来源：需手动获取'
            elif len(srcs) == 1:
                src_text = '来源：%s' % srcs[0]
            else:
                src_text = '来源：%s 等 %d 类' % (srcs[0], len(srcs))

        note = ''
        if status == 'not_applicable':
            note = '不适用原因：%s' % (st.get('reason') or '运行前置不满足')
        elif reuses:
            note = '复用 %s 的权重文件，不重复下载' % (owner.get('name') or reuses)
        elif status == 'external':
            note = st.get('reason') or '权重由第三方包自动下载'

        has_missing = any(not f['ok'] and f.get('downloadable') for f in st['files'])
        can_dl = (bool(has_missing) and not reuses
                  and status != 'not_applicable' and not downloading)
        ready = sum(1 for f in st['files'] if f.get('ok'))
        return {
            'mid': mid,
            'name': model.get('name', mid),
            'desc': model.get('description', ''),
            'metaText': '%s · %s' % (size_text, src_text),
            'pillKind': kind,
            'pillText': text,
            'noteText': note,
            'muted': status in ('missing', 'not_applicable'),
            'expanded': mid == self._expanded,
            'fileCountText': ('%d/%d 个文件就绪' % (ready, len(st['files']))
                              if st['files'] else '无文件'),
            'canDownloadAll': can_dl,
            'downloading': downloading,
            'reuses': bool(reuses),
        }

    def _refresh_files(self):
        if not self._expanded:
            self._files.clear()
            return
        if parse_remote_id(self._expanded):
            self._files.set_rows(self._remote_file_rows(self._expanded))
            return
        try:
            st = model_store.model_status(
                self._expanded, downloading=self._page.active_download(self._expanded))
        except Exception:  # noqa: BLE001
            self._files.clear()
            return
        model = st.get('model') or {}
        bundled = bool(model.get('bundled_in_setup'))
        reuses = st.get('reuses')
        na = st['status'] == 'not_applicable'
        auto_source = model.get('auto_download')
        rows = []
        for f in st['files']:
            downloading = (self._page.active_download(self._expanded)
                           and self._page.active_filename() == f.get('filename'))
            kind, text = _file_pill(f, downloading, na)
            src_text = f.get('source', '需手动获取')
            if auto_source and not f.get('downloadable'):
                src_text = '%s 自动下载' % auto_source
            mismatch = ''
            if f.get('exists') and f.get('mismatch') and not f.get('accepted'):
                mismatch = ('文件大小与期望不符：期望 %s，实际 %s'
                            % (model_store.human_size(f.get('expected')),
                               model_store.human_size(f.get('size'))))
            can_delete = (f.get('exists') and not bundled and not reuses and not na)
            rows.append({
                'filename': f.get('filename', ''),
                'sizeText': _size_text(f),
                'pillKind': kind,
                'pillText': text,
                'sourceText': '来源：%s' % src_text,
                'targetText': '目标：%s' % (f.get('target') or '-'),
                'hintText': ('' if f.get('ok') or f.get('downloadable')
                             else (f.get('manual_hint') or '')),
                'mismatchText': mismatch,
                'canDownload': (not f.get('ok') and not na
                                and bool(f.get('downloadable'))),
                'canAccept': (not f.get('ok') and not na
                              and bool(f.get('exists'))
                              and bool(f.get('mismatch'))
                              and not f.get('accepted')),
                'canDelete': can_delete,
            })
        self._files.set_rows(rows)

    def _remote_file_rows(self, mid):
        """远端模型没有本地文件，展开时给一条说明行（保持与本地卡同样的信息位）。"""
        parsed = parse_remote_id(mid) or ('', '')
        sid, real = parsed
        detail = {}
        try:
            detail = remote_servers.detail(mid) or {}
        except Exception:  # noqa: BLE001
            detail = {}
        server = {}
        try:
            server = remote_servers.get(sid) or {}
        except Exception:  # noqa: BLE001
            server = {}
        state = {}
        try:
            state = remote_servers.catalog(sid) or {}
        except Exception:  # noqa: BLE001
            state = {}
        offline = bool(state.get('offline'))
        tasks = ','.join(detail.get('tasks') or []) or '-'
        return [{
            'filename': real or mid,
            'sizeText': '服务端',
            'pillKind': 'offline' if offline else 'remote',
            'pillText': '远端离线' if offline else '远端可用',
            'sourceText': '来源：服务器 %s（%s）'
                          % (server.get('name') or sid, server.get('base_url') or ''),
            'targetText': '目标：无本地文件',
            'hintText': '该模型在服务端加载权重并执行推理，客户端不需要下载；任务：%s' % tasks,
            'mismatchText': '',
            'canDownload': False,
            'canAccept': False,
            'canDelete': False,
        }]

    # ── 交互 ──
    @Slot(str)
    def setSearch(self, text):
        self._search = text or ''
        self.reload()

    @Slot(str)
    def expand(self, mid):
        self._expanded = '' if self._expanded == mid else (mid or '')
        self.reload()

    @Slot()
    def refresh(self):
        self._page.refresh()
        self._status = '已重新检测模型状态'

    @Slot()
    def exportCsv(self):
        try:
            self._page._export_csv()
        except Exception as exc:  # noqa: BLE001
            self._status = '导出失败：%s' % exc

    @Slot()
    def importFolder(self):
        try:
            self._page._import_folder()
        except Exception as exc:  # noqa: BLE001
            self._status = '导入失败：%s' % exc

    @Slot(str)
    def downloadAll(self, mid):
        self._page.start_download(mid)
        self._busy = self._page.active_download()
        self.progressChanged.emit()

    @Slot(str, str)
    def downloadFile(self, mid, filename):
        self._page.start_download(mid, [filename])
        self._busy = self._page.active_download()
        self.progressChanged.emit()

    @Slot(str, str)
    def pickLocal(self, mid, filename):
        self._page.pick_local(mid, filename)
        self.reload()

    @Slot(str, str)
    def acceptSize(self, mid, filename):
        self._page.accept_size(mid, filename)
        self.reload()

    @Slot(str, str)
    def deleteFile(self, mid, filename):
        self._page.delete_file(mid, filename)
        self.reload()

    @Slot()
    def pause(self):
        self._page.pause_download()
        self._status = '已请求暂停（.part 保留，可继续下载）'

    # ── 进度（父类卡片回调的 QML 版）──
    def show_progress(self, index, total, filename):
        self._progress_text = '第 %d/%d 个文件：%s' % (index, total, filename)
        self._percent = 0
        self._busy = True
        self.progressChanged.emit()

    def update_progress(self, percent, got, expected):
        self._percent = int(percent)
        self._progress_text = '%s / %s（%d%%）' % (
            model_store.human_size(got), model_store.human_size(expected), percent)
        self.progressChanged.emit()

    def finish_progress(self):
        self._busy = False
        self._percent = 0
        self._progress_text = ''
        self.progressChanged.emit()


class ModelManagerQmlPage(Interface):
    """QML 外观的模型管理页：清单与下载线程由控制器持有。"""

    _qml_page = True

    def __init__(self, parent=None):
        super().__init__('ModelManagerInterface', parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self._bridge = ModelManagerBridge(self)
        self._theme = ThemeBridge(self)
        self._ctl = ModelManagerController(
            self,
            on_changed=self._bridge.reload,
            on_show_progress=self._bridge.show_progress,
            on_update_progress=self._bridge.update_progress,
            on_finish_progress=self._bridge.finish_progress)
        qml_file = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            'qml', 'AppUi', 'ModelManagerPage.qml')
        self._host = QmlHost(qml_file, self._bridge, parent=self,
                             object_name='ModelManagerQmlView',
                             tokens=self._theme)
        if not self._host.load_ok:
            raise RuntimeError(self._host.load_error or 'QML 加载失败')
        layout.addWidget(self._host, 1)
        self._bridge.reload()

    # ── 业务动作转发给控制器（bridge 与 QML 按钮都走这些名字）──
    def refresh(self):
        ctl = getattr(self, '_ctl', None)
        if ctl is not None:
            ctl.refresh()

    def active_download(self, model_id: str = None) -> bool:
        return self._ctl.active_download(model_id)

    def active_filename(self):
        return self._ctl.active_filename()

    def start_download(self, model_id: str, filenames: list = None):
        self._ctl.start_download(model_id, filenames)

    def pause_download(self):
        self._ctl.pause_download()

    def pick_local(self, model_id: str, filename: str):
        self._ctl.pick_local(model_id, filename)

    def accept_size(self, model_id: str, filename: str):
        self._ctl.accept_size(model_id, filename)

    def delete_file(self, model_id: str, filename: str):
        self._ctl.delete_file(model_id, filename)

    def _export_csv(self):
        self._ctl.export_csv()

    def _import_folder(self):
        self._ctl.import_folder()

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()
