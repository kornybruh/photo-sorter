"""The JSON API, end to end through Flask's test client."""
import csv
import io
import os
import sys
import time
import zipfile

from sorter import config, platform_utils
from conftest import join, state, file_current, make_photo


# ---------- filing, skip, undo ----------
def test_assign_copies_and_never_touches_original(client, folder):
    before = (folder / "IMG_000.JPG").read_bytes()
    f = file_current(client, "people_1")
    assert f == "IMG_000.JPG"
    assert (folder / "sorted" / "people_1" / f).read_bytes() == before
    assert (folder / f).exists()
    assert state(client)["current"] == "IMG_001.JPG"


def test_assign_refuses_a_photo_someone_already_filed(client):
    f = file_current(client, "a")
    r = client.post("/api/assign", json={"category": "b", "file": f})
    assert r.status_code == 409


def test_assign_rejects_unknown_file(client):
    r = client.post("/api/assign", json={"category": "b", "file": "../../etc/passwd"})
    assert r.status_code == 400


def test_skip_then_comes_back_last(client):
    first = state(client)["current"]
    client.post("/api/skip", json={"file": first})
    assert state(client)["current"] != first
    for _ in range(11):
        file_current(client, "x")
    assert state(client)["current"] == first  # skipped photo returns at the end


def test_undo_restores_last_photo_and_removes_copy(client, folder):
    f = file_current(client, "people_1")
    client.post("/api/undo", json={"section": 1, "sections": 1})
    assert state(client)["current"] == f
    assert not (folder / "sorted" / "people_1" / f).exists()


def test_bulk_assign_and_refile_cleans_old_copy(client, folder):
    r = client.post("/api/bulk_assign", json={"category": "a", "files": ["IMG_003.JPG", "IMG_004.JPG"]}).get_json()
    assert r["count"] == 2
    client.post("/api/reassign", json={"file": "IMG_003.JPG", "category": "b"})
    assert (folder / "sorted" / "b" / "IMG_003.JPG").exists()
    assert not (folder / "sorted" / "a" / "IMG_003.JPG").exists()


def test_rename_and_delete_category(client, folder):
    file_current(client, "old")
    client.post("/api/rename", json={"old": "old", "new": "new"})
    names = [c["name"] for c in state(client)["categories"]]
    assert "new" in names and "old" not in names
    client.post("/api/delete_category", json={"category": "new"})
    assert state(client)["reviewed"] == 0
    assert not (folder / "sorted" / "new").exists()


def test_trash_always_listed_last(client):
    file_current(client, "zzz")
    file_current(client, "atmosphere")
    assert [c["name"] for c in state(client)["categories"]][-1] == "trash"


def test_sync_drops_photos_deleted_by_hand(client, folder):
    f = file_current(client, "a")
    os.remove(folder / "sorted" / "a" / f)
    assert client.post("/api/sync").get_json()["changed"] is True
    assert state(client)["current"] == f


# ---------- multiplayer ----------
def test_join_assigns_distinct_slots_then_room_full(client):
    assert join(client, "host", sections=2)["section"] == 1
    assert join(client, "friend")["section"] == 2
    assert join(client, "third")["room_full"] is True
    assert join(client, "friend")["section"] == 2  # rejoining keeps your slot


def test_solo_room_second_device_is_full_not_doubled_up(client):
    # regression: everyone used to land on slot 1 when sections == 1
    join(client, "host", sections=1)
    assert join(client, "someone")["room_full"] is True


def test_shrinking_room_reassigns(client):
    join(client, "a", sections=3); join(client, "b"); join(client, "c")
    join(client, "a", sections=2)
    assert join(client, "c")["room_full"] is True


def test_kick_frees_the_slot(client):
    join(client, "a", sections=2); join(client, "b")
    client.post("/api/kick", json={"section": 2})
    assert join(client, "c")["section"] == 2


def test_two_players_never_get_the_same_photo(client):
    join(client, "a", sections=2); join(client, "b")
    seen = set()
    for _ in range(12):
        for sec in (1, 2):
            cur = state(client, sec, 2)["current"]
            if cur:
                assert cur not in seen
                seen.add(cur)
                file_current(client, "x", sec, 2)
    assert len(seen) == 12 and state(client, 1, 2)["reviewed"] == 12


def test_finished_player_switches_to_helping(client):
    join(client, "a", sections=2); join(client, "b")
    for _ in range(6):
        file_current(client, "x", 1, 2)
    s1, s2 = state(client, 1, 2), state(client, 2, 2)
    assert s1["helping"] == 2 and s1["current"] and s1["current"] != s2["current"]


def test_online_presence(client):
    join(client, "a", sections=2)
    rows = client.get("/api/sections_progress?sections=2").get_json()["sections"]
    assert rows[0]["online"] is True and rows[1]["online"] is False
    room_path = config.ROOM_FILE
    import json
    room = json.load(open(room_path))
    room["last_seen"]["a"] = time.time() - 120
    json.dump(room, open(room_path, "w"))
    rows = client.get("/api/sections_progress?sections=2").get_json()["sections"]
    assert rows[0]["online"] is False and rows[0]["seen_ago"] >= 119


