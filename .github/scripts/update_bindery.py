#!/usr/bin/env python3
"""Point the Bindery package at a newer upstream release.

Usage: update_bindery.py minor|major [--from vX.Y.Z]

minor picks the newest release with the packaged major version, major the newest
one above it. --from first rewinds the package to an older release, so the
upgrade can be rehearsed when nothing new is out.
Writes the old compose file and the outputs that the workflow reads.
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

UPSTREAM = "vavallee/bindery"
IMAGE = "ghcr.io/vavallee/bindery"
APP = Path(__file__).resolve().parents[2] / "papershelf-bindery"
COMPOSE = APP / "docker-compose.yml"
MANIFEST = APP / "umbrel-app.yml"
IMAGE_RE = re.compile(re.escape(IMAGE) + r":v(\d+\.\d+\.\d+)@sha256:[0-9a-f]{64}")


def run(*cmd):
    return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout


def key(version):
    return tuple(int(part) for part in version.split("."))


def replace(pattern, new, text, count=1):
    # A function as replacement keeps backslashes in upstream text literal.
    text, found = re.subn(pattern, lambda _: new, text, flags=re.M)
    if found != count:
        sys.exit(f"Expected {count} match(es) for {pattern!r}, found {found}")
    return text


def packaged_version():
    versions = IMAGE_RE.findall(COMPOSE.read_text())
    if len(versions) != 1:
        sys.exit("Expected one pinned Bindery image in docker-compose.yml")
    return versions[0]


def releases():
    """Stable releases by version. Drafts and release candidates are left out."""
    pages = json.loads(run("gh", "api", "--paginate", "--slurp", f"repos/{UPSTREAM}/releases?per_page=100"))
    return {
        r["tag_name"][1:]: r["body"] or ""
        for page in pages
        for r in page
        if not r["draft"] and not r["prerelease"] and re.fullmatch(r"v\d+\.\d+\.\d+", r["tag_name"])
    }


def digest(version):
    raw = run("docker", "buildx", "imagetools", "inspect", f"{IMAGE}:v{version}", "--format", "{{json .Manifest}}")
    value = json.loads(raw)["digest"]
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", value):
        sys.exit(f"Unexpected digest: {value}")
    return value


def clean(text):
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)  # links
    text = re.sub(r"\s*\((?:#\d+(?:,\s*)?)+\)", "", text)  # issue numbers
    text = re.sub(r"[*`<>@]", "", text)
    return " ".join("".join(c for c in text if c.isprintable() or c.isspace()).split())


def notes(version, body):
    """The release's opening paragraph and the headings of its upgrade notes."""
    lines = []
    opening = re.split(r"^#+ .*$", body.replace("\r\n", "\n").strip(), maxsplit=1, flags=re.M)[0].strip()
    if opening:
        lines += [clean(opening.split("\n\n")[0])[:700], ""]
    upgrade = re.search(r"^#+ Upgrad[^\n]*\n(.*?)(?=^#+ |\Z)", body.replace("\r\n", "\n"), flags=re.M | re.S)
    heads = re.findall(r"^[-*] \*\*(.+?)\*\*", upgrade.group(1), flags=re.M) if upgrade else []
    if heads:
        lines += ["Before you update:", "", *(f"- {clean(head)[:250]}" for head in heads[:12]), ""]
    lines.append(f"Full release notes: https://github.com/{UPSTREAM}/releases/tag/v{version}")
    return lines


def point_at(version, body):
    COMPOSE.write_text(replace(IMAGE_RE.pattern, f"{IMAGE}:v{version}@{digest(version)}", COMPOSE.read_text()))
    manifest = MANIFEST.read_text()
    manifest = replace(r'^version: ".*"$', f'version: "{version}"', manifest)
    images = rf"(?<=raw\.githubusercontent\.com/{UPSTREAM}/)v\d+\.\d+\.\d+(?=/)"
    manifest = replace(images, f"v{version}", manifest, count=len(re.findall(images, manifest)))
    block = "releaseNotes: |-\n" + "".join(f"  {line}\n" if line else "\n" for line in notes(version, body))
    manifest = replace(r'^releaseNotes:.*\n(?:(?:[ \t]+.*)?\n)*(?=\S)', block + "\n", manifest)
    MANIFEST.write_text(manifest)


def main():
    line = sys.argv[1]
    available = releases()
    if "--from" in sys.argv:
        start = sys.argv[sys.argv.index("--from") + 1].removeprefix("v")
        if start not in available:
            sys.exit(f"{start} is not a stable Bindery release")
        point_at(start, available[start])
    current = packaged_version()
    major = key(current)[0]
    newer = [
        v for v in available
        if key(v) > key(current) and (key(v)[0] == major if line == "minor" else key(v)[0] > major)
    ]
    outputs = {"current": current, "version": ""}
    if newer:
        target = max(newer, key=key)
        old = Path(os.environ.get("RUNNER_TEMP", "/tmp")) / "old-compose.yml"
        old.write_text(COMPOSE.read_text())
        point_at(target, available[target])
        outputs.update(version=target, old_compose=str(old))
        print(f"Bindery {current} -> {target}")
    else:
        print(f"Bindery {current} is the newest {line} release")
    if "GITHUB_OUTPUT" in os.environ:
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            f.writelines(f"{k}={v}\n" for k, v in outputs.items())


if __name__ == "__main__":
    main()
