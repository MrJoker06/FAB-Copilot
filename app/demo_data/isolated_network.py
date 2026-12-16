"""Block outbound Python connections in the isolated preview process."""

import os
import socket
import sys


def restrict_outbound():
    def guard(event, args):
        if event == "socket.connect":
            address = args[1]
            # Windows asyncio implements its own wakeup pipe via socket.socketpair().
            if (os.name == "nt" and sys._getframe(1).f_code is getattr(socket.socketpair, "__code__", None)
                    and address[0] in {"127.0.0.1", "::1"}):
                return
        elif event != "socket.getaddrinfo":
            return
        raise PermissionError("本机演示不连接外部服务")

    sys.addaudithook(guard)
