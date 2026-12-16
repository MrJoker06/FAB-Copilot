"""Restrict Python clients in a dedicated synthetic web process to its LDAPS fixture."""

import os
import socket
import sys
from urllib.parse import urlsplit


def restrict_outbound():
    ldap_port = None
    if os.environ["FAB_ISOLATED_MODE"] == "ldap-test":
        ldap_port = urlsplit(os.environ["FAB_LDAP_URI"]).port

    def guard(event, args):
        if event == "socket.getaddrinfo":
            host, port = args[:2]
        elif event == "socket.connect":
            address = args[1]
            # Windows asyncio implements its own wakeup pipe via socket.socketpair().
            if (os.name == "nt" and sys._getframe(1).f_code is getattr(socket.socketpair, "__code__", None)
                    and address[0] in {"127.0.0.1", "::1"}):
                return
            if not isinstance(address, tuple):
                raise PermissionError("本机演示不连接外部服务")
            host, port = address[:2]
        else:
            return
        if ldap_port and host in {"127.0.0.1", "::1", "localhost"} and str(port) == str(ldap_port):
            return
        raise PermissionError("本机演示不连接外部服务")

    sys.addaudithook(guard)
