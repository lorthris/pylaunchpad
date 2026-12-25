"""Tests for the SQLite backup and restore commands."""

import argparse
import os
import re
import sqlite3
from contextlib import closing

import pytest

from pylaunchpad import cli
from pylaunchpad.models.user import User

TABLE = User.__tablename__


def make_database(path, email, table=TABLE):
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(f"CREATE TABLE {table} (email TEXT)")
        db.execute(f"CREATE INDEX by_email ON {table} (email)")
        db.executemany(f"INSERT INTO {table} VALUES (?)", [(f"{i:05}{email}",) for i in range(500)])


def first_email(path):
    with closing(sqlite3.connect(path)) as db:
        return db.execute(f"SELECT email FROM {TABLE} ORDER BY email").fetchone()[0]


def restore(source, dest):
    return cli.restore_database(argparse.Namespace(source=str(source), dest=str(dest)))


def backup(source, dest):
    return cli.backup_database(argparse.Namespace(source=str(source), dest=str(dest)))


def names(folder):
    return sorted(path.name for path in folder.iterdir())


def test_restore_replaces_the_database_and_leaves_nothing_else(tmp_path, monkeypatch):
    make_database(tmp_path / "backup.db", "new")
    make_database(tmp_path / "live.db", "old")
    argv = ["pylaunchpad", "restore", "--source", str(tmp_path / "backup.db"), "--dest", str(tmp_path / "live.db")]
    monkeypatch.setattr("sys.argv", argv)
    assert cli.main() == 0
    assert first_email(tmp_path / "live.db") == "00000new"
    assert names(tmp_path) == ["backup.db", "live.db"]


def test_restore_works_where_the_database_is_lost(tmp_path):
    make_database(tmp_path / "backup.db", "new")
    assert restore(tmp_path / "backup.db", tmp_path / "live.db") == 0
    assert first_email(tmp_path / "live.db") == "00000new"


def damage_a_page(path):
    data = bytearray(path.read_bytes())
    data[-4096:] = b"\x5a" * 4096
    path.write_bytes(data)


@pytest.mark.parametrize("fault, message", [
    ("missing", "not found"),
    ("empty", "no users table"),
    ("text", "not a database"),
    ("truncated", "malformed"),
    # An older SQLite raises "malformed" here, a newer one reports the page in its check.
    ("damaged page", "damaged|malformed"),
    ("other tables", "no users table"),
])
def test_restore_refuses_a_bad_backup(tmp_path, capsys, fault, message):
    source = tmp_path / "backup.db"
    if fault == "empty":
        source.touch()
    elif fault == "text":
        source.write_text("not a database, only text " * 100)
    elif fault == "other tables":
        make_database(source, "new", table="notes")
    elif fault != "missing":
        make_database(source, "new")
        if fault == "truncated":
            source.write_bytes(source.read_bytes()[:6000])
        else:
            damage_a_page(source)
    make_database(tmp_path / "live.db", "old")
    before = (tmp_path / "live.db").read_bytes()

    assert restore(source, tmp_path / "live.db") == 1
    assert re.search(message, capsys.readouterr().out)
    assert (tmp_path / "live.db").read_bytes() == before
    assert set(names(tmp_path)) <= {"backup.db", "live.db"}


@pytest.mark.parametrize("suffix", ["-journal", "-wal", "-shm"])
def test_restore_removes_the_old_journal_files(tmp_path, suffix):
    make_database(tmp_path / "backup.db", "new")
    make_database(tmp_path / "live.db", "old")
    (tmp_path / f"live.db{suffix}").write_bytes(b"stale")

    assert restore(tmp_path / "backup.db", tmp_path / "live.db") == 0
    assert names(tmp_path) == ["backup.db", "live.db"]
    assert first_email(tmp_path / "live.db") == "00000new"


@pytest.mark.parametrize("step", ["copy", "swap"])
def test_a_failure_before_the_swap_keeps_the_old_database(tmp_path, monkeypatch, step):
    make_database(tmp_path / "backup.db", "new")
    live = tmp_path / "live.db"
    make_database(live, "old")
    for suffix in ("-journal", "-wal", "-shm"):
        (tmp_path / f"live.db{suffix}").write_bytes(suffix.encode())
    before = {path.name: path.read_bytes() for path in tmp_path.iterdir()}
    real_replace = os.replace

    def fail(*args, **kwargs):
        raise OSError("disk full")

    def fail_swap(source, target):
        if os.fspath(target) == str(live):
            fail()
        real_replace(source, target)

    if step == "copy":
        monkeypatch.setattr(cli, "closing", closing_that_fails_on_the_copy(fail))
    else:
        monkeypatch.setattr(cli.os, "replace", fail_swap)

    assert restore(tmp_path / "backup.db", live) == 1
    assert {path.name: path.read_bytes() for path in tmp_path.iterdir()} == before


def closing_that_fails_on_the_copy(fail):
    """Let the source connection open, then fail when the second connection, the copy, is made."""
    opened = []

    def wrapper(connection):
        opened.append(connection)
        if len(opened) == 2:
            connection.close()
            fail()
        return closing(connection)

    return wrapper


