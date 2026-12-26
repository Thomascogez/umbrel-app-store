#!/usr/bin/env python3
"""Start the old version, use it, upgrade on the same data, check that it still works.

Usage: test_upgrade.py bindery|blood-drop OLD_COMPOSE NEW_VERSION
Runs the package's own compose file and pre-start hook, without Umbrel's proxy.
"""
import base64
import http.cookiejar
import json
import io
import os
import platform
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

STORE = Path(__file__).resolve().parents[2]
PORT = int(os.environ.get("TEST_PORT", "18787"))


class Browser:
    def __init__(self):
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def call(self, method, path, data=None, headers=None):
        request = urllib.request.Request(
            f"http://127.0.0.1:{PORT}{path}",
            method=method,
            data=None if data is None else json.dumps(data).encode(),
            headers={"Content-Type": "application/json", **(headers or {})},
        )
        try:
            with self.opener.open(request, timeout=20) as response:
                return response.status, response.read().decode(errors="replace")
        except urllib.error.HTTPError as error:
            return error.code, error.read().decode()
        except OSError as error:
            return 0, repr(error)


def expect(what, result, status=(200, 201, 204)):
    print(f"{what}: {result[0]}")
    if result[0] not in status:
        sys.exit(f"FAILED {what}: {result[0]} {result[1][:500]}")
    return result[1]


class App:
    environment = {}

    def close(self):
        pass


class Bindery(App):
    inside = 8787
    health = "/api/v1/health/ready"
    ui = {"X-Requested-With": "bindery-ui"}

    def __init__(self):
        self.user = {"username": "upgrade-test", "password": secrets.token_urlsafe(16)}

    def use(self):
        expect("create account", Browser().call("POST", "/api/v1/auth/setup", self.user, self.ui))

    def check(self, version):
        browser = Browser()
        expect("login", browser.call("POST", "/api/v1/auth/login", self.user, self.ui))
        status = json.loads(expect("system status", browser.call("GET", "/api/v1/system/status")))
        expect("reading apps without a login", Browser().call("GET", "/opds"), (401,))
        basic = base64.b64encode(f"{self.user['username']}:{self.user['password']}".encode()).decode()
        expect("reading apps with a login", Browser().call("GET", "/opds", headers={"Authorization": f"Basic {basic}"}))
        running = status["version"].removeprefix("v")
        if running != version:
            sys.exit(f"FAILED: expected {version}, running {running}")


class BloodDrop(App):
    """Saves a Bindery key and sends a book, with a stand-in for Bindery."""

    inside = 3002
    health = "/health"
    ui = {"X-Blood-Drop": "1"}
    key = secrets.token_hex(16)

    def __init__(self):
        self.bindery = ThreadingHTTPServer(("0.0.0.0", 0), FakeBindery)
        threading.Thread(target=self.bindery.serve_forever, daemon=True).start()
        self.environment = {"BINDERY_URL": f"http://host.docker.internal:{self.bindery.server_port}"}

    def close(self):
        self.bindery.shutdown()

    def send(self):
        body = expect("send a book", Browser().call(
            "POST", "/new/api/sessions", {"book_ids": [1], "upload_ids": []}, self.ui))
        return json.loads(body)["id"]

    def use(self):
        expect("save the key", Browser().call("POST", "/new/api/key", {"key": self.key}, self.ui))
        self.sent = self.send()

    def check(self, version):
        # The app doesn't say its version. The package pins it by digest.
        expect("library page", Browser().call("GET", "/new"))
        expect("library with the saved key", Browser().call("GET", "/new/api/books"))
        for reader, ending in (("Kobo Touch", ".kepub.epub"), ("Kindle", ".mobi")):
            agent = {"User-Agent": reader}
            pages = [Browser().call("GET", path, headers=agent)[1] for path in ("/join", f"/join/{self.sent}")]
            links = [link for page in pages for link in re.findall(r'href="(/join/[^"]+)"', page)
                     if f"/{self.sent}/" in link and link.endswith(ending)]
            if not links:
                sys.exit(f"FAILED: the sent book isn't on the {reader} page")
            expect(f"{reader} download", Browser().call("GET", links[0], headers=agent))


