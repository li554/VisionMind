# SPDX-License-Identifier: MIT
"""示例模型包装类：演示"模型也可以是插件"。

真正的包装类需要实现本应用的推理接口（load / predict 等）。这里只提供
最小可注册的骨架，便于阅读贡献点协议；不要用它做实际推理。
"""


class ExampleEdgeSeg:
    """最小可用的模型包装类骨架。"""

    name = "example_edge_seg"

    def __init__(self, weight_path=None, img_size=512, device=None):
        self.weight_path = weight_path
        self.img_size = img_size
        self.device = device

    def is_ready(self):
        """权重是否就绪（示例里只看路径是否存在）。"""
        import os
        return bool(self.weight_path) and os.path.exists(self.weight_path)

    def predict(self, image):
        raise NotImplementedError("示例插件不包含真实推理实现")
