"""Launch a full but isolated local FAB Insight preview instance."""

from __future__ import annotations

import argparse
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

from fab_isolated import isolated_environment


PROJECT = Path(__file__).resolve().parent


def _wait_for_preview(port: int, nonce: str, process: subprocess.Popen[object]) -> bool:
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/login",
        headers={"Host": f"127.0.0.1:{port}"},
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for _ in range(600):
        if process.poll() is not None:
            return False
        try:
            with opener.open(request, timeout=0.5) as response:
                if (
                    response.status == 200
                    and response.headers.get("X-Fab-Preview-Nonce") == nonce
                ):
                    return True
        except (OSError, urllib.error.URLError):
            time.sleep(0.1)
    return False


def _require_available_loopback_port(port: int) -> None:
    """Fail before creating credentials when the requested local port is busy.

    The readiness nonce protects against a race after this check.  This early
    probe covers the common and more dangerous case: an unrelated local
    process was already listening, so a launcher must not wait on it or create
    a hand-off ticket for it.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        # Linux can retain accepted connections in TIME_WAIT after a clean
        # stop. Match the server's port reuse there, never Windows port sharing.
        if sys.platform != "win32":
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind(("127.0.0.1", port))
            probe.listen(1)
        except OSError as error:
            raise RuntimeError(
                f"Preview port 127.0.0.1:{port} is already in use; choose another port."
            ) from error


def _instance_path(keep_data: bool, port: int) -> Path:
    parent = PROJECT / "runtime" / "quick_start"
    if parent.resolve() != parent:
        raise RuntimeError("Preview root must not be redirected")
    parent.mkdir(parents=True, exist_ok=True)
    if keep_data:
        target = parent / f"kept-{port}"
        marker = target / ".fab-preview"
        if target.resolve() != target or (target.exists() and not marker.is_file()):
            raise RuntimeError("Refusing to reuse an unmarked or redirected directory")
        if not target.exists():
            target.mkdir(mode=0o700)
            marker.write_text("isolated preview\n", encoding="utf-8")
        if any(path.resolve() != path for path in target.rglob("*")):
            raise RuntimeError("Redirected preview data is not allowed")
        return target
    return Path(tempfile.mkdtemp(prefix=f"preview-{port}-", dir=parent))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8890)
    parser.add_argument("--keep-data", action="store_true")
    parser.add_argument("--seed-days", type=int, default=7)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535 or args.seed_days <= 0:
        parser.error("port and seed-days must be positive")

    _require_available_loopback_port(args.port)
    instance = _instance_path(args.keep_data, args.port)
    ticket = secrets.token_urlsafe(32)
    mock_password = secrets.token_urlsafe(32)
    ready_nonce = secrets.token_urlsafe(24)
    ticket_expiry = str(time.time() + 300)
    env = isolated_environment(
        PROJECT,
        instance,
        mode="preview",
        extra={
            "FAB_PREVIEW_MODE": "1",
            "FAB_PREVIEW_TICKET": ticket,
            "FAB_PREVIEW_TICKET_EXPIRES_AT": ticket_expiry,
            "FAB_PREVIEW_READY_NONCE": ready_nonce,
            "FAB_EMPLOYEE_LOGIN_MODE": "local_mock",
            "FAB_INITIAL_SUPER_ADMIN_ID_NO": "MOCK014",
            "FAB_MOCK_EMPLOYEE_PASSWORD": mock_password,
            "FAB_SHIFT_BOARD_DEPARTMENTS": "PH",
            "FAB_SHIFT_BOARD_SCHEDULE": "day-night",
            "FAB_DUTY_CHECKLIST_SOURCE": "gan",
        },
    )
    command = [
        sys.executable,
        str(PROJECT / "run.py"),
        "--source-mode",
        "worktree",
        "--host",
        "127.0.0.1",
        "--port",
        str(args.port),
        "--seed-days",
        str(args.seed_days),
    ]
    print(f"Preview runtime: {instance}", flush=True)
    print("Preview identity: 小满（MOCK014，MFG，超级管理员）", flush=True)
    handoff = instance / "login-url.txt"
    handoff.unlink(missing_ok=True)
    process = subprocess.Popen(command, cwd=PROJECT, env=env)
    try:
        if _wait_for_preview(args.port, ready_nonce, process):
            url = f"http://127.0.0.1:{args.port}/login#{ticket}"
            print("Preview is ready on loopback only.")
            if args.no_browser or not webbrowser.open(url):
                handoff.write_text(url + "\n", encoding="utf-8")
                try:
                    handoff.chmod(0o600)
                except OSError:
                    pass
                print(f"One-time preview link file: {handoff}", flush=True)
        elif process.poll() is None:
            print("Preview did not become ready", file=sys.stderr)
            process.terminate()
        return process.wait()
    except KeyboardInterrupt:
        process.wait(timeout=20)
        return 130
    finally:
        handoff.unlink(missing_ok=True)
        temporary_parent = (PROJECT / "runtime" / "quick_start").resolve()
        if (
            not args.keep_data
            and instance.exists()
            and instance.resolve().parent == temporary_parent
        ):
            shutil.rmtree(instance, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
