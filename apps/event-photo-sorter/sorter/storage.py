"""
Load/save the small JSON files that live inside <folder>/sorted/:
manual_progress.json, skipped.json, multiplayer_room.json, filed_log.json,
image_hashes.json.

Always reads config.PROGRESS_FILE etc. via the config module (not imported
by name) so these functions pick up whichever folder is currently active,
even if it changes after this module was first imported.
"""
import os
import json

from . import config


def load_progress():
    if os.path.exists(config.PROGRESS_FILE):
        with open(config.PROGRESS_FILE, "r") as f:
            return json.load(f)
    return {}


def save_progress(progress):
    with open(config.PROGRESS_FILE, "w") as f:
        json.dump(progress, f, indent=2)


def load_skipped():
    if os.path.exists(config.SKIPPED_FILE):
        with open(config.SKIPPED_FILE, "r") as f:
            return set(json.load(f))
    return set()


def save_skipped(skipped):
    with open(config.SKIPPED_FILE, "w") as f:
        json.dump(sorted(skipped), f, indent=2)


def load_room():
    if os.path.exists(config.ROOM_FILE):
        try:
            with open(config.ROOM_FILE, "r") as f:
                room = json.load(f)
            room.setdefault("sections", 1)
            room.setdefault("assignments", {})
            room.setdefault("last_assigned", {})
            room.setdefault("last_seen", {})
            return room
        except Exception:
            pass
    return {"sections": 1, "assignments": {}, "last_assigned": {}, "last_seen": {}}


def save_room(room):
    with open(config.ROOM_FILE, "w") as f:
        json.dump(room, f, indent=2)


def _load_json(path, default):
    if path and os.path.exists(path):
        try:
            with open(path, "r") as f:
                return json.load(f)
        except Exception:
            pass
    return default


def load_log():
    """filename -> {"by": section number, "at": unix time} for every filing."""
    return _load_json(config.LOG_FILE, {})


def save_log(log):
    with open(config.LOG_FILE, "w") as f:
        json.dump(log, f)


def load_hashes():
    """filename -> [mtime, size, dhash hex] -- cache for the look-alike scan."""
    return _load_json(config.HASH_FILE, {})


def save_hashes(hashes):
    with open(config.HASH_FILE, "w") as f:
        json.dump(hashes, f)