# ---------- host-only ----------
def test_clear_all_is_host_only(client, remote, folder):
    file_current(client, "a")
    assert remote.post("/api/clear_all").status_code == 403
    assert client.post("/api/clear_all").get_json()["ok"] is True
    assert state(client)["reviewed"] == 0


def test_folder_picker_is_host_only(remote):
    assert remote.post("/api/pick_folder").status_code == 403


# ---------- export ----------
def test_export_csv_records_who_and_when(client):
    join(client, "a", sections=2); join(client, "b")
    file_current(client, "people_1", 2, 2)
    text = client.get("/api/export.csv").data.decode("utf-8-sig")
    rows = list(csv.DictReader(io.StringIO(text)))
    assert rows[0]["category"] == "people_1" and rows[0]["player"] == "2" and rows[0]["filed_at"]


def test_export_zip_contains_category(client):
    f = file_current(client, "people_1")
    z = zipfile.ZipFile(io.BytesIO(client.get("/api/export_zip/people_1").data))
    assert z.namelist() == [f"people_1/{f}"]
    assert client.get("/api/export_zip/nope").status_code == 404


def test_stats(client):
    file_current(client, "a"); file_current(client, "a"); file_current(client, "b")
    s = client.get("/api/stats").get_json()
    assert s["reviewed"] == 3 and s["total"] == 12
    assert {c["name"]: c["count"] for c in s["categories"]}["a"] == 2


# ---------- duplicates ----------
def test_multi_folder_duplicates_found_and_fixed(client, folder):
    f = file_current(client, "a")
    (folder / "sorted" / "b").mkdir()
    (folder / "sorted" / "b" / f).write_bytes((folder / f).read_bytes())
    items = client.get("/api/duplicates/multi").get_json()["items"]
    assert items == [{"file": f, "folders": ["a", "b"], "recorded": "a"}]
    assert client.post("/api/duplicates/fix_multi", json={}).get_json()["removed"] == 1
    assert (folder / "sorted" / "a" / f).exists() and (folder / f).exists()
    assert client.get("/api/duplicates/multi").get_json()["items"] == []


def test_lookalike_scan_finds_copies(client, folder):
    (folder / "IMG_000b.JPG").write_bytes((folder / "IMG_000.JPG").read_bytes())
    client.post("/api/lookalike/start")
    for _ in range(100):
        r = client.get("/api/lookalike").get_json()
        if not r["running"]:
            break
        time.sleep(0.05)
    files = [[i["file"] for i in g] for g in r["groups"]]
    assert ["IMG_000.JPG", "IMG_000b.JPG"] in files


def test_bursts_grouped_by_capture_time(client, folder):
    for f in os.listdir(folder):
        if f.endswith(".JPG"):
            os.remove(folder / f)
    for i, t in enumerate(["10:00:00", "10:00:01", "10:00:02", "10:05:00", "10:09:00", "10:09:01"]):
        make_photo(folder / f"B_{i}.JPG", shot_at=f"2026:12:01 {t}")
    bursts = client.get("/api/undecided_list?section=1&sections=1").get_json()["bursts"]
    assert bursts == [["B_0.JPG", "B_1.JPG", "B_2.JPG"], ["B_4.JPG", "B_5.JPG"]]


# ---------- Mac / cross-platform ----------
def test_macos_hidden_appledouble_files_ignored(client, folder):
    (folder / "._IMG_000.JPG").write_bytes(b"\x00\x05\x16\x07 not an image")
    (folder / ".hidden.jpg").write_bytes(b"x")
    assert state(client)["total"] == 12


def test_open_folder_uses_open_on_mac(client, monkeypatch):
    calls = []
    monkeypatch.setattr(platform_utils.sys, "platform", "darwin")
    monkeypatch.setattr(platform_utils.subprocess, "Popen", lambda args: calls.append(args))
    assert client.post("/api/open_folder", json={"category": "people_1"}).get_json()["ok"]
    assert calls[0][0] == "open" and calls[0][1].endswith(os.path.join("sorted", "people_1"))


def test_mac_folder_picker_uses_applescript(client, monkeypatch, tmp_path):
    picked = tmp_path / "other_event"
    picked.mkdir()

    class R:
        returncode, stdout, stderr = 0, str(picked) + "/\n", ""
    seen = {}
    monkeypatch.setattr(platform_utils.sys, "platform", "darwin")
    monkeypatch.setattr(platform_utils.subprocess, "run", lambda args, **kw: seen.setdefault("args", args) and R)
    r = client.post("/api/pick_folder").get_json()
    assert seen["args"][0] == "osascript"
    assert r["ok"] and r["path"] == str(picked)
    assert client.get("/api/current_folder").get_json()["folder"] == str(picked)


def test_mac_folder_picker_cancel(client, monkeypatch):
    class R:
        returncode, stdout, stderr = 1, "", "execution error: User canceled. (-128)"
    monkeypatch.setattr(platform_utils.sys, "platform", "darwin")
    monkeypatch.setattr(platform_utils.subprocess, "run", lambda args, **kw: R)
    assert client.post("/api/pick_folder").get_json()["error"] == "cancelled"
