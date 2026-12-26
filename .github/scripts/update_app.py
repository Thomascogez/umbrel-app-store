#!/usr/bin/env python3
"""Point an app's package at a newer upstream release.

Usage: update_app.py bindery|blood-drop minor|major [--from X.Y.Z]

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

APPS = {
    "bindery": {"name": "Bindery", "repo": "vavallee/bindery", "image": "ghcr.io/vavallee/bindery", "tag": "v", "by_tag": False},
    "blood-drop": {"name": "Blood Drop", "repo": "Thomascogez/blood-drop", "image": "ghcr.io/thomascogez/blood-drop", "tag": "", "by_tag": True},
}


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


def api(path):
    return [item for page in json.loads(run("gh", "api", "--paginate", "--slurp", path)) for item in page]


def digest(ref):
    try:
        raw = run("docker", "buildx", "imagetools", "inspect", ref, "--format", "{{json .Manifest}}")
    except subprocess.CalledProcessError as error:
        sys.exit(f"Can't read {ref}. Is its image published yet?\n{error.stderr}")
    value = json.loads(raw)["digest"]
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", value):
        sys.exit(f"Unexpected digest: {value}")
    return value


def clean(text):
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)  # links
    text = re.sub(r"\s*\((?:#\d+(?:,\s*)?)+\)", "", text)  # issue numbers
    text = re.sub(r"[*`<>@]", "", text)
    return " ".join("".join(c for c in text if c.isprintable() or c.isspace()).split())


def notes(body):
    """What a release says before its first heading, and the headings of its upgrade notes."""
    lines = []
    body = body.replace("\r\n", "\n")
    opening = re.split(r"^#+ .*$", body.strip(), maxsplit=1, flags=re.M)[0].strip()
    for block in re.split(r"\n\s*\n|\n(?=[-*] )", opening)[:12]:
        bullet = re.match(r"[-*] ", block)
        text = clean(block[2:] if bullet else block)[:700]
        if text:
            if not bullet and lines and lines[-1]:
                lines.append("")
            lines.append(f"- {text}" if bullet else text)
            if not bullet:
                lines.append("")
    if lines and lines[-1]:
        lines.append("")
    upgrade = re.search(r"^#+ Upgrad[^\n]*\n(.*?)(?=^#+ |\Z)", body, flags=re.M | re.S)
    heads = re.findall(r"^[-*] \*\*(.+?)\*\*", upgrade.group(1), flags=re.M) if upgrade else []
    if heads:
        lines += ["Before you update:", "", *(f"- {clean(head)[:250]}" for head in heads[:12]), ""]
    return lines


class App:
    def __init__(self, app):
        self.name, self.repo, self.image, self.tag, self.by_tag = (
            APPS[app][k] for k in ("name", "repo", "image", "tag", "by_tag"))
        folder = Path(__file__).resolve().parents[2] / f"papershelf-{app}"
        self.compose = folder / "docker-compose.yml"
        self.manifest = folder / "umbrel-app.yml"
        self.pinned = re.escape(f"{self.image}:{self.tag}") + r"(\d+\.\d+\.\d+)@sha256:[0-9a-f]{64}"

    def packaged(self):
        versions = re.findall(self.pinned, self.compose.read_text())
        if len(versions) != 1:
            sys.exit(f"Expected one pinned {self.name} image in docker-compose.yml")
        return versions[0]

    def releases(self):
        """Release notes by stable version. Drafts and release candidates are left out.

        Blood Drop publishes by tag. A GitHub release for the tag is optional, and gives the notes.
        """
        found = {r["tag_name"]: r["body"] or "" for r in api(f"repos/{self.repo}/releases?per_page=100")
                 if not r["draft"] and not r["prerelease"]}
        if self.by_tag:
            found = {t["name"]: found.get(t["name"], "") for t in api(f"repos/{self.repo}/tags?per_page=100")}
        return {tag[1:]: body for tag, body in found.items() if re.fullmatch(r"v\d+\.\d+\.\d+", tag)}

    def point_at(self, version, body, previous=None):
        image = f"{self.image}:{self.tag}{version}"
        self.compose.write_text(replace(self.pinned, f"{image}@{digest(image)}", self.compose.read_text()))
        manifest = self.manifest.read_text()
        manifest = replace(r'^version: ".*"$', f'version: "{version}"', manifest)
        pictures = rf"(?<=raw\.githubusercontent\.com/{self.repo}/)v\d+\.\d+\.\d+(?=/)"
        manifest = replace(pictures, f"v{version}", manifest, count=len(re.findall(pictures, manifest)))
        page = f"https://github.com/{self.repo}/releases/tag/v{version}"
        if not body and previous:
            page = f"https://github.com/{self.repo}/compare/v{previous}...v{version}"
        lines = [*notes(body), f"What changed: {page}"]
        block = "releaseNotes: |-\n" + "".join(f"  {line}\n" if line else "\n" for line in lines)
        manifest = replace(r"^releaseNotes:.*\n(?:(?:[ \t]+.*)?\n)*(?=\S)", block + "\n", manifest)
        self.manifest.write_text(manifest)


def main():
    app, line = App(sys.argv[1]), sys.argv[2]
    available = app.releases()
    if "--from" in sys.argv:
        start = sys.argv[sys.argv.index("--from") + 1].removeprefix("v")
        if start not in available:
            sys.exit(f"{start} is not a stable {app.name} release")
        app.point_at(start, available[start])
    current = app.packaged()
    major = key(current)[0]
    newer = [
        v for v in available
        if key(v) > key(current) and (key(v)[0] == major if line == "minor" else key(v)[0] > major)
    ]
    outputs = {"name": app.name, "repo": app.repo, "current": current, "version": ""}
    if newer:
        target = max(newer, key=key)
        old = Path(os.environ.get("RUNNER_TEMP", "/tmp")) / "old-compose.yml"
        old.write_text(app.compose.read_text())
        app.point_at(target, available[target], current)
        outputs.update(version=target, old_compose=str(old))
        print(f"{app.name} {current} -> {target}")
    else:
        print(f"{app.name} {current} is the newest {line} release")
    if "GITHUB_OUTPUT" in os.environ:
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            f.writelines(f"{k}={v}\n" for k, v in outputs.items())


if __name__ == "__main__":
    main()
