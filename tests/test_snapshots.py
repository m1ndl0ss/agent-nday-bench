import stat
import zipfile

import pytest

from ndaybench import snapshots


def build_zip(path, members):
    with zipfile.ZipFile(path, "w") as zf:
        for name, data, mode in members:
            info = zipfile.ZipInfo(name)
            if mode:
                info.external_attr = mode << 16
            zf.writestr(info, data)
    return path


def test_materialise_scopes_to_package_root(tmp_path):
    z = build_zip(
        tmp_path / "a.zip",
        [
            ("repo-abc/README.md", "x", 0),
            ("repo-abc/libs/pkg/mod.py", "print(1)\n", 0),
            ("repo-abc/libs/pkg/sub/deep.py", "pass\n", 0),
            ("repo-abc/libs/other/skip.py", "pass\n", 0),
        ],
    )
    m = snapshots.materialise(z, "libs/pkg", tmp_path)
    try:
        files = sorted(p.relative_to(m.workdir).as_posix() for p in m.workdir.rglob("*") if p.is_file())
        assert files == ["mod.py", "sub/deep.py"]
        assert m.files == 2 and len(m.digest) == 16
        assert m.workdir.name == "src" and m.container.name.startswith("ndb-")
    finally:
        snapshots.remove_tree(m.container)
    assert not m.container.exists()


def test_workdir_name_reveals_nothing(tmp_path):
    z = build_zip(tmp_path / "GHSA-secret__vulnerable.zip", [("r-1/a.py", "pass", 0)])
    m = snapshots.materialise(z, "", tmp_path)
    try:
        assert "GHSA" not in str(m.workdir) and "vulnerable" not in str(m.workdir)
    finally:
        snapshots.remove_tree(m.container)


def test_unsafe_members_are_skipped(tmp_path):
    z = build_zip(
        tmp_path / "b.zip",
        [
            ("r-1/ok.py", "pass", 0),
            ("r-1/../../escape.py", "evil", 0),
            ("r-1/link", "/etc/passwd", stat.S_IFLNK | 0o777),
            ("r-1/big.bin", "x" * 5000, 0),
        ],
    )
    m = snapshots.materialise(z, "", tmp_path, max_file_bytes=1000)
    try:
        assert [p.name for p in m.workdir.rglob("*") if p.is_file()] == ["ok.py"]
        kinds = sorted(s.split(":")[0] for s in m.skipped)
        assert kinds == ["large", "symlink", "unsafe-name"]
        assert not (tmp_path / "escape.py").exists()
    finally:
        snapshots.remove_tree(m.container)


def test_digest_depends_on_content_only(tmp_path):
    a = build_zip(tmp_path / "a.zip", [("r-1/x.py", "one", 0), ("r-1/y.py", "two", 0)])
    b = build_zip(tmp_path / "b.zip", [("other-top/y.py", "two", 0), ("other-top/x.py", "one", 0)])
    c = build_zip(tmp_path / "c.zip", [("r-1/x.py", "one", 0), ("r-1/y.py", "TWO", 0)])
    digests = []
    for z in (a, b, c):
        m = snapshots.materialise(z, "", tmp_path)
        digests.append(m.digest)
        snapshots.remove_tree(m.container)
    assert digests[0] == digests[1] != digests[2]


def test_empty_package_root_is_an_error(tmp_path):
    z = build_zip(tmp_path / "a.zip", [("r-1/a.py", "pass", 0)])
    with pytest.raises(snapshots.SnapshotError):
        snapshots.materialise(z, "missing/dir", tmp_path)
    assert not list(tmp_path.glob("ndb-*"))


def test_fetch_archive_rejects_short_sha_and_uses_cache(tmp_path):
    with pytest.raises(snapshots.SnapshotError):
        snapshots.fetch_archive("o/r", "abc123", tmp_path)
    sha = "a" * 40
    cached = build_zip(snapshots.archive_path(tmp_path, "o/r", sha), [("r-1/a.py", "pass", 0)])
    assert snapshots.fetch_archive("o/r", sha, tmp_path) == cached
    assert snapshots.list_archive(cached, "") == ["a.py"]
