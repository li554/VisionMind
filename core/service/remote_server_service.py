# SPDX-License-Identifier: MIT
"""远端服务器服务：客户端服务器列表 + 模型目录，供 Agent 调用。

    remote.server_list
    remote.server_add name="实验室4090" url="http://192.168.137.1:8931"
    remote.refresh
    remote.models role=text
    remote.server_remove server_id=lab

远端服务器是核心能力（状态在 core.backend.remote_servers，写在
    runtime_state/remote_servers.json），与是否启用标注插件无关，因此动作在这里
注册并归属「核心 → 平台能力」。历史上这 5 条动作挂在标注页面上，卸载标注插件
会连带丢掉远端动作，已迁回核心。
"""
from core.common.action_registry import action


class RemoteServerService:
    """远端服务器域动作（注册为 remote.* action）。"""

    @action("remote.server_list", description="列出客户端登记的远程服务器及其模型数量",
            category="远端服务器", scope="agent")
    def server_list(self):
        from core.backend.remote_servers import remote_servers
        servers = remote_servers.list()
        if not servers:
            return "还没有登记远程服务器：可在设置页「远程服务器」里添加"
        lines = []
        for server in servers:
            state = remote_servers.catalog(server.get("id", ""))
            count = len(state.get("models") or [])
            status = "离线" if state.get("offline") else ("在线" if state else "未刷新")
            lines.append("[%s] %s  %s  %s，%d 个模型"
                         % (server.get("id"), server.get("name"),
                            server.get("base_url"), status, count))
        return "\n".join(lines)

    @action("remote.server_add", description="登记一台远程服务器",
            category="远端服务器", params={"name": "str", "url": "str", "token_env": "str"},
            scope="agent")
    def server_add(self, name: str = "", url: str = "", token_env: str = ""):
        from core.backend.remote_servers import remote_servers
        ok, message, sid = remote_servers.add(name, url, token_env)
        if not ok:
            return "错误: " + message
        return message + "。\n" + str(remote_servers.refresh(sid).get("message") or "")

    @action("remote.server_remove", description="移除一台远程服务器",
            category="远端服务器", params={"server_id": "str"}, scope="agent")
    def server_remove(self, server_id: str = ""):
        from core.backend.remote_servers import remote_servers
        ok, message = remote_servers.remove(server_id)
        return message if ok else "错误: " + message

    @action("remote.refresh", description="刷新远程服务器的模型列表",
            category="远端服务器", params={"server_id": "str"}, scope="agent")
    def refresh(self, server_id: str = ""):
        from core.backend.remote_servers import remote_servers
        result = remote_servers.refresh(server_id or None)
        return str(result.get("message") or "")

    @action("remote.models", description="列出远程服务器提供的模型",
            category="远端服务器", params={"role": "str", "task": "str"}, scope="agent")
    def models(self, role: str = "", task: str = ""):
        from core.backend.remote_servers import remote_servers
        ids = remote_servers.models(role or None, task or None)
        if not ids:
            return "远程服务器没有可用模型（先刷新服务器）"
        return "\n".join("%s -> %s" % (mid, remote_servers.label(mid)) for mid in ids)