class FakeBindery(BaseHTTPRequestHandler):
    """Bindery's book list, with one small EPUB."""

    book = {"id": 1, "title": "Test", "status": "imported", "author": {"authorName": "A"},
            "ebookFilePath": "/books/Test.epub", "imageUrl": ""}

    @staticmethod
    def epub():
        out = io.BytesIO()
        xml = '<?xml version="1.0" encoding="utf-8"?>'
        with zipfile.ZipFile(out, "w") as z:
            z.writestr("mimetype", "application/epub+zip")
            z.writestr("META-INF/container.xml", xml + '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="book.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
            z.writestr("book.opf", xml + '<package xmlns="http://www.idpf.org/2007/opf" version="2.0" unique-identifier="id"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Test</dc:title><dc:language>en</dc:language><dc:identifier id="id">test</dc:identifier></metadata><manifest><item id="one" href="one.xhtml" media-type="application/xhtml+xml"/><item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/></manifest><spine toc="ncx"><itemref idref="one"/></spine></package>')
            z.writestr("toc.ncx", xml + '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1"><head/><docTitle><text>Test</text></docTitle><navMap><navPoint id="n1" playOrder="1"><navLabel><text>One</text></navLabel><content src="one.xhtml"/></navPoint></navMap></ncx>')
            z.writestr("one.xhtml", xml + '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>One</title></head><body><h1>One</h1><p>A page.</p></body></html>')
        return out.getvalue()

    def do_GET(self):
        path = self.path.split("?")[0]
        replies = {
            "/api/v1/book": lambda: json.dumps({"items": [self.book], "total": 1, "limit": 50, "offset": 0}).encode(),
            "/api/v1/book/1": lambda: json.dumps(self.book).encode(),
            "/api/v1/book/1/file": self.epub,
        }
        allowed = self.headers.get("X-Api-Key") == BloodDrop.key
        status, body = (401, b"{}") if not allowed else (200, replies[path]()) if path in replies else (404, b"{}")
        self.send_response(status)
        self.send_header("Content-Type", "application/epub+zip" if path.endswith("/file") else "application/json")
        self.send_header("Content-Length", str(len(body)))
        if path.endswith("/file"):
            self.send_header("Content-Disposition", 'attachment; filename="Test.epub"')
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


APPS = {"bindery": Bindery, "blood-drop": BloodDrop}


def wait_ready(app):
    for _ in range(90):
        status, body = Browser().call("GET", app.health)
        if status == 200:
            print("ready: 200")
            return
        time.sleep(1)
    sys.exit(f"FAILED: not ready after 90 seconds: {status} {body[:500]}")


def main():
    name, old_compose, version = sys.argv[1:]
    app = APPS[name]()
    folder = STORE / f"papershelf-{name}"
    new_compose = folder / "docker-compose.yml"
    old_version = re.search(r":v?(\d+\.\d+\.\d+)@", Path(old_compose).read_text())[1]
    root = Path(tempfile.mkdtemp(prefix="upgrade-test-"))
    data = root / "app"
    downloads = root / "umbrel/data/storage/downloads"
    downloads.mkdir(parents=True)
    shutil.copytree(folder / "data", data / "data")
    override = root / "override.yml"
    # JSON is YAML too, except for the tag that takes Umbrel's proxy out.
    server = {"ports": [f"127.0.0.1:{PORT}:{app.inside}"], "environment": app.environment,
              "extra_hosts": ["host.docker.internal:host-gateway"]}
    override.write_text(f"services:\n  app_proxy: !reset null\n  server: {json.dumps(server)}\n")
    env = {**os.environ, "APP_DATA_DIR": str(data), "UMBREL_ROOT": str(root / "umbrel")}

    if platform.system() == "Linux":
        # Umbrel runs hooks as root, on data owned by user 1000.
        subprocess.run(["sudo", "chown", "-R", "1000:1000", str(root)], check=True)
        subprocess.run(["sudo", "chmod", "755", str(root)], check=True)
        hook = folder / "hooks/pre-start"
        if hook.exists():
            subprocess.run(["sudo", f"UMBREL_ROOT={root}/umbrel", str(hook)], check=True)
    else:
        for folder in ("complete", "books", "audiobooks"):
            (downloads / folder).mkdir()

    def compose(file, *args):
        command = ["docker", "compose", "-p", f"upgrade-test-{name}", "-f", str(file), "-f", str(override), *args]
        subprocess.run(command, env=env, check=True)

    try:
        compose(old_compose, "up", "-d", "--quiet-pull")
        wait_ready(app)
        app.use()
        app.check(old_version)
        compose(old_compose, "down")
        print(f"--- {old_version} -> {version}")
        compose(new_compose, "up", "-d", "--quiet-pull")
        wait_ready(app)
        app.check(version)
    except BaseException:
        compose(new_compose, "logs", "--tail", "100")
        raise
    finally:
        compose(new_compose, "down", "--volumes")
        app.close()
        if platform.system() == "Linux":
            subprocess.run(["sudo", "rm", "-rf", str(root)], check=True)
        else:
            shutil.rmtree(root)
    print(f"Upgrade to {version} works")


if __name__ == "__main__":
    main()
