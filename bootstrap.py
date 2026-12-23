# SPDX-License-Identifier: MIT
"""打包态启动引导（packaging-plan.md P1）

执行链：VisionMind.exe -> base_python app\\bootstrap.py --userdata <path> -> core.main

职责（仅此三件，不含任何业务逻辑）：
1. sys.path 注入：把 <install>\\deps 前置到本进程 sys.path（不设全局 PYTHONPATH）；
2. ABI 守卫：deps 内出现 S0 包（torch / torchvision / numpy）即拒绝启动，
   import 后再断言 torch / numpy 未从 deps 加载；
3. 进入 core.main（--userdata / --home 等参数原样透传，由 main() 最早期解析）。

开发态直接 `python -m core.main` 不经过本文件；从仓库根运行本文件等价于
普通启动（无 deps 目录 -> 跳过注入与守卫，行为与开发态一致）。
"""
import os
import sys

APP_ROOT = os.path.dirname(os.path.abspath(__file__))  # 打包态 <install>\app；仓库态为项目根

# S0 包前缀：deps 内出现这些名字（含 dist-info）即拒绝启动
_S0_PREFIXES = ("torch", "torchvision", "numpy")


def _install_root() -> str:
    return os.path.dirname(APP_ROOT)


def _deps_dir() -> str:
    """私有依赖目录：显式覆盖 > 与 app 并列的 <install>\\deps。"""
    return os.environ.get("VISIONMIND_DEPS_DIR") or os.path.join(_install_root(), "deps")


def fs_violations(deps: str) -> list:
    """ABI 守卫（文件系统层）：deps 内不得存在 S0 包。"""
    if not deps or not os.path.isdir(deps):
        return []
    bad = []
    for entry in os.listdir(deps):
        low = entry.lower()
        if any(low == p or low.startswith(p + "-") or low.startswith(p + "_") or low.startswith(p + ".")
               for p in _S0_PREFIXES):
            bad.append(entry)
    return sorted(bad)


def _import_guard(deps: str) -> list:
    """ABI 守卫（import 层）：torch / numpy 不得从 deps 加载。

    硬阻断仅针对 deps 阴影；来源在 base prefix 之外（如 pip --user 安装）
    只提示不阻断 —— 那是解释器自身解析的合法来源，与 deps 覆盖风险不同。
    """
    problems = []
    dep_real = os.path.normcase(os.path.realpath(deps))
    for name in ("torch", "numpy"):
        try:
            mod = __import__(name)
            f = os.path.normcase(os.path.realpath(mod.__file__))
            if f.startswith(dep_real + os.sep):
                problems.append("%s 从 deps 加载: %s" % (name, mod.__file__))
            else:
                prefix = os.path.normcase(os.path.realpath(sys.prefix))
                tag = "" if f.startswith(prefix + os.sep) else "（不在 base prefix 下，仅提示）"
                print("[bootstrap] %s %s <- %s%s" % (name, getattr(mod, "__version__", "?"), mod.__file__, tag))
        except Exception as e:
            # import torch 失败是唯一阻断项（安装器探测阶段已拦截，此处兜底）
            problems.append("import %s 失败: %s" % (name, e))
    return problems


def _maybe_set_default_userdata(argv: list) -> None:
    """未显式指定 userdata 时的默认归属（仅打包态生效）。

    打包态标记 = env.json 存在（安装器写入，见 packaging-plan.md §3 env.json 合同）。
    - 安装目录可写 -> <install>（便携 zip 模式，配置/插件/会话等直接位于根下）；
    - 否则 -> %LOCALAPPDATA%\\VisionMind（安装版，免管理员）。
    开发态无 env.json，不设置任何环境变量，行为与旧版一致。
    --userdata 参数优先（由 core.main 的 init_paths 覆盖此处默认值）。
    """
    if os.environ.get("VISIONMIND_USERDATA") or "--userdata" in argv:
        return
    local = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    install = _install_root()
    install_markers = [
        os.path.join(install, "settings", "env.json"),
    ]
    local_markers = [
        os.path.join(local, "VisionMind", "settings", "env.json"),
    ]
    has_install = any(os.path.exists(p) for p in install_markers)
    has_local = any(os.path.exists(p) for p in local_markers)
    if not (has_install or has_local):
        return  # 开发态 / 未安装：不动
    target = os.path.join(local, "VisionMind")
    if has_install:
        try:
            probe = os.path.join(install, ".write_probe")
            with open(probe, "w") as f:
                f.write("x")
            os.remove(probe)
            target = install
        except Exception:
            pass
    os.environ["VISIONMIND_USERDATA"] = target
    print("[bootstrap] userdata 默认归属: %s" % target)


def main() -> int:
    deps = _deps_dir()

    # 1) ABI 守卫（注入前，文件系统层）
    bad = fs_violations(deps)
    if bad:
        print("[bootstrap] 启动被拒绝：deps 中存在 S0 包 %s。\n"
              "  原因：torch/torchvision/numpy 必须由用户环境唯一提供，deps 内同名会破坏 ABI。\n"
              "  办法：删除 deps 目录中的 %s 后重试。" % (bad, ", ".join(bad)),
              file=sys.stderr)
        return 2

    # 2) sys.path 注入（仅本进程，不写全局）
    if os.path.isdir(deps):
        sys.path.insert(0, deps)
        print("[bootstrap] 已注入私有依赖目录: %s" % deps)

    # 3) ABI 守卫（import 层）
    if os.path.isdir(deps):
        problems = _import_guard(deps)
        if problems:
            print("[bootstrap] 启动被拒绝：ABI 守卫失败:\n  %s\n"
                  "  办法：删除 deps 目录中的 torch/torchvision/numpy 后重试。"
                  % "\n  ".join(problems), file=sys.stderr)
            return 2

    # 4) userdata 默认归属（仅打包态）
    _maybe_set_default_userdata(sys.argv)

    # 5) 进入应用（bootstrap.py 与 core/ 同居 app 根，显式入 path 兜底）
    if APP_ROOT not in sys.path:
        sys.path.insert(0, APP_ROOT)
    from core.main import main as app_main
    app_main()  # 内部 sys.exit(app.exec())，正常不返回
    return 0


if __name__ == "__main__":
    sys.exit(main())
