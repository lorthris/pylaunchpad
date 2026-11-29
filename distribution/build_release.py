"""Build the customer archive from a committed Git revision."""

import argparse
import hashlib
import io
import json
import re
import subprocess
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

ROOT_DIR = Path(__file__).resolve().parent.parent
CUSTOMER_FILES = {
    ".cursorrules", ".env.example", ".github/copilot-instructions.md", ".gitignore",
    "AGENTS.md", "CHANGELOG.md", "CLAUDE.md", "Caddyfile", "DEPLOY.md", "Dockerfile",
    "LEGAL.md", "README.md", "SUPPORT.md", "docker-compose.yml", "pyproject.toml",
}


def customer_file(name: str) -> bool:
    path = PurePosixPath(name)
    if name.startswith("docs/project_map/") or name == "tests/test_release.py":
        return False
    return (name in CUSTOMER_FILES or path.parts[0] in {"pylaunchpad", "docs", "tests"}
            or path.name.upper().startswith(("NOTICE", "COPYING", "THIRD_PARTY", "LICENSE", "LICENCE")))


def build_release_package(root: Path = ROOT_DIR, revision: str = "HEAD", output: Path | None = None) -> Path:
    commit = subprocess.check_output(
        ["git", "rev-parse", "--verify", "--end-of-options", revision + "^{commit}"], cwd=root, text=True
    ).strip()
    snapshot = subprocess.check_output(["git", "-c", "core.autocrlf=false", "archive", "--format=zip", commit], cwd=root)
    output = output or root / "dist"
    output.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(snapshot)) as source, tempfile.TemporaryDirectory(dir=output) as staging:
        metadata = source.read("pyproject.toml").decode().replace("\r\n", "\n")
        version = re.search(r'^version = "([0-9]+\.[0-9]+\.[0-9]+)"$', metadata, re.MULTILINE)
        if not version:
            raise ValueError("Expected a numeric project version in pyproject.toml")
        # Historical tags declared MIT inline. The Pro package takes its terms from its root licence.
        metadata = metadata.replace('license = { text = "MIT" }', 'license = { file = "LICENSE" }')
        metadata = metadata.replace('    "License :: OSI Approved :: MIT License",\n', '')
        package = f"pylaunchpad-pro-v{version[1]}"
        stage = Path(staging)
        archive = stage / f"{package}.zip"
        licence = source.read("distribution/LICENSE")
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as target:
            target.writestr(f"{package}/LICENSE", licence)
            for entry in source.infolist():
                name = entry.filename
                if entry.is_dir() or name in {"LICENSE", "distribution/LICENSE"} or not customer_file(name):
                    continue
                data = metadata.encode() if name == "pyproject.toml" else source.read(entry)
                if name == "README.md":
                    data = data.replace(b"distribution/LICENSE", b"LICENSE")
                if name == "DEPLOY.md":
                    data = re.sub(rb"(?ms)^## 1\. Capital Allocation & Budget.*?(?=^## 2\. )", b"", data)
                target.writestr(f"{package}/{name}", data)
            entries = target.infolist()
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        (stage / f"{archive.name}.sha256").write_text(f"{digest} *{archive.name}\n", encoding="utf-8")
        manifest = {
            "package_name": package, "version": version[1], "source_commit": commit,
            "built_at": datetime.now(timezone.utc).isoformat(),
            "files_included": len(entries), "uncompressed_bytes": sum(item.file_size for item in entries),
            "compressed_bytes": archive.stat().st_size, "sha256": digest,
        }
        (stage / f"{package}-manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        for path in stage.iterdir():
            path.replace(output / path.name)
    print(f"{archive.name}  {digest}  ({len(entries)} files at {commit})")
    return output / archive.name


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ref", default="HEAD", help="Commit or tag to package")
    parser.add_argument("--output", type=Path, help="Destination directory (default: dist)")
    args = parser.parse_args()
    build_release_package(revision=args.ref, output=args.output)
