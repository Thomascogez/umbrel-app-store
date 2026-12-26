#!/usr/bin/env python3
"""Start the old Bindery, create an account, upgrade on the same data, check it still works.

Usage: test_upgrade.py OLD_COMPOSE NEW_VERSION
Runs the package's own compose file and pre-start hook, without Umbrel's proxy.
"""
import base64
import http.cookiejar
import json
import os
import platform
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

APP = Path(__file__).resolve().parents[2] / "papershelf-bindery"
PORT = 18787
OVERRIDE = f"""services:
  app_proxy: !reset null
  server:
    ports: ["127.0.0.1:{PORT}:8787"]
"""
USER = {"username": "upgrade-test", "password": secrets.token_urlsafe(16)}


class Browser:
    def __init__(self):
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def call(self, method, path, data=None, headers=None):
        request = urllib.request.Request(
            f"http://127.0.0.1:{PORT}{path}",
            method=method,
            data=None if data is None else json.dumps(data).encode(),
            headers={"Content-Type": "application/json", "X-Requested-With": "bindery-ui", **(headers or {})},
        )
        try:
            with self.opener.open(request, timeout=20) as response:
                return response.status, response.read().decode()
        except urllib.error.HTTPError as error:
            return error.code, error.read().decode()
        except OSError as error:
            return 0, repr(error)


def expect(what, result, status=(200, 201, 204)):
    print(f"{what}: {result[0]}")
    if result[0] not in status:
        sys.exit(f"FAILED {what}: {result[0]} {result[1][:500]}")
    return result[1]


def wait_ready():
    for _ in range(90):
        status, body = Browser().call("GET", "/api/v1/health/ready")
        if status == 200:
            print("ready: 200")
            return
        time.sleep(1)
    sys.exit(f"FAILED: Bindery was not ready after 90 seconds: {status} {body[:500]}")


def check_account():
    browser = Browser()
    expect("login", browser.call("POST", "/api/v1/auth/login", USER))
    status = json.loads(expect("system status", browser.call("GET", "/api/v1/system/status")))
    expect("reading apps without a login", Browser().call("GET", "/opds"), (401,))
    basic = base64.b64encode(f"{USER['username']}:{USER['password']}".encode()).decode()
    expect("reading apps with a login", Browser().call("GET", "/opds", headers={"Authorization": f"Basic {basic}"}))
    return status["version"].removeprefix("v")


def main():
    old_compose, version = sys.argv[1:]
    root = Path(tempfile.mkdtemp(prefix="bindery-upgrade-"))
    data = root / "app"
    downloads = root / "umbrel/data/storage/downloads"
    downloads.mkdir(parents=True)
    shutil.copytree(APP / "data", data / "data")
    override = root / "override.yml"
    override.write_text(OVERRIDE)
    env = {**os.environ, "APP_DATA_DIR": str(data), "UMBREL_ROOT": str(root / "umbrel")}

    if platform.system() == "Linux":
        # Umbrel runs hooks as root, on data owned by user 1000.
        subprocess.run(["sudo", "chown", "-R", "1000:1000", str(root)], check=True)
        subprocess.run(["sudo", "chmod", "755", str(root)], check=True)
        subprocess.run(["sudo", f"UMBREL_ROOT={root}/umbrel", str(APP / "hooks/pre-start")], check=True)
    else:
        for folder in ("complete", "books", "audiobooks"):
            (downloads / folder).mkdir()

    def compose(file, *args):
        command = ["docker", "compose", "-p", "bindery-upgrade-test", "-f", str(file), "-f", str(override), *args]
        subprocess.run(command, env=env, check=True)

    new_compose = APP / "docker-compose.yml"
    try:
        compose(old_compose, "up", "-d", "--quiet-pull")
        wait_ready()
        expect("create account", Browser().call("POST", "/api/v1/auth/setup", USER))
        print("before:", check_account())
        compose(old_compose, "down")
        compose(new_compose, "up", "-d", "--quiet-pull")
        wait_ready()
        running = check_account()
        print("after:", running)
        if running != version:
            sys.exit(f"FAILED: expected {version}, running {running}")
    except BaseException:
        compose(new_compose, "logs", "--tail", "100")
        raise
    finally:
        compose(new_compose, "down", "--volumes")
        if platform.system() == "Linux":
            subprocess.run(["sudo", "rm", "-rf", str(root)], check=True)
        else:
            shutil.rmtree(root)
    print(f"Upgrade to {version} works")


if __name__ == "__main__":
    main()
