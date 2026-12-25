"""Build release assets from a committed tree, never from the working directory."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tomllib
import zipfile


def release_notes(archive, tag, repo):
    def read(name):
        return archive.read("research-agent/" + name).decode("utf-8")

    version = tag[1:]
    skill = read("SKILL.md").split("---", 2)
    skill_version = re.search(r"(?m)^version: (\S+)$", skill[1]) if len(skill) == 3 else None
    versions = {
        "pyproject.toml": tomllib.loads(read("pyproject.toml"))["project"]["version"],
        "package.json": json.loads(read("package.json"))["version"],
        "SKILL.md": skill_version[1] if skill_version else None,
    }
    for name, actual in versions.items():
        if actual != version:
            raise ValueError(f"{name} contains {actual}, expected {version}")
    sections = re.split(r"(?m)^## ", read("CHANGELOG.md"))
    current = sections[1] if len(sections) > 1 else ""
    heading, _, notes = current.partition("\n")
    if heading.split()[:1] != [version] or not notes.strip():
        raise ValueError(f"CHANGELOG.md must start with notes for {version}")

    # A relative Markdown link on a release page would point outside the code tree.
    blob = f"https://github.com/{repo}/blob/{tag}/"
    notes = re.sub(r"\]\((?![a-zA-Z]+:|/|#)", f"]({blob}", notes.strip())
    return f"{notes}\n\n[快速开始]({blob}README.md#快速开始) · [更新记录]({blob}CHANGELOG.md)\n"


def build(tag, repo, output):
    if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag):
        raise ValueError("expected a stable vX.Y.Z tag")
    output.mkdir(parents=True, exist_ok=True)
    name = f"research-agent-{tag[1:]}.zip"
    path = output / name
    subprocess.run(
        ["git", "archive", "--format=zip", "--prefix=research-agent/", "-o", path, "HEAD"],
        env={**os.environ, "TZ": "UTC"}, check=True,
    )
    with zipfile.ZipFile(path) as archive:
        if bad := archive.testzip():
            raise ValueError(f"invalid ZIP entry: {bad}")
        notes = release_notes(archive, tag, repo)
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    (output / (name + ".sha256")).write_text(f"{digest}  {name}\n", encoding="ascii")
    (output / "notes.md").write_text(notes, encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tag")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    build(args.tag, os.environ["GITHUB_REPOSITORY"], args.output)
