"""Local-only break-glass console, independent of the FAB application state.

This module deliberately has no imports from :mod:`app`.  It only owns its
own credential, audit file, and short-lived in-memory sessions.  It cannot
inspect business data, change FAB roles, or bring the normal application up.
"""

from __future__ import annotations

import argparse
import base64
import getpass
import hashlib
import hmac
import json
import os
import secrets
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from http import HTTPStatus
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

_PBKDF2_ROUNDS = 600_000
_SESSION_SECONDS = 15 * 60
_LAUNCH_SECONDS = 5 * 60
_LOCKOUT_SECONDS = 15 * 60
_MAX_FAILURES = 5
_MAX_BODY = 4096
_COOKIE = "fab_recovery_session"
_BOOTSTRAP_COOKIE = "fab_recovery_bootstrap"
_CREDENTIAL_FILE = "credentials.json"
_AUDIT_FILE = "audit.jsonl"


class RecoveryError(ValueError):
    """A request that must fail without revealing recovery state."""


def _hash_password(password: str, salt: bytes) -> str:
    return base64.b64encode(
        hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _PBKDF2_ROUNDS)
    ).decode("ascii")


def _validate_password(password: str) -> None:
    if len(password) < 12:
        raise RecoveryError("应急密码至少需要 12 个字符")