def test_a_failed_backup_leaves_no_file(tmp_path):
    (tmp_path / "source.db").write_text("not a database, only text " * 100)
    assert backup(tmp_path / "source.db", tmp_path / "backup.db") == 1
    assert names(tmp_path) == ["source.db"]


def test_a_backup_that_cannot_take_its_name_leaves_no_file(tmp_path):
    make_database(tmp_path / "source.db", "new")
    (tmp_path / "backup.db").mkdir()
    assert backup(tmp_path / "source.db", tmp_path / "backup.db") == 1
    assert names(tmp_path) == ["backup.db", "source.db"]


@pytest.mark.parametrize("command", [backup, restore])
def test_the_commands_close_their_connections(tmp_path, monkeypatch, command):
    make_database(tmp_path / "source.db", "new")
    opened = []
    real_connect = sqlite3.connect

    def connect(*args, **kwargs):
        opened.append(real_connect(*args, **kwargs))
        return opened[-1]

    monkeypatch.setattr(sqlite3, "connect", connect)
    assert command(tmp_path / "source.db", tmp_path / "dest.db") == 0
    assert len(opened) == 2
    for connection in opened:
        with pytest.raises(sqlite3.ProgrammingError):
            connection.execute("SELECT 1")


@pytest.mark.skipif(os.name != "posix", reason="Windows has no owner-only file mode")
def test_only_the_owner_can_read_a_backup(tmp_path):
    make_database(tmp_path / "source.db", "new")
    old_mask = os.umask(0o022)
    try:
        assert backup(tmp_path / "source.db", tmp_path / "backup.db") == 0
    finally:
        os.umask(old_mask)
    assert (tmp_path / "backup.db").stat().st_mode & 0o777 == 0o600


def refuse_to_delete(monkeypatch, matches):
    real_unlink = cli.Path.unlink

    def unlink(path, missing_ok=False):
        if matches(path.name):
            raise PermissionError("file in use")
        real_unlink(path, missing_ok=missing_ok)

    monkeypatch.setattr(cli.Path, "unlink", unlink)


def test_a_restore_succeeds_when_an_old_journal_file_cannot_be_deleted(tmp_path, monkeypatch, capsys):
    make_database(tmp_path / "backup.db", "new")
    live = tmp_path / "live.db"
    make_database(live, "old")
    for suffix in ("-journal", "-wal", "-shm"):
        (tmp_path / f"live.db{suffix}").write_bytes(b"stale")
    # The first file deleted, so that the other two show the clean-up goes on.
    refuse_to_delete(monkeypatch, lambda name: name == "live.db-journal.old")

    assert restore(tmp_path / "backup.db", live) == 0
    assert first_email(live) == "00000new"
    assert names(tmp_path) == ["backup.db", "live.db", "live.db-journal.old"]
    out = capsys.readouterr().out
    assert str(tmp_path / "live.db-journal.old") in out
    assert "Database restored" in out
    assert "Restore failed" not in out


@pytest.mark.parametrize("command, step", [
    (backup, "copy"),
    (backup, "swap"),
    (restore, "copy"),
    (restore, "swap"),
])
def test_a_failed_clean_up_keeps_the_first_error(tmp_path, monkeypatch, capsys, command, step):
    make_database(tmp_path / "source.db", "new")

    def fail(*args, **kwargs):
        raise OSError("disk full")

    if step == "copy":
        monkeypatch.setattr(cli, "closing", closing_that_fails_on_the_copy(fail))
    else:
        monkeypatch.setattr(cli.os, "replace", fail)
    refuse_to_delete(monkeypatch, lambda name: name.startswith(".dest.db."))

    assert command(tmp_path / "source.db", tmp_path / "dest.db") == 1
    out = capsys.readouterr().out
    assert re.search("failed: disk full", out)
    [leftover] = [name for name in names(tmp_path) if name != "source.db"]
    assert str(tmp_path / leftover) in out


def test_a_journal_file_that_cannot_be_moved_back_keeps_the_first_error(tmp_path, monkeypatch, capsys):
    make_database(tmp_path / "backup.db", "new")
    live = tmp_path / "live.db"
    make_database(live, "old")
    for suffix in ("-journal", "-wal", "-shm"):
        (tmp_path / f"live.db{suffix}").write_bytes(suffix.encode())
    before = live.read_bytes()
    real_replace = os.replace

    def replace(source, target):
        if os.fspath(target) == str(live):
            raise OSError("disk full")
        # The first file moved back, so that the other two show the roll-back goes on.
        if os.fspath(source) == f"{live}-journal.old":
            raise PermissionError("file in use")
        real_replace(source, target)

    monkeypatch.setattr(cli.os, "replace", replace)

    assert restore(tmp_path / "backup.db", live) == 1
    out = capsys.readouterr().out
    assert "Restore failed: disk full" in out
    assert f"move {live}-journal.old back to {live}-journal, rename it by hand" in out
    assert live.read_bytes() == before
    assert names(tmp_path) == ["backup.db", "live.db", "live.db-journal.old", "live.db-shm", "live.db-wal"]
    assert (tmp_path / "live.db-wal").read_bytes() == b"-wal"
    assert (tmp_path / "live.db-shm").read_bytes() == b"-shm"
