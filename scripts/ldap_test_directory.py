"""Development-only loopback LDAPS directory based on UnboundID LDAP SDK.

Normal FAB startup never imports this script.  It creates synthetic accounts,
an ephemeral local CA, and an UnboundID server only below an ignored runtime
directory.  ``start_directory`` returns environment variables for one isolated
FAB subprocess and never writes an .env file.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from secrets import token_urlsafe
from typing import Self

BASE_DN = "dc=fab,dc=local"
SERVICE_DN = f"cn=fab-readonly,ou=service,{BASE_DN}"
JAR_NAME = "unboundid-ldapsdk-7.0.3.jar"
READY_FILE = "ready.json"
_SOURCE = Path(__file__).parent / "ldap_test" / "LdapTestDirectory.java"


def _tool_root(directory: Path) -> Path:
    for item in (directory, *directory.parents):
        candidate = item / "ldap-tools"
        if (candidate / JAR_NAME).is_file():
            return candidate
    return directory.parent / "ldap-tools"


def _openssl() -> str:
    found = shutil.which("openssl")
    if found:
        return found
    raise RuntimeError("OpenSSL is required for the isolated LDAPS test CA")


def _java_tool(name: str) -> str:
    home = os.environ.get("JAVA_HOME", "")
    executable = f"{name}.exe" if os.name == "nt" else name
    candidates = [Path(home) / "bin" / executable] if home else []
    candidates.extend(Path(value) for value in (shutil.which(name),) if value)
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    raise RuntimeError(f"a JDK {name} executable is required for the LDAPS test directory")


def _run(command: list[str], *, stdin: str | None = None, extra_env: dict[str, str] | None = None) -> None:
    openssl_config = Path(command[0]).resolve().parent.parent / "ssl" / "openssl.cnf"
    environment = os.environ.copy()
    if command[0].lower().endswith("openssl.exe") and openssl_config.is_file():
        environment["OPENSSL_CONF"] = str(openssl_config)
    if extra_env:
        environment.update(extra_env)
    subprocess.run(
        command,
        check=True,
        input=stdin.encode("ascii") if stdin else None,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        env=environment,
    )


def _quote_ldif(value: str) -> str:
    return value.replace("\\", "\\5c").replace("\n", "\\0a")


def _write_assets(directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    if any(directory.iterdir()):
        raise RuntimeError(f"LDAPS test directory must be empty: {directory}")
    accounts = [
        ("ph.pe", "000042", "Mock PH PE", "PH", "PE"),
        ("ph.ee", "000043", "Mock PH EE", "PH", "EE"),
        ("et.pe", "000044", "Mock ET PE", "ET", "PE"),
        ("wet.admin", "000045", "Mock WET Admin", "WET", "EE"),
        ("mfg.super", "000046", "Mock MFG Super", "MFG", ""),
    ]
    service_password = token_urlsafe(30)
    account_view: dict[str, str] = {}
    ldif: list[str] = [
        f"dn: {BASE_DN}", "objectClass: top", "objectClass: domain", "dc: fab", "",
        f"dn: ou=people,{BASE_DN}", "objectClass: top", "objectClass: organizationalUnit", "ou: people", "",
        f"dn: ou=service,{BASE_DN}", "objectClass: top", "objectClass: organizationalUnit", "ou: service", "",
    ]
    for uid, id_no, display_name, department, title in accounts:
        password = token_urlsafe(22)
        account_view[uid] = password
        ldif.extend([
            f"dn: uid={uid},ou=people,{BASE_DN}", "objectClass: top", "objectClass: person",
            "objectClass: organizationalPerson", "objectClass: inetOrgPerson", f"cn: {_quote_ldif(display_name)}",
            f"sn: {_quote_ldif(display_name)}", f"uid: {uid}", f"employeeNumber: {id_no}",
            f"displayName: {_quote_ldif(display_name)}", f"ou: {department}",
            *( [f"title: {title}"] if title else [] ), f"userPassword: {password}", "",
        ])
    (directory / "directory.ldif").write_text("\n".join(ldif), encoding="utf-8")
    (directory / "accounts.json").write_text(json.dumps(account_view, indent=2), encoding="utf-8")
    store_password = token_urlsafe(30)
    (directory / "directory.properties").write_text(
        f"base.dn={BASE_DN}\nservice.dn={SERVICE_DN}\nservice.password={service_password}\nkeystore.password={store_password}\n",
        encoding="utf-8",
    )
    openssl = _openssl()
    ca_key, ca_pem = directory / "ca.key", directory / "ca.pem"
    server_key, server_csr, server_pem = directory / "server.key", directory / "server.csr", directory / "server.pem"
    config = directory / "server-ext.cnf"
    config.write_text("[v3_req]\nsubjectAltName=DNS:localhost,IP:127.0.0.1\nextendedKeyUsage=serverAuth\n", encoding="utf-8")
    _run([openssl, "req", "-x509", "-new", "-nodes", "-newkey", "rsa:2048", "-keyout", str(ca_key), "-out", str(ca_pem), "-days", "2", "-subj", "/CN=FAB LDAPS Test CA"])
    _run([openssl, "req", "-new", "-nodes", "-newkey", "rsa:2048", "-keyout", str(server_key), "-out", str(server_csr), "-subj", "/CN=localhost"])
    _run([openssl, "x509", "-req", "-in", str(server_csr), "-CA", str(ca_pem), "-CAkey", str(ca_key), "-CAcreateserial", "-out", str(server_pem), "-days", "2", "-extfile", str(config), "-extensions", "v3_req"])
    _run([openssl, "pkcs12", "-export", "-name", "ldap-test", "-out", str(directory / "server.p12"), "-inkey", str(server_key), "-in", str(server_pem), "-passout", "stdin"], stdin=store_password + "\n")
    _run([_java_tool("keytool"), "-importcert", "-noprompt", "-alias", "ldap-test-ca", "-file", str(ca_pem), "-keystore", str(directory / "truststore.p12"), "-storetype", "PKCS12", "-storepass:env", "LDAP_TEST_KEYSTORE_PASSWORD"], extra_env={"LDAP_TEST_KEYSTORE_PASSWORD": store_password})
    for path in (ca_key, server_key, directory / "directory.properties", directory / "accounts.json"):
        with contextlib.suppress(OSError):
            os.chmod(path, 0o600)
    for path in (server_csr, directory / "ca.srl"):
        with contextlib.suppress(FileNotFoundError):
            path.unlink()


def _compile(directory: Path) -> tuple[str, Path]:
    tool_root = _tool_root(directory)
    jar = tool_root / JAR_NAME
    if not jar.is_file():
        raise RuntimeError(f"missing development-only UnboundID SDK: {jar}")
    classes = tool_root / "classes"
    target = classes / "ldaptest" / "LdapTestDirectory.class"
    if not target.is_file() or target.stat().st_mtime < _SOURCE.stat().st_mtime:
        classes.mkdir(parents=True, exist_ok=True)
        _run([_java_tool("javac"), "-cp", str(jar), "-d", str(classes), str(_SOURCE)])
    return _java_tool("java"), jar


@dataclass
class DirectoryProcess:
    directory: Path
    process: subprocess.Popen[str]
    environment: dict[str, str]

    def close(self) -> None:
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=5)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


def create_directory(directory: Path) -> Path:
    _write_assets(directory.resolve())
    return directory.resolve()


def start_directory(directory: Path) -> DirectoryProcess:
    """Start a loopback LDAPS service and return process-local FAB settings."""
    directory = directory.resolve()
    if not (directory / "directory.properties").is_file():
        create_directory(directory)
    java, jar = _compile(directory)
    ready = directory / READY_FILE
    with contextlib.suppress(FileNotFoundError):
        ready.unlink()
    classes = _tool_root(directory) / "classes"
    process = subprocess.Popen([java, "-cp", os.pathsep.join((str(jar), str(classes))), "ldaptest.LdapTestDirectory", str(directory)], text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if ready.is_file():
            details = json.loads(ready.read_text(encoding="utf-8"))
            values = dict(line.split("=", 1) for line in (directory / "directory.properties").read_text(encoding="utf-8").splitlines() if "=" in line)
            env = {
                "FAB_LDAP_URI": details["uri"],
                "FAB_LDAP_CA_FILE": str(directory / "ca.pem"),
                "FAB_LDAP_BASE_DN": BASE_DN,
                "FAB_LDAP_BIND_DN": values["service.dn"],
                "FAB_LDAP_BIND_PASSWORD": values["service.password"],
            }
            return DirectoryProcess(directory, process, env)
        if process.poll() is not None:
            detail = process.stderr.read() if process.stderr else ""
            raise RuntimeError("LDAPS test directory stopped during startup: " + detail.strip())
        time.sleep(0.05)
    process.terminate()
    raise RuntimeError("LDAPS test directory did not become ready")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("create", "serve"):
        command = commands.add_parser(name)
        command.add_argument("--directory", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "create":
        create_directory(args.directory)
        print(f"created isolated LDAPS test directory: {args.directory.resolve()}")
        return 0
    with start_directory(args.directory) as server:
        print(json.dumps({"uri": server.environment["FAB_LDAP_URI"], "ca_file": server.environment["FAB_LDAP_CA_FILE"]}))
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            return 0


if __name__ == "__main__":
    raise SystemExit(main())
