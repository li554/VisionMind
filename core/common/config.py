# SPDX-License-Identifier: MIT
import os

from .app_paths import resource_root, projects_dir, weights_dir, outputs_dir
from ..version import APP_NAME as _APP_NAME, VERSION as _VERSION

class Config:
    # Debug mode - set to True to raise errors instead of catching them
    DEBUG = os.environ.get('VISIONMIND_DEBUG', 'False').lower() in ('true', '1', 'yes')
    
    # API settings
    API_BASE_URL = "http://localhost:8000/api/v1"
    
    # UI settings
    # 软件名称与版本单一事实来源：core/version.py（避免多处字面量漂移）
    APP_NAME = _APP_NAME
    VERSION = _VERSION
    
    # Theme colors (matching the React frontend)
    PRIMARY_COLOR = "#2563eb"  # blue-600
    BG_DARK = "#030712"        # gray-950
    BG_MAIN = "#1a1a1a"        # dark-grey
    BORDER_COLOR = "#333333"   # neutral-border
    
    # Paths
    # 资源根：开发态为项目根；打包态由 VISIONMIND_HOME 指向 <install>\app（只读）。
    # 可写路径（projects/outputs/weights）统一走 core.common.app_paths。
    ROOT_DIR = resource_root()
    RESOURCE_DIR = os.path.join(ROOT_DIR, "resources")
    QSS_DIR = os.path.join(RESOURCE_DIR, "qss")
    
    # Service Paths
    # 项目目录：环境变量 VISIONMIND_PROJECTS_DIR > core.json 的 outputs_root
    # > <userdata>/projects（内置默认，不依赖 D 盘；详见 core.common.app_paths.projects_dir）
    PROJECTS_DIR = projects_dir()
    MODELS_DIR = os.path.join(ROOT_DIR, "models")
    BACKEND_DIR = os.path.join(ROOT_DIR, "core", "backend")
    WEIGHTS_DIR = weights_dir()
    YOLO_DIR = os.path.join(WEIGHTS_DIR, "yolo")
    OUTPUTS_DIR = outputs_dir()
    
    # Generation Paths (legacy, generation is now a plugin)
    GENERATION_BACKEND_DIR = os.path.join(ROOT_DIR, "plugins", "generation")
