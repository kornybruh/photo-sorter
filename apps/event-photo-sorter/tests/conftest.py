"""
Shared fixtures. Every test gets its own throwaway photo folder (pytest's
tmp_path), so nothing ever touches a real event folder or last_folder.json.
"""
import os
import sys

import pytest
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sorter import config  # noqa: E402


def make_photo(path, color=(120, 60, 200), size=(64, 48), shot_at=None, seed=0):
    # random blocks so each photo has its own structure (solid colours all
    # look identical to the look-alike hash)
    import random
    rnd = random.Random(seed)
    img = Image.new("RGB", size, color)
    for x in range(0, size[0], 8):
        for y in range(0, size[1], 8):
            v = rnd.randrange(256)
            img.paste((v, v, v), (x, y, x + 8, y + 8))
    exif = Image.Exif()
    if shot_at:
        exif.get_ifd(0x8769)[0x9003] = shot_at
    img.save(path, quality=90, exif=exif)


@pytest.fixture
def folder(tmp_path, monkeypatch):
    """A folder with 12 distinct photos, set as the active folder."""
    # don't let tests overwrite the real "last used folder" file
    monkeypatch.setattr(config, "LAST_FOLDER_FILE", str(tmp_path / "last_folder.json"))
    photos = tmp_path / "event"
    photos.mkdir()
    for i in range(12):
        make_photo(photos / f"IMG_{i:03d}.JPG", color=(i * 20 % 256, 255 - i * 15, (i * 70) % 256), seed=i)
    config.set_active_folder(str(photos))
    yield photos
    config.SRC = None


@pytest.fixture
def client(folder):
    import sorter
    sorter.app.config["TESTING"] = True
    return sorter.app.test_client()


@pytest.fixture
def remote(client):
    """Requests that look like they come from another device on the WiFi."""
    class Remote:
        def get(self, url, **kw):
            return client.get(url, environ_base={"REMOTE_ADDR": "10.9.9.9"}, **kw)

        def post(self, url, **kw):
            return client.post(url, environ_base={"REMOTE_ADDR": "10.9.9.9"}, **kw)
    return Remote()


def join(client, cid, sections=None):
    body = {"client_id": cid}
    if sections is not None:
        body["requested_sections"] = sections
    return client.post("/api/join", json=body).get_json()


def state(client, section=1, sections=1):
    return client.get(f"/api/state?section={section}&sections={sections}").get_json()


def file_current(client, category, section=1, sections=1):
    """File whatever this player is looking at, like clicking a category."""
    cur = state(client, section, sections)["current"]
    r = client.post("/api/assign", json={"category": category, "file": cur,
                                         "section": section, "sections": sections})
    assert r.status_code == 200, r.get_json()
    return cur
