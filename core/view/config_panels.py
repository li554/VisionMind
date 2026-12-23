# SPDX-License-Identifier: MIT
"""设置页三个专用面板的数据层：项目设置 / 快捷键 / AI 提供商。

这三页早先由已删除的 QWidget 设置页用控件实现（project_combo、roi_x_edit、
task_type_combo、ShortcutItem、AIProviderSection）。QML 页没有这些控件，所以读写
集中到本模块，QML 只渲染行与回调槽，避免界面代码再复制一份业务逻辑。

写回走 core/view/config_actions.py 里的纯数据函数（save_project_setting /
on_defect_category_changed / persist_prompts / persist_examples），它们不碰控件，
因此 QML 页与面板数据层可以安全共用。
"""

import json
import os

from core.common.project_settings import project_settings
from core.common.config import Config
from core.common.settings import settings


# ── 公共 ──

def _projects_root():
    return settings.get('outputs_root') or Config.PROJECTS_DIR


def project_names(project_service=None):
    """项目列表（只取名称）。

    先问项目服务；服务没注入（例如 QML 页在测试或插件页里单独构造）时直接扫项目目录，
    避免下拉框因为「没人注入服务」而永远空着。
    """
    rows = []
    try:
        if project_service is not None:
            for p in project_service.get_all_projects() or []:
                name = (p or {}).get('name') or ''
                if name:
                    rows.append(name)
    except Exception as exc:  # noqa: BLE001
        print('[ConfigPanels] 读取项目列表失败: %s' % exc)
    if not rows:
        root = _projects_root()
        try:
            for entry in sorted(os.listdir(root)):
                if os.path.exists(os.path.join(root, entry, 'project_info.json')):
                    rows.append(entry)
        except Exception as exc:  # noqa: BLE001
            print('[ConfigPanels] 扫描项目目录失败: %s' % exc)
    return rows


def current_project_name():
    return project_settings.name or settings.get('current_project_name', '') or ''


def project_info(name=None):
    name = name or current_project_name()
    if not name:
        return {}
    path = os.path.join(_projects_root(), name, 'project_info.json')
    if not os.path.exists(path):
        return {}
    try:
        with open(path, 'r', encoding='utf-8-sig') as fh:
            return json.load(fh) or {}
    except Exception as exc:  # noqa: BLE001
        print('[ConfigPanels] 读取 project_info 失败: %s' % exc)
        return {}


# ── 项目设置 ──

def task_types():
    """可标注的任务类型：[{id, name}]（内置 + 插件贡献）。"""
    rows = []
    try:
        from core.common.task_registry import task_registry
        for task in task_registry.all():
            if not getattr(task, 'annotatable', True):
                continue
            rows.append({'id': task.id, 'name': task.name})
    except Exception as exc:  # noqa: BLE001
        print('[ConfigPanels] 读取任务类型失败: %s' % exc)
    return rows


def current_task_id():
    info = project_info()
    raw = project_settings.get('task_type') or info.get('task_type')
    try:
        from core.service.project_service import normalize_task_type
        tid = normalize_task_type(raw)
    except Exception:  # noqa: BLE001
        tid = raw or ''
    return tid


def export_formats(task_id=None):
    tid = task_id or current_task_id()
    try:
        from core.service.export_dispatcher import export_dispatcher
        return list(export_dispatcher.ui_formats(tid) or [])
    except Exception as exc:  # noqa: BLE001
        print('[ConfigPanels] 读取导出格式失败: %s' % exc)
        return []


def current_export_format(task_id=None):
    tid = task_id or current_task_id()
    formats = export_formats(tid)
    info = project_info()
    value = project_settings.get('export_format') or info.get('export_format') or ''
    if value and value in formats:
        return value
    try:
        from core.service.export_dispatcher import export_dispatcher
        fallback = export_dispatcher.default_format(tid)
    except Exception:  # noqa: BLE001
        fallback = ''
    if fallback and fallback in formats:
        return fallback
    return formats[0] if formats else ''


def roi_values():
    """ROI 文本（[x, y, w, h]），留空表示未设置。

    project_info 里 ROI 是列表 [x, y, w, h]；老配置里也出现过 {'x':..,'y':..} 形态，
    两种都接受，避免只有一个键形态时抛异常把整块面板数据带空。
    """
    roi = project_settings.get('roi')
    if isinstance(roi, dict):
        seq = [roi.get('x'), roi.get('y'), roi.get('w'), roi.get('h')]
    elif roi:
        seq = list(roi)[:4]
    else:
        seq = []
    if len(seq) < 4:
        return ['', '', '', '']
    return ['' if v is None else str(v) for v in seq]


