"""Start the real ASGI listener without a port race or inherited app settings."""
import secrets
import socket
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import uvicorn

from .service import create_service


@contextmanager
def serve(password=None, *, application=None, **kwargs):
    with tempfile.TemporaryDirectory(prefix="literag-test-") as tmp, socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        password = password or secrets.token_urlsafe(16)
        app = application or create_service(Path(tmp), password=password, **kwargs)
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, log_level="error", access_log=False, ws="none"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            end = time.monotonic() + 6
            while not server.started:
                if not thread.is_alive() or time.monotonic() > end:
                    raise RuntimeError("liteRAG listener failed to start")
                time.sleep(0.02)
            yield f"http://127.0.0.1:{port}", app.state, password
        finally:
            server.should_exit = True
            thread.join(timeout=6)
            if thread.is_alive():
                raise RuntimeError("liteRAG did not stop")
