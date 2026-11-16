# SPDX-License-Identifier: AGPL-3.0-or-later
"""环境探测（packaging-plan.md P1 / 安装器流程 [3]）

由安装器以独立子进程调用，stdout 只输出一个 JSON 文档（诊断与告警走 stderr）：

    python core\\common\\env_probe.py            # 安装器：选定的 base python 直跑
    python -m core.common.env_probe             # 等价入口

约束：
- 只依赖标准库 —— 探测发生在依赖补齐之前，base 环境可能没有 PySide6 / numpy / onnxruntime；
- torch / numpy / onnxruntime 惰性探测，缺失不是错误（是否阻断由安装器按 §6 矩阵判定）；
- ORT CUDA provider 实测前把 torch\\lib 注入 PATH（Windows 下 ORT 需要 torch 携带的 CUDA DLL）。
"""
import json
import os
import struct
import sys
from datetime import datetime, timezone

# 与 requirements-deps.txt 的 S1 顶层清单保持一致（探测用名，importlib.metadata 按 PEP 503 归一匹配）
S1_NAMES = [
    "PySide6", "PySide6-Fluent-Widgets", "Markdown", "prompt_toolkit",
    "onnxruntime-gpu", "onnxruntime", "opencv-python",
    "ultralytics", "transformers", "tokenizers", "timm",
    "segment-anything", "segment-anything-hq", "Pillow",
    "pandas", "matplotlib", "scipy",
    "requests", "tqdm", "PyYAML", "rich", "python-dotenv", "openai",
]


def _pkg_version(name: str):
    try:
        from importlib.metadata import version, PackageNotFoundError
    except ImportError:  # pragma: no cover
        return None
    try:
        return version(name)
    except Exception:
        return None


def _probe_python() -> dict:
    return {
        "executable": sys.executable,
        "version": "%d.%d.%d" % sys.version_info[:3],
        "version_info": list(sys.version_info[:3]),
        "implementation": sys.implementation.name,
        "bits": struct.calcsize("P") * 8,
        "prefix": sys.prefix,
        "base_prefix": getattr(sys, "base_prefix", sys.prefix),
        "in_venv": getattr(sys, "base_prefix", sys.prefix) != sys.prefix,
    }


def _probe_platform() -> dict:
    import platform
    return {
        "system": platform.system(),
        "release": platform.release(),
        "version": platform.version(),
        "machine": platform.machine(),
        "platform": platform.platform(),
    }


def _probe_torch() -> tuple:
    """返回 (torch 节点, torch_lib 目录或 None)。"""
    node = {"installed": False, "version": None, "cuda_build": None,
            "cuda_available": None, "error": None}
    torch_lib = None
    try:
        import torch
        node["installed"] = True
        node["version"] = torch.__version__
        node["cuda_build"] = getattr(torch.version, "cuda", None)
        torch_lib = os.path.join(os.path.dirname(os.path.abspath(torch.__file__)), "lib")
        try:
            node["cuda_available"] = bool(torch.cuda.is_available())
        except Exception as e:  # 驱动不匹配 / 无设备
            node["cuda_available"] = False
            node["error"] = "cuda.is_available() 失败: %s" % e
    except Exception as e:
        node["error"] = "%s: %s" % (type(e).__name__, e)
    return node, torch_lib


def _probe_gpu(torch_node: dict) -> dict:
    gpu = {"name": None, "capability": None, "capability_arch": None, "count": 0}
    if not torch_node.get("installed") or not torch_node.get("cuda_available"):
        return gpu
    try:
        import torch
        gpu["count"] = torch.cuda.device_count()
        gpu["name"] = torch.cuda.get_device_name(0)
        major, minor = torch.cuda.get_device_capability(0)
        gpu["capability"] = "%d.%d" % (major, minor)
        gpu["capability_arch"] = "sm_%d%d" % (major, minor)
    except Exception as e:
        gpu["error"] = str(e)
    return gpu


def _probe_numpy() -> dict:
    node = {"installed": False, "version": None, "major": None, "error": None}
    try:
        import numpy
        node["installed"] = True
        node["version"] = numpy.__version__
        node["major"] = int(numpy.__version__.split(".")[0])
    except Exception as e:
        node["error"] = "%s: %s" % (type(e).__name__, e)
    return node


def _probe_torchvision() -> dict:
    node = {"installed": False, "version": None, "error": None}
    ver = _pkg_version("torchvision")
    if ver:
        node["installed"] = True
        node["version"] = ver
        try:
            import torchvision  # noqa: F401  实测可导入（与 torch 的 ABI 组合）
        except Exception as e:
            node["error"] = "import 失败: %s" % e
    return node


def _probe_s1() -> dict:
    return {name: _pkg_version(name) for name in S1_NAMES}


def _probe_ort(torch_lib) -> dict:
    """ORT 探测：注入 torch\\lib 到 PATH 后实测 providers（§5 [3]）。"""
    node = {"installed": False, "version": None, "providers": [], "device": None,
            "dll_preload": None, "error": None}
    if torch_lib and os.path.isdir(torch_lib):
        os.environ["PATH"] = torch_lib + os.pathsep + os.environ.get("PATH", "")
    try:
        import onnxruntime as ort
    except Exception as e:
        node["error"] = "%s: %s" % (type(e).__name__, e)
        return node
    node["installed"] = True
    node["version"] = getattr(ort, "__version__", None)
    try:
        node["providers"] = list(ort.get_available_providers())
    except Exception as e:
        node["error"] = "get_available_providers 失败: %s" % e
        return node
    try:
        node["device"] = ort.get_device()  # 'GPU' / 'CPU'
    except Exception:
        pass
    # 预加载 CUDA/cuDNN DLL 并实测能否加载（1.19+ 提供；失败只记录，不阻断）
    preload = getattr(ort, "preload_dlls", None)
    if callable(preload):
        try:
            preload()
            node["dll_preload"] = "ok"
        except Exception as e:
            node["dll_preload"] = "failed: %s" % e
    else:
        node["dll_preload"] = "skipped(not-supported)"
    return node


def probe() -> dict:
    py = _probe_python()
    torch_node, torch_lib = _probe_torch()
    return {
        "schema": 1,
        "probed_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "python": py,
        "platform": _probe_platform(),
        "torch": torch_node,
        "gpu": _probe_gpu(torch_node),
        "torchvision": _probe_torchvision(),
        "numpy": _probe_numpy(),
        "s1_installed": _probe_s1(),
        "ort": _probe_ort(torch_lib),
    }


if __name__ == "__main__":
    # stdout 只输出 JSON（torch 的告警走 stderr）
    print(json.dumps(probe(), ensure_ascii=False, indent=2))
