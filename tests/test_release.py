import hashlib
import json
import subprocess
from zipfile import ZipFile

from distribution.build_release import build_release_package


def test_release_contains_only_committed_customer_files(tmp_path):
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=tmp_path).decode().strip()

    git("init", "-q")
    files = {
        ".gitignore": ".cache/",
        "pyproject.toml": 'version = "1.2.3"\nlicense = { text = "MIT" }\n',
        "LICENSE": "Community terms", "distribution/LICENSE": "Commercial terms",
        "docs/third-party/NOTICE": "Third-party notice",
        "README.md": "Customer guide", "MAINTENANCE.md": "Seller only",
        "docs/project_map/index.html": "Private map", ".cache/data": "Ignored",
    }
    for name, content in files.items():
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(content, encoding="utf-8")
    git("add", ".")
    git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.com", "commit", "-qm", "fixture")
    (tmp_path / "README.md").write_text("Uncommitted", encoding="utf-8")
    archive = build_release_package(tmp_path)
    with ZipFile(archive) as package:
        entries = {name.split("/", 1)[1]: package.read(name) for name in package.namelist()}
    assert set(entries) == {".gitignore", "LICENSE", "pyproject.toml", "docs/third-party/NOTICE", "README.md"}
    assert entries["LICENSE"] == b"Commercial terms"
    assert entries["docs/third-party/NOTICE"] == b"Third-party notice"
    assert entries["README.md"] == b"Customer guide"
    assert b'MIT' not in entries["pyproject.toml"]
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    manifest = json.loads(next(archive.parent.glob("*-manifest.json")).read_text())
    assert manifest["source_commit"] == git("rev-parse", "HEAD")
    assert manifest["files_included"] == len(entries)
    assert manifest["sha256"] == digest == archive.with_suffix(".zip.sha256").read_text().split()[0]
