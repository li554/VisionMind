# SPDX-License-Identifier: MIT
"""设置页的纯数据动作。

原先这些方法挂在 QWidget 版 ConfigInterface 上，但 QML 设置页只用到它们的
副作用（写 project_info.json、通知标注界面刷新），没有一处依赖控件。抽成
模块函数后，QML 页与 core/view/config_panels.py 都能直接复用。
"""

import json
import os

from core.common.config import Config
from core.common.project_settings import project_settings
from core.common.settings import settings


def annotation_auto(plugin_manager):
    """取标注界面的 AutoAnnotationService；标注插件未加载时返回 None。"""
    try:
        if plugin_manager is None:
            return None
        mw = getattr(getattr(plugin_manager, 'context', None), '_main_window', None)
        if mw is None:
            return None
        interface = mw.find_interface('AnnotationInterface')
        if interface is None:
            return None
        return getattr(interface, 'auto', None)
    except Exception:  # noqa: BLE001
        return None


def is_active_project() -> bool:
    """当前项目是否为应用的活动项目（决定要不要同步标注服务运行时）。"""
    return bool(project_settings.name) and \
        project_settings.name == settings.get('current_project_name', '')


def save_project_setting(key, value):
    """写一个项目级设置（project_info.json）。"""
    project_settings.set(key, value)


def persist_prompts(prompts, plugin_manager=None):
    """保存提示词库，并同步到标注服务的运行时上下文。"""
    prompts = list(prompts)
    project_settings.set('prompt_library', prompts)
    if is_active_project():
        auto = annotation_auto(plugin_manager)
        if auto is not None:
            try:
                auto.context.prompt_library = list(prompts)
                auto.save_prompt_library()
            except Exception as exc:  # noqa: BLE001
                print('[ConfigActions] 同步提示词到标注服务失败: %s' % exc)


def persist_examples(names, plugin_manager=None):
    """保存示例选中状态，并同步到标注服务。"""
    names = sorted(names)
    project_settings.set('selected_examples', names)
    if is_active_project():
        auto = annotation_auto(plugin_manager)
        if auto is not None:
            try:
                auto.set_examples(names)
            except Exception as exc:  # noqa: BLE001
                print('[ConfigActions] 同步示例选择到标注服务失败: %s' % exc)


def on_defect_category_changed(cat_name, checked):
    """缺陷类别勾选变更：更新项目设置中的 defect_categories 列表。"""
    current = list(project_settings.get('defect_categories') or [])
    if checked and cat_name not in current:
        current.append(cat_name)
    elif not checked and cat_name in current:
        current.remove(cat_name)
    save_project_setting('defect_categories', current)


def refresh_annotation_roi(plugin_manager):
    """ROI 变化后让标注画布重绘（非活动项目或没有标注界面时静默跳过）。"""
    if not is_active_project():
        return
    try:
        if plugin_manager is None:
            return
        mw = getattr(getattr(plugin_manager, 'context', None), '_main_window', None)
        if mw is None:
            return
        interface = mw.find_interface('AnnotationInterface')
        if interface is None:
            return
        draw_area = getattr(interface, 'draw_area', None)
        if draw_area is not None:
            draw_area.update()
    except Exception:  # noqa: BLE001
        pass


def list_examples_for_project(project_name):
    """扫描指定项目的 support_sets 目录，返回示例列表 [{name, category}]。"""
    examples = []
    if not project_name:
        return examples
    projects_root = settings.get('outputs_root') or Config.PROJECTS_DIR
    support_dir = os.path.join(projects_root, project_name, 'support_sets')
    if not os.path.isdir(support_dir):
        return examples
    for folder in sorted(os.listdir(support_dir)):
        info_path = os.path.join(support_dir, folder, 'info.json')
        if not os.path.isfile(info_path):
            continue
        try:
            with open(info_path, 'r', encoding='utf-8-sig') as f:
                info = json.load(f)
            examples.append({
                'name': info.get('name', folder),
                'category': info.get('category', ''),
            })
        except Exception:  # noqa: BLE001
            continue
    return examples