def category_rows(page=None):
    """缺陷类别：[{name, checked}]，勾选来源优先项目设置。"""
    info = project_info()
    categories = info.get('categories') or {}
    names = list(categories.values()) if isinstance(categories, dict) else list(categories or [])
    checked = set(project_settings.get('defect_categories')
                  or info.get('defect_categories') or [])
    return [{'name': str(n), 'checked': str(n) in checked} for n in names if n]


def prompt_rows():
    info = project_info()
    prompts = list(project_settings.get('prompt_library')
                   or info.get('prompt_library') or [])
    rows = []
    for item in prompts:
        text = (item or {}).get('text') or ''
        if text:
            rows.append({'text': text, 'checked': bool(item.get('checked', True))})
    return rows


def _selected_example_names():
    """当前项目已勾选的示例名集合（项目设置优先，project_info.json 兜底）。"""
    return set(project_settings.get('selected_examples')
               or project_info().get('selected_examples') or [])


def example_rows(page=None):
    """示例：[{name, label, checked}]，扫描 <项目>/support_sets。"""
    name = current_project_name()
    rows = []
    try:
        if page is not None and hasattr(page, '_load_examples_for_project'):
            examples = page._load_examples_for_project(name) or []
        else:
            examples = []
    except Exception as exc:  # noqa: BLE001
        print('[ConfigPanels] 读取示例失败: %s' % exc)
        examples = []
    selected = _selected_example_names()
    for ex in examples:
        ex_name = ex.get('name') or ''
        if not ex_name:
            continue
        category = ex.get('category') or ''
        rows.append({
            'name': ex_name,
            'label': ('%s [%s]' % (ex_name, category)) if category else ex_name,
            'checked': ex_name in selected,
        })
    return rows


def toggle_example(name, checked, page=None):
    """勾选/取消示例，返回 (ok, message)。

    QML 页没有 QWidget 的示例复选框缓存（_selected_examples_cache 只在父类 _init_ui /
    _reload_examples_section 里赋值），所以每次都从当前项目的设置读基线；否则切换项目后
    第一次点击会把上一个项目的选择写进当前项目。
    """
    name = str(name or '').strip()
    if not name:
        return False, '示例名称为空'
    selected = _selected_example_names()
    if checked:
        selected.add(name)
    else:
        selected.discard(name)
    names = sorted(selected)
    persist = getattr(page, '_persist_examples', None)
    if callable(persist):
        persist(names)
    else:
        project_settings.set('selected_examples', names)
    return True, '%s示例 %s' % ('勾选' if checked else '取消', name)


def save_roi(values):
    """保存 ROI；全部留空=清除。返回 (ok, message)。"""
    vals = []
    for raw in values or []:
        text = str(raw or '').strip()
        if not text:
            vals.append(None)
            continue
        try:
            vals.append(int(float(text)))
        except (TypeError, ValueError):
            vals.append(None)
    if all(v is None for v in vals):
        project_settings.set('roi', None)
        return True, '已清除 ROI'
    if any(v is None for v in vals) or len(vals) < 4:
        return False, 'X/Y/宽度/高度需要完整填写数字'
    project_settings.set('roi', vals)
    return True, 'ROI 已保存：%s' % vals


# ── 快捷键 ──

def shortcut_groups():
    """[{category, items: [{action_id, description, key, default_key}]}]"""
    groups = []
    try:
        from core.common.shortcut_manager import ShortcutManager
        sm = ShortcutManager.instance()
        for category in sm.get_categories():
            items = []
            for info in sm.get_by_category(category):
                items.append({
                    'action_id': info.action_id,
                    'description': info.description,
                    'key': info.key or '',
                    'default_key': getattr(info, 'default_key', '') or '',
                })
            if items:
                groups.append({'category': str(category), 'items': items})
    except Exception as exc:  # noqa: BLE001
        print('[ConfigPanels] 读取快捷键失败: %s' % exc)
    return groups


