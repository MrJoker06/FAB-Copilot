"""Developer-only, loopback LDAPS directory + real employee login with disposable data."""

import argparse
import socket
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from fab_isolated import isolated_environment
from scripts.ldap_test_directory import start_directory

ROOT = Path(__file__).resolve().parents[1]


def application_env(folder, directory):
    endpoint = urlsplit(directory["FAB_LDAP_URI"])
    if endpoint.scheme != "ldaps" or endpoint.hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise ValueError("Only the local test directory is allowed")
    env = isolated_environment(ROOT, folder / "instance", mode="ldap-test")
    env.update(directory)
    env.update(
        FAB_EMPLOYEE_LOGIN_MODE="verified", FAB_EMPLOYEE_PROVIDER="ldap",
        FAB_INITIAL_SUPER_ADMIN_ID_NO="000046", FAB_LDAP_DUTY_ATTRIBUTE="title",
        FAB_DUTY_CHECKLIST_SOURCE="gan", FAB_ISOLATED_MODE="ldap-test",
        FAB_REQUIRE_VERIFIED_IDENTITY="true", FAB_DEFAULT_TENANT_ID="isolated-directory",
    )
    return env


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8896)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("invalid port")
    with socket.socket() as probe:
        try:
            probe.bind(("127.0.0.1", args.port))
        except OSError:
            parser.error("loopback port is already in use, please choose another")
    workspace = ROOT / "runtime" / "quality"
    workspace.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="ldaps-", dir=workspace) as scratch:
        folder = Path(scratch)
        directory = folder / "directory"
        directory.mkdir()
        with start_directory(directory) as server:
            env = application_env(folder, server.environment)
            print("Synthetic accounts only. Passwords for this run:", directory / "accounts.json", flush=True)
            print(f"Login: http://127.0.0.1:{args.port}/login   Stop: Ctrl+C", flush=True)
            # No auth shortcuts. Exercise the same preflight and application as run.bat/run.sh.
            command = [sys.executable, "run.py"]
            with subprocess.Popen(
                [*command, "--source-mode", "worktree", "--port", str(args.port), "--seed-days", "7"],
                cwd=ROOT, env=env,
            ) as process:
                try:
                    return process.wait()
                except KeyboardInterrupt:
                    # The foreground process group receives the same console interrupt.
                    process.wait(timeout=20)
                    return 130


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
