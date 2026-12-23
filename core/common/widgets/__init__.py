# SPDX-License-Identifier: MIT
"""公共 QWidget 组件包。

包级导出保持惰性：widgets 下的模块会被主题、对话框基类等基础设施导入，
若在这里急切导入示例库/提示词库对话框，会把它们依赖的第三方控件库
一并拉进 import 链。
"""

_LAZY_EXPORTS = {
    "ExampleLibraryDialog": (".example_selection_dialog", "ExampleLibraryDialog"),
    "PromptLibraryDialog": (".prompt_library_dialog", "PromptLibraryDialog"),
}


def __getattr__(name):
    target = _LAZY_EXPORTS.get(name)
    if target is None:
        raise AttributeError("module %r has no attribute %r" % (__name__, name))
    import importlib
    module = importlib.import_module(target[0], __name__)
    return getattr(module, target[1])