def set_shortcut(action_id, key):
    """返回 (ok, message)。冲突时拒绝并给出冲突动作。"""
    try:
        from core.common.shortcut_manager import ShortcutManager
        sm = ShortcutManager.instance()
    except Exception as exc:  # noqa: BLE001
        return False, '快捷键服务不可用：%s' % exc
    key = (key or '').strip()
    if not action_id:
        return False, '缺少动作 id'
    conflict = ''
    try:
        conflict = sm.is_conflict(key, exclude_action=action_id) if key else ''
    except Exception:  # noqa: BLE001
        conflict = ''
    if conflict:
        return False, '快捷键 %s 已被「%s」占用' % (key, conflict)
    sm.set_key(action_id, key)
    return True, '已保存：%s → %s' % (action_id, key or '（无）')


def reset_shortcut(action_id):
    try:
        from core.common.shortcut_manager import ShortcutManager
        ShortcutManager.instance().reset_key(action_id)
        return True, '已恢复默认：%s' % action_id
    except Exception as exc:  # noqa: BLE001
        return False, '恢复失败：%s' % exc


def reset_all_shortcuts():
    try:
        from core.common.shortcut_manager import ShortcutManager
        ShortcutManager.instance().reset_all()
        return True, '已恢复全部默认快捷键'
    except Exception as exc:  # noqa: BLE001
        return False, '恢复失败：%s' % exc


# ── AI 提供商 ──

def provider_rows():
    rows = []
    try:
        from core.common import ai_providers
        active = (ai_providers.get_active_provider() or {}).get('id', '')
        # get_providers 会把环境变量/.env 中的密钥解析进副本，界面据此显示“已配置”；
        # 直接读 ensure() 的原始条目时 api_key 恒为空，已保存密钥的卡片会误显示为未配置。
        for p in ai_providers.get_providers():
            model_list = ai_providers.normalize_models(p.get('models') or [])
            rows.append({
                'pid': p.get('id', ''),
                'name': p.get('name') or p.get('id') or '',
                'base_url': p.get('base_url') or '',
                'model_list': model_list,
                'models': '，'.join(ai_providers.model_names(p.get('models') or [])),
                'default_model': p.get('default_model') or '',
                'active': p.get('id') == active,
                'has_key': bool(p.get('api_key')),
            })
    except Exception as exc:  # noqa: BLE001
        print('[ConfigPanels] 读取提供商失败: %s' % exc)
    return rows


def _split_models(text):
    text = (text or '').replace('，', ',').replace(';', ',').replace('；', ',')
    return [part.strip() for part in text.split(',') if part.strip()]


def save_provider(pid, name='', base_url='', api_key=None,
                  models='', default_model=''):
    """新增或更新提供商。pid 为空=新增。返回 (ok, message)。"""
    try:
        from core.common import ai_providers
    except Exception as exc:  # noqa: BLE001
        return False, '提供商服务不可用：%s' % exc
    if isinstance(models, (list, tuple)):
        # 新界面逐个模型提交对象（名称/上下文/是否支持图片）；保留用户已有元数据
        model_items = ai_providers.normalize_models(models)
    else:
        model_items = ai_providers.normalize_models(_split_models(models))
    names = ai_providers.model_names(model_items)
    if not (name or '').strip():
        return False, '请填写名称'
    if not names:
        return False, '请至少添加一个模型'
    default = default_model if default_model in names else names[0]
    try:
        if pid:
            updated = ai_providers.update_provider(
                pid, name=name.strip(), base_url=base_url, api_key=api_key,
                models=model_items, default_model=default)
            if updated is None:
                return False, '保存失败：提供商不存在'
            return True, '已保存提供商：%s' % name.strip()
        created = ai_providers.add_provider(
            name.strip(), base_url, api_key or '', model_items, default)
        return True, '已新增提供商：%s' % (created or {}).get('name', name.strip())
    except Exception as exc:  # noqa: BLE001
        return False, '保存失败：%s' % exc


def delete_provider(pid):
    try:
        from core.common import ai_providers
        if not ai_providers.delete_provider(pid):
            return False, '删除失败：提供商不存在'
        return True, '已删除提供商'
    except Exception as exc:  # noqa: BLE001
        return False, '删除失败：%s' % exc


def activate_provider(pid):
    try:
        from core.common import ai_providers
        if not ai_providers.set_active_provider(pid):
            return False, '切换失败：提供商不存在'
        return True, '已切换激活提供商'
    except Exception as exc:  # noqa: BLE001
        return False, '切换失败：%s' % exc
