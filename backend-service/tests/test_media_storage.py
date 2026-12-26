"""Uploads go through one module; a deleted account leaves no picture behind."""

import re
import uuid
from pathlib import Path

import pytest

from app.services import media_storage

APP = Path(__file__).resolve().parents[1] / "app"


@pytest.fixture
def media(tmp_path, monkeypatch):
    monkeypatch.setattr(media_storage, "MEDIA_DIR", tmp_path)
    return tmp_path


async def test_deleting_an_account_removes_only_its_own_avatar(media):
    gone, stays = uuid.uuid4(), uuid.uuid4()
    await media_storage.save_avatar(gone, ".png", b"a")
    kept = await media_storage.save_avatar(stays, ".png", b"b")

    await media_storage.delete_avatars(gone)

    assert [path.name for path in (media / "avatars").iterdir()] == [kept.rsplit("/", 1)[1]]


async def test_a_failed_write_leaves_no_file(media, monkeypatch):
    def full_disk(*_):
        raise OSError("No space left on device")

    monkeypatch.setattr(media_storage.os, "replace", full_disk)
    with pytest.raises(OSError):
        await media_storage.save_media("badges", "x.png", b"a")

    assert list((media / "badges").iterdir()) == []


async def test_without_the_volume_files_go_to_the_static_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(media_storage, "MEDIA_DIR", tmp_path / "missing")
    monkeypatch.setattr(media_storage, "STATIC_DIR", tmp_path / "static")

    assert await media_storage.save_media("ielts", "x.mp3", b"a") == "/static/ielts/x.mp3"
    assert (tmp_path / "static" / "ielts" / "x.mp3").read_bytes() == b"a"


def test_both_ways_to_delete_an_account_remove_the_avatar():
    for route in ("users.py", "user_management.py"):
        source = (APP / "routes" / route).read_text()
        assert len(re.findall(r"await permanently_delete_user\(", source)) == len(
            re.findall(r"await delete_avatars\(", source)
        ), route


def test_no_other_module_writes_uploads():
    writers = {
        path.relative_to(APP).as_posix() for path in APP.rglob("*.py") if ".write_bytes(" in path.read_text()
    }
    assert writers == {"services/media_storage.py"}