def _write_private(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(content, encoding="utf-8")
    try:
        os.chmod(temporary, 0o600)
    except OSError:
        pass
    temporary.replace(path)


def _credentials_path(directory: Path) -> Path:
    return directory / _CREDENTIAL_FILE


def initialize(directory: Path, password: str, *, current_password: str | None = None) -> None:
    """Create or rotate the local recovery credential.

    Rotation requires the previous credential.  No account is created silently
    by ``--recovery`` so a normal application outage cannot create authority.
    """
    _validate_password(password)
    path = _credentials_path(directory)
    if path.exists() and (current_password is None or not verify_password(directory, current_password)):
        raise RecoveryError("现有应急凭据验证失败")
    salt = secrets.token_bytes(16)
    _write_private(
        path,
        json.dumps(
            {"version": 1, "salt": base64.b64encode(salt).decode("ascii"), "hash": _hash_password(password, salt)},
            ensure_ascii=False,
            separators=(",", ":"),
        )
        + "\n",
    )


def configured(directory: Path) -> bool:
    return _credentials_path(directory).is_file()


def verify_password(directory: Path, password: str) -> bool:
    try:
        value = json.loads(_credentials_path(directory).read_text(encoding="utf-8"))
        salt = base64.b64decode(value["salt"], validate=True)
        stored = value["hash"]
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
        return False
    return hmac.compare_digest(_hash_password(password, salt), stored)


def _audit(directory: Path, action: str, outcome: str) -> None:
    entry = {"at": int(time.time()), "action": action, "outcome": outcome}
    path = directory / _AUDIT_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as output:
        output.write(json.dumps(entry, separators=(",", ":")) + "\n")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


@dataclass
class RecoveryState:
    directory: Path
    clock: Callable[[], float] = time.time
    sessions: dict[str, float] = field(default_factory=dict)
    launches: dict[str, float] = field(default_factory=dict)
    bootstraps: dict[str, float] = field(default_factory=dict)
    failures: int = 0
    locked_until: float = 0.0
    lock: threading.Lock = field(default_factory=threading.Lock)

    def create_launch(self) -> str:
        token = secrets.token_urlsafe(32)
        with self.lock:
            self.launches[token] = self.clock() + _LAUNCH_SECONDS
        return token

    def exchange_launch(self, token: str) -> str | None:
        with self.lock:
            expires = self.launches.pop(token, 0.0)
            if expires <= self.clock():
                _audit(self.directory, "launch", "expired")
                return None
            bootstrap = secrets.token_urlsafe(32)
            self.bootstraps[bootstrap] = self.clock() + _LAUNCH_SECONDS
            _audit(self.directory, "launch", "login_required")
            return bootstrap

    def login(self, bootstrap: str, password: str) -> str:
        with self.lock:
            now = self.clock()
            expires = self.bootstraps.get(bootstrap, 0.0)
            if expires <= now:
                self.bootstraps.pop(bootstrap, None)
                _audit(self.directory, "login", "bootstrap_expired")
                raise RecoveryError("本机引导已过期，请重新启动应急入口")
            if self.locked_until > now:
                _audit(self.directory, "login", "locked")
                raise RecoveryError("应急账户暂时锁定")
            if not verify_password(self.directory, password):
                self.failures += 1
                if self.failures >= _MAX_FAILURES:
                    self.locked_until = now + _LOCKOUT_SECONDS
                    self.failures = 0
                _audit(self.directory, "login", "denied")
                raise RecoveryError("应急密码无效")
            self.bootstraps.pop(bootstrap, None)
            self.failures = 0
            session = secrets.token_urlsafe(32)
            self.sessions[session] = now + _SESSION_SECONDS
            _audit(self.directory, "login", "ok")
            return session

    def active(self, session: str) -> bool:
        with self.lock:
            expires = self.sessions.get(session, 0.0)
            if expires <= self.clock():
                self.sessions.pop(session, None)
                return False
            return True

    def logout(self, session: str) -> None:
        with self.lock:
            self.sessions.pop(session, None)
        _audit(self.directory, "logout", "ok")

    def change_password(self, current: str, new: str) -> None:
        with self.lock:
            now = self.clock()
            if self.locked_until > now:
                _audit(self.directory, "password_change", "locked")
                raise RecoveryError("应急账户暂时锁定")
            if not verify_password(self.directory, current):
                self.failures += 1
                if self.failures >= _MAX_FAILURES:
                    self.locked_until = now + _LOCKOUT_SECONDS
                    self.failures = 0
                _audit(self.directory, "password_change", "denied")
                raise RecoveryError("当前应急密码无效")
            initialize(self.directory, new, current_password=current)
            self.failures = 0
            # A credential rotation ends every recovery browser session.
            self.sessions.clear()
            self.bootstraps.clear()
        _audit(self.directory, "password_change", "ok")


def _named_cookie(header: str | None, name: str) -> str:
    cookie = SimpleCookie()
    try:
        cookie.load(header or "")
    except (CookieError, ValueError):
        return ""
    value = cookie.get(name)
    return value.value if value else ""


def _html(title: str, body: str) -> bytes:
    return (
        "<!doctype html><html lang=\"zh-CN\"><meta charset=\"utf-8\">"
        f"<title>{title}</title><body><main><h1>{title}</h1>{body}</main></body></html>"
    ).encode()


def handler_factory(state: RecoveryState):
    class RecoveryHandler(BaseHTTPRequestHandler):
        server_version = "FAB-Recovery"
        sys_version = ""

        def log_message(self, format: str, *args) -> None:
            return

        def _valid_request(self) -> bool:
            client = self.client_address[0]
            host = self.headers.get("Host", "").lower()
            expected = f"127.0.0.1:{self.server.server_port}"
            forwarded = any(key.lower() == "forwarded" or key.lower().startswith("x-forwarded-") for key in self.headers)
            return client == "127.0.0.1" and host == expected and len(self.headers.get_all("Host", [])) == 1 and not forwarded

        def _reject(self, status: HTTPStatus = HTTPStatus.FORBIDDEN) -> None:
            self.send_response(status)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def _send(self, status: HTTPStatus, payload: bytes, *, content_type: str = "text/html; charset=utf-8", cookie: str | None = None, location: str | None = None) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; base-uri 'none'")
            if cookie:
                self.send_header("Set-Cookie", cookie)
            if location:
                self.send_header("Location", location)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            if payload:
                self.wfile.write(payload)

        def _session(self) -> str | None:
            value = _named_cookie(self.headers.get("Cookie"), _COOKIE)
            return value if state.active(value) else None

        def _bootstrap(self) -> str:
            return _named_cookie(self.headers.get("Cookie"), _BOOTSTRAP_COOKIE)

        def _origin_ok(self) -> bool:
            origin = self.headers.get("Origin")
            return origin == f"http://127.0.0.1:{self.server.server_port}"

        def _body(self) -> bytes | None:
            supplied = self.headers.get("Content-Length")
            if supplied is None:
                self._reject(HTTPStatus.LENGTH_REQUIRED)
                return None
            try:
                length = int(supplied)
            except ValueError:
                self._reject(HTTPStatus.BAD_REQUEST)
                return None
            if length < 0:
                self._reject(HTTPStatus.BAD_REQUEST)
                return None
            if length > _MAX_BODY:
                self._reject(HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
                return None
            return self.rfile.read(length)

        def _diagnostics(self) -> dict:
            recent: list[dict] = []
            try:
                lines = (state.directory / _AUDIT_FILE).read_text(encoding="utf-8").splitlines()
                for line in lines[-10:]:
                    item = json.loads(line)
                    if isinstance(item, dict) and set(item).issubset({"at", "action", "outcome"}):
                        recent.append(item)
            except (OSError, ValueError, TypeError, json.JSONDecodeError):
                recent = []
            return {
                "status": "recovery-console",
                "listener": f"127.0.0.1:{self.server.server_port}",
                "python": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
                "credential": "configured",
                "normal_fab": "unprobed",
                "ldap": "unprobed",
                "personnel_permissions": "unprobed",
                "business_data": "unavailable",
                "recent_audit": recent,
            }

        def do_GET(self) -> None:
            if not self._valid_request():
                self._reject()
                return
            parsed = urlsplit(self.path)
            if parsed.path == "/launch":
                token = (parse_qs(parsed.query).get("ticket") or [""])[0]
                bootstrap = state.exchange_launch(token)
                if not bootstrap:
                    self._send(HTTPStatus.GONE, _html("恢复入口已失效", "<p>请从本机启动窗口重新打开入口。</p>"))
                    return
                cookie = f"{_BOOTSTRAP_COOKIE}={bootstrap}; HttpOnly; SameSite=Strict; Path=/; Max-Age={_LAUNCH_SECONDS}"
                self._send(HTTPStatus.SEE_OTHER, b"", cookie=cookie, location="/login")
                return
            if parsed.path == "/login":
                if not self._bootstrap():
                    self._reject(HTTPStatus.UNAUTHORIZED)
                    return
                self._send(
                    HTTPStatus.OK,
                    _html("FAB 本机应急恢复登录", "<p>请输入独立应急账号密码。此页面不能访问正式人员或业务数据。</p><form method=\"post\" action=\"/login\"><label>应急密码 <input name=\"password\" type=\"password\" required autofocus></label><button>登录</button></form>"),
                )
                return
            if parsed.path == "/health":
                if not self._session():
                    self._reject(HTTPStatus.UNAUTHORIZED)
                    return
                self._send(HTTPStatus.OK, json.dumps(self._diagnostics(), ensure_ascii=False).encode("utf-8"), content_type="application/json")
                return
            if parsed.path == "/diagnostics":
                if not self._session():
                    self._reject(HTTPStatus.UNAUTHORIZED)
                    return
                details = self._diagnostics()
                entries = "".join(f"<li>{item['at']} · {item['action']} · {item['outcome']}</li>" for item in details["recent_audit"])
                self._send(HTTPStatus.OK, _html("应急诊断", f"<p>Python {details['python']}。正常 FAB、LDAP、人员权限和业务数据库状态均为未探测。</p><p>本机凭据已配置，监听地址为 {details['listener']}。</p><h2>近期应急审计</h2><ul>{entries or '<li>暂无记录</li>'}</ul>"))
                return
            if parsed.path != "/" or not self._session():
                self._reject(HTTPStatus.UNAUTHORIZED)
                return
            self._send(
                HTTPStatus.OK,
                _html("FAB 本机应急恢复", "<p>仅用于本机诊断及应急密码维护。业务数据、人员权限和正式超级管理员不可在此修改。</p><p><a href=\"/diagnostics\">查看脱敏诊断</a></p><form method=\"post\" action=\"/password\"><label>当前密码 <input name=\"current\" type=\"password\" required></label><label>新密码 <input name=\"new\" type=\"password\" required></label><button>更新应急密码</button></form><form method=\"post\" action=\"/logout\"><button>退出</button></form>"),
            )

        def do_POST(self) -> None:
            if not self._valid_request() or not self._origin_ok():
                self._reject(HTTPStatus.FORBIDDEN)
                return
            raw = self._body()
            if raw is None:
                return
            values = parse_qs(raw.decode("utf-8", "replace"), keep_blank_values=True)
            if self.path == "/login":
                try:
                    session = state.login(self._bootstrap(), (values.get("password") or [""])[0])
                except RecoveryError as error:
                    self._send(HTTPStatus.UNAUTHORIZED, _html("登录失败", f"<p>{error}</p>"))
                    return
                self._send(
                    HTTPStatus.SEE_OTHER,
                    b"",
                    cookie=f"{_COOKIE}={session}; HttpOnly; SameSite=Strict; Path=/; Max-Age={_SESSION_SECONDS}",
                    location="/",
                )
                return
            if not self._session():
                self._reject(HTTPStatus.UNAUTHORIZED)
                return
            if self.path == "/logout":
                state.logout(_named_cookie(self.headers.get("Cookie"), _COOKIE))
                self._send(HTTPStatus.SEE_OTHER, b"", cookie=f"{_COOKIE}=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0", location="/")
                return
            if self.path == "/password":
                try:
                    state.change_password((values.get("current") or [""])[0], (values.get("new") or [""])[0])
                except RecoveryError as error:
                    self._send(HTTPStatus.BAD_REQUEST, _html("无法更新密码", f"<p>{error}</p>"))
                    return
                self._send(
                    HTTPStatus.OK,
                    _html("应急密码已更新", "<p>凭据已更新。请从本机启动窗口重新打开一次性入口。</p>"),
                    cookie=f"{_COOKIE}=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0",
                )
                return
            self._reject(HTTPStatus.NOT_FOUND)

    return RecoveryHandler


@dataclass
class RecoveryServer:
    state: RecoveryState
    httpd: ThreadingHTTPServer
    thread: threading.Thread

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.httpd.server_port}"

    def close(self) -> None:
        self.httpd.shutdown()
        self.thread.join(timeout=5)
        self.httpd.server_close()


def start_server(directory: Path, *, port: int = 0) -> RecoveryServer:
    if not configured(directory):
        raise RecoveryError("尚未初始化本机应急账号，请先运行 --recovery-init")
    state = RecoveryState(directory)
    httpd = ThreadingHTTPServer(("127.0.0.1", port), handler_factory(state))
    thread = threading.Thread(target=httpd.serve_forever, name="fab-recovery", daemon=True)
    thread.start()
    return RecoveryServer(state, httpd, thread)


def _prompt_initialization(directory: Path) -> int:
    existing = configured(directory)
    try:
        current = getpass.getpass("当前应急密码: ") if existing else None
        password = getpass.getpass("设置应急密码: ")
        repeated = getpass.getpass("再次输入应急密码: ")
    except (EOFError, KeyboardInterrupt):
        return 2
    if password != repeated:
        print("两次输入不一致", file=sys.stderr)
        return 2
    try:
        initialize(directory, password, current_password=current)
    except RecoveryError as error:
        print(str(error), file=sys.stderr)
        return 2
    _audit(directory, "initialize", "rotated" if existing else "created")
    print(f"本机应急账号已初始化: {directory}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--recovery", action="store_true")
    parser.add_argument("--recovery-init", action="store_true")
    parser.add_argument(
        "--recovery-dir",
        type=Path,
        default=Path(__file__).resolve().parent / "runtime" / "recovery",
    )
    parser.add_argument("--recovery-port", type=int, default=0)
    args, _ = parser.parse_known_args(argv)
    if args.recovery and args.recovery_init:
        print("只能选择一种应急操作", file=sys.stderr)
        return 2
    directory = args.recovery_dir.resolve()
    if args.recovery_init:
        return _prompt_initialization(directory)
    if not args.recovery:
        return -1
    try:
        server = start_server(directory, port=args.recovery_port)
    except (RecoveryError, OSError) as error:
        print(f"无法启动本机应急恢复: {error}", file=sys.stderr)
        return 2
    ticket = server.state.create_launch()
    print("本机应急恢复已启动。仅限本机浏览器打开以下一次性入口:")
    print(f"{server.url}/launch?ticket={ticket}")
    try:
        server.thread.join()
    except KeyboardInterrupt:
        pass
    finally:
        server.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
