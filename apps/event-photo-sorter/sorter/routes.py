"""
All HTTP endpoints: the page itself, plus the JSON API the frontend
(static/js/app.js) talks to.
"""
import csv
import io
import os
import shutil
import tempfile
import threading
import time
import zipfile
from datetime import datetime

from flask import jsonify, request, Response, render_template, send_file

from . import config
from .app import app, state_lock
from .network import LOCAL_ADDRESSES, get_lan_ip
from .logic import (
    sanitize_name, existing_categories, category_last_photo,
    next_new_person_number, first_undecided, get_partition, partition_slice,
    undecided_in, work_queue, group_lookalikes,
)
from .photos import list_files, fast_open, get_photo_info, dhash, capture_time
from .storage import (
    load_progress, save_progress, load_skipped, save_skipped,
    load_room, save_room, load_log, save_log, load_hashes, save_hashes,
)

ONLINE_SECONDS = 12  # clients re-join every 3s; a few missed ticks = offline
from PIL import Image


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/server_info")
def api_server_info():
    return jsonify({"lan_url": f"http://{get_lan_ip()}:{config.PORT}"})


@app.route("/api/current_folder")
def api_current_folder():
    return jsonify({"folder": config.SRC})


@app.route("/api/pick_folder", methods=["POST"])
def api_pick_folder():
    # opens a native folder-picker dialog ON THE HOST MACHINE -- only makes
    # sense (and is only allowed) from the device actually running the server
    if request.remote_addr not in LOCAL_ADDRESSES:
        return jsonify({"ok": False, "error": "Only the host machine can pick a folder"}), 403
    try:
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        path = filedialog.askdirectory(title="Pick the folder of photos to sort")
        root.destroy()
    except Exception as e:
        return jsonify({"ok": False, "error": f"Couldn't open folder picker: {e}"}), 500
    if not path:
        return jsonify({"ok": False, "error": "cancelled"})
    with state_lock:
        config.set_active_folder(path)
    return jsonify({"ok": True, "path": config.SRC})


def _current_for(files, progress, skipped, section, sections):
    """(current file or None, the work queue, index in it, section being
    helped or None). Clears the skip list when only skipped photos are left,
    same as before -- callers must save_skipped() if it changed."""
    queue, helping = work_queue(files, progress, section, sections)
    idx, revisiting = first_undecided(queue, progress, skipped)
    if revisiting and skipped:
        skipped.clear()
        save_skipped(skipped)
        idx, _ = first_undecided(queue, progress, skipped)
    current = queue[idx] if idx < len(queue) else None
    return current, queue, idx, helping


def _target_file(data, files, progress, skipped, section, sections):
    """The photo an action applies to. The client sends the file it's
    actually looking at -- with auto-balance, "this player's next photo"
    can shift between the page loading and the click landing (someone else
    filed something), and filing a photo you never saw would be bad."""
    wanted = os.path.basename(str(data.get("file") or ""))
    if wanted:
        if wanted not in files:
            return None, ("that photo isn't in this folder", 400)
        if wanted in progress:
            return None, ("someone already filed that photo", 409)
        return wanted, None
    current, _, _, _ = _current_for(files, progress, skipped, section, sections)
    if current is None:
        return None, ("nothing to assign", 400)
    return current, None


def _log_filing(fnames, section):
    log = load_log()
    now = time.time()
    for f in fnames:
        log[f] = {"by": section, "at": now}
    save_log(log)


@app.route("/api/state")
def api_state():
    if config.SRC is None:
        return jsonify({"no_folder": True, "current": None, "total": 0, "reviewed": 0,
                         "section_total": 0, "section_reviewed": 0, "upcoming": [], "categories": []})
    section, sections = get_partition(request.args)
    with state_lock:
        files = list_files()
        progress = load_progress()
        skipped = load_skipped()
        my_files = partition_slice(files, section, sections)
        current, queue, idx, helping = _current_for(files, progress, skipped, section, sections)

        cats, counts = existing_categories(progress)
        upcoming = [f for f in queue[idx + 1:] if f not in progress][:8] if current else []
        section_total = len(my_files)
        section_reviewed = sum(1 for f in my_files if f in progress)

        return jsonify({
            "current": current,
            "total": len(files),
            "reviewed": len(progress),
            "section_total": section_total,
            "section_reviewed": section_reviewed,
            "upcoming": upcoming,
            "helping": helping,
            "categories": [
                {"name": c, "count": counts.get(c, 0),
                 "thumb": category_last_photo(progress, c)}
                for c in cats
            ],
        })


@app.route("/api/undecided_list")
def api_undecided_list():
    if config.SRC is None:
        return jsonify({"files": []})
    section, sections = get_partition(request.args)
    try:
        limit = max(1, min(500, int(request.args.get("limit", 150))))
    except (TypeError, ValueError):
        limit = 150
    with state_lock:
        files = list_files()
        progress = load_progress()
        queue, helping = work_queue(files, progress, section, sections)
        undecided = undecided_in(queue, progress)[:limit]
    # burst groups: neighbours shot <= 2s apart (EXIF time), so near-identical
    # burst frames can be selected and filed together in one go
    bursts, run = [], []
    prev_t = None
    for f in undecided:
        t = capture_time(os.path.join(config.SRC, f))
        if t is not None and prev_t is not None and abs(t - prev_t) <= 2 and run:
            run.append(f)
        else:
            if len(run) > 1:
                bursts.append(run)
            run = [f]
        prev_t = t
    if len(run) > 1:
        bursts.append(run)
    return jsonify({"files": undecided, "bursts": bursts, "helping": helping})


@app.route("/api/photo/<path:fname>")
def api_photo(fname):
    if config.SRC is None:
        return "not found", 404
    fname = os.path.basename(fname)
    path = os.path.join(config.SRC, fname)
    if not os.path.exists(path):
        return "not found", 404
    try:
        size = int(request.args.get("size", 1600))
    except ValueError:
        size = 1600
    img = fast_open(path, (size, size))
    img.thumbnail((size, size), Image.LANCZOS)
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="JPEG", quality=85)
    buf.seek(0)
    resp = Response(buf.read(), mimetype="image/jpeg")
    resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    return resp


@app.route("/api/photo_info/<path:fname>")
def api_photo_info(fname):
    if config.SRC is None:
        return jsonify({"error": "not found"}), 404
    fname = os.path.basename(fname)
    path = os.path.join(config.SRC, fname)
    if not os.path.exists(path):
        return jsonify({"error": "not found"}), 404
    return jsonify(get_photo_info(path))


def _do_assign(fname, category, section=None):
    cat_dir = os.path.join(config.SORTED_DIR, category)
    os.makedirs(cat_dir, exist_ok=True)
    progress = load_progress()
    old = progress.get(fname)
    if old and old != category:
        # re-filing (e.g. from the duplicates view): don't leave a stray
        # copy behind in the old category folder
        stale = os.path.join(config.SORTED_DIR, old, fname)
        if os.path.exists(stale):
            try:
                os.remove(stale)
            except OSError:
                pass
    shutil.copy2(os.path.join(config.SRC, fname), os.path.join(cat_dir, fname))
    progress[fname] = category
    save_progress(progress)
    _log_filing([fname], section)
    skipped = load_skipped()
    if fname in skipped:
        skipped.discard(fname)
        save_skipped(skipped)


@app.route("/api/assign", methods=["POST"])
def api_assign():
    if config.SRC is None:
        return jsonify({"ok": False, "error": "no folder selected"}), 400
    data = request.get_json(force=True)
    category = sanitize_name(data.get("category", ""))
    section, sections = get_partition(data)
    if not category:
        return jsonify({"ok": False, "error": "empty category"}), 400
    with state_lock:
        files = list_files()
        progress = load_progress()
        skipped = load_skipped()
        fname, err = _target_file(data, files, progress, skipped, section, sections)
        if err:
            return jsonify({"ok": False, "error": err[0]}), err[1]
        try:
            _do_assign(fname, category, section)
        except Exception as e:
            return jsonify({"ok": False, "error": str(e)}), 500
        # persisted (not just in memory) so a server restart -- e.g. the
        # host closing and reopening the terminal -- doesn't scramble whose
        # Undo undoes what, or lose anyone's spot in the room
        room = load_room()
        room["last_assigned"][f"{section}:{sections}"] = fname
        save_room(room)
    return jsonify({"ok": True})


@app.route("/api/bulk_assign", methods=["POST"])
def api_bulk_assign():
    if config.SRC is None:
        return jsonify({"ok": False, "error": "no folder selected"}), 400
    data = request.get_json(force=True)
    category = sanitize_name(data.get("category", ""))
    files_in = [os.path.basename(f) for f in data.get("files", [])]
    section, _ = get_partition(data)
    if not category or not files_in:
        return jsonify({"ok": False, "error": "missing category or files"}), 400
    with state_lock:
        cat_dir = os.path.join(config.SORTED_DIR, category)
        os.makedirs(cat_dir, exist_ok=True)
        progress = load_progress()
        count = 0
        filed = []
        for fname in files_in:
            src = os.path.join(config.SRC, fname)
            if not os.path.exists(src):
                continue
            try:
                shutil.copy2(src, os.path.join(cat_dir, fname))
            except Exception:
                continue
            progress[fname] = category
            filed.append(fname)
            count += 1
        save_progress(progress)
        _log_filing(filed, section)
    return jsonify({"ok": True, "count": count})


@app.route("/api/skip", methods=["POST"])
def api_skip():
    if config.SRC is None:
        return jsonify({"ok": False, "error": "no folder selected"}), 400
    data = request.get_json(force=True)
    section, sections = get_partition(data)
    with state_lock:
        files = list_files()
        progress = load_progress()
        skipped = load_skipped()
        fname, err = _target_file(data, files, progress, skipped, section, sections)
        if fname:
            skipped.add(fname)
            save_skipped(skipped)
    return jsonify({"ok": True})


@app.route("/api/undo", methods=["POST"])
def api_undo():
    if config.SRC is None:
        return jsonify({"ok": False, "error": "no folder selected"}), 400
    data = request.get_json(force=True)
    section, sections = get_partition(data)
    with state_lock:
        progress = load_progress()
        room = load_room()
        key = f"{section}:{sections}"
        fname = room["last_assigned"].pop(key, None)
        save_room(room)
        if not fname or fname not in progress:
            # fall back to the globally most recent assignment
            if not progress:
                return jsonify({"ok": False, "error": "nothing to undo"}), 400
            fname = list(progress.keys())[-1]
        category = progress.pop(fname)
        path = os.path.join(config.SORTED_DIR, category, fname)
        if os.path.exists(path):
            try:
                os.remove(path)
            except Exception:
                pass
        save_progress(progress)
    return jsonify({"ok": True, "restored": fname})


@app.route("/api/rename", methods=["POST"])
def api_rename():
    if config.SRC is None:
        return jsonify({"ok": False, "error": "no folder selected"}), 400
    data = request.get_json(force=True)
    old_name = data.get("old", "")
    new_name = sanitize_name(data.get("new", ""))
    if not new_name or new_name == old_name:
        return jsonify({"ok": False, "error": "invalid name"}), 400
    with state_lock:
        old_dir = os.path.join(config.SORTED_DIR, old_name)
        new_dir = os.path.join(config.SORTED_DIR, new_name)
        os.makedirs(new_dir, exist_ok=True)
        if os.path.isdir(old_dir):
            for entry in os.listdir(old_dir):
                s = os.path.join(old_dir, entry)
                d = os.path.join(new_dir, entry)
                if not os.path.exists(d):
                    try:
                        shutil.move(s, d)
                    except Exception:
                        pass
            try:
                os.rmdir(old_dir)
            except OSError:
                pass
        progress = load_progress()
        for fname in list(progress.keys()):
            if progress[fname] == old_name:
                progress[fname] = new_name
        save_progress(progress)
    return jsonify({"ok": True})


@app.route("/api/delete_category", methods=["POST"])
def api_delete_category():
    if config.SRC is None:
        return jsonify({"ok": False, "error": "no folder selected"}), 400
    data = request.get_json(force=True)
    category = sanitize_name(data.get("category", ""))
    with state_lock:
        path = os.path.join(config.SORTED_DIR, category)
        if os.path.isdir(path):
            shutil.rmtree(path, ignore_errors=True)
        progress = load_progress()
        for fname in list(progress.keys()):
            if progress[fname] == category:
                del progress[fname]
        save_progress(progress)
    return jsonify({"ok": True})


@app.route("/api/open_folder", methods=["POST"])
def api_open_folder():
    if config.SRC is None:
        return jsonify({"ok": False, "error": "no folder selected"}), 400
    data = request.get_json(force=True)
    category = sanitize_name(data.get("category", ""))
    path = os.path.join(config.SORTED_DIR, category)
    os.makedirs(path, exist_ok=True)
    try:
        os.startfile(path)  # only meaningful when opened from the host machine
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.route("/api/sync", methods=["POST"])
def api_sync():
    if config.SRC is None:
        return jsonify({"ok": True, "changed": False})
    with state_lock:
        progress = load_progress()
        changed = False
        for fname, cat in list(progress.items()):
            if not os.path.exists(os.path.join(config.SORTED_DIR, cat, fname)):
                del progress[fname]
                changed = True
        if changed:
            save_progress(progress)
    return jsonify({"ok": True, "changed": changed})


@app.route("/api/clear_all", methods=["POST"])
def api_clear_all():
    if request.remote_addr not in LOCAL_ADDRESSES:
        return jsonify({"ok": False, "error": "Clear All can only be run from the host machine"}), 403
    if config.SRC is None:
        return jsonify({"ok": False, "error": "no folder selected"}), 400
    with state_lock:
        if os.path.exists(config.SORTED_DIR):
            for entry in os.listdir(config.SORTED_DIR):
                full = os.path.join(config.SORTED_DIR, entry)
                if os.path.isdir(full):
                    shutil.rmtree(full, ignore_errors=True)
                elif entry != "manual_progress.json":
                    try:
                        os.remove(full)
                    except Exception:
                        pass
        save_progress({})
        save_skipped(set())
        save_log({})
        room = load_room()
        room["last_assigned"] = {}
        save_room(room)
    return jsonify({"ok": True})


@app.route("/api/next_person_number")
def api_next_person_number():
    if config.SRC is None:
        return jsonify({"n": 1})
    progress = load_progress()
    return jsonify({"n": next_new_person_number(progress)})


@app.route("/api/join", methods=["POST"])
def api_join():
    # Assigns (or re-fetches) a player/section number for this browser.
    # Only the host machine may set the room size; every other device just
    # gets auto-assigned the next free slot -- no manual picking.
    if config.SRC is None:
        # no folder picked yet -- the background sync loop calls this
        # unconditionally from boot, before the pick-folder gate resolves,
        # so this has to be a harmless no-op rather than touch ROOM_FILE
        # (which is still None at this point)
        return jsonify({"room_full": False, "section": 1, "sections": 1,
                         "is_host": request.remote_addr in LOCAL_ADDRESSES, "no_folder": True})
    data = request.get_json(force=True)
    client_id = str(data.get("client_id") or "")[:64]
    requested_sections = data.get("requested_sections")
    is_actual_host = request.remote_addr in LOCAL_ADDRESSES

    with state_lock:
        room = load_room()

        if requested_sections is not None:
            # the setup/room-size controls are only shown to isHost on the
            # client already; IP-based host detection is fragile across
            # network setups (VPNs, changed DHCP leases, etc.) and blocking
            # on it here just risked locking the real host out of their own
            # controls, so it's not double-enforced server-side
            try:
                n = max(1, min(16, int(requested_sections)))
                room["sections"] = n
            except (TypeError, ValueError):
                pass

        if client_id:
            # every client re-joins every 3s, which doubles as a heartbeat
            room["last_seen"][client_id] = time.time()
        sections = room["sections"]
        assigned = room["assignments"].get(client_id)

        if assigned is None or assigned > sections:
            used = {v for k, v in room["assignments"].items() if k != client_id}
            candidate = next((i for i in range(1, sections + 1) if i not in used), None)
            if candidate is None:
                # genuinely no free slot left -- say so, don't silently
                # double someone up (that was the old bug: sharing a slot
                # via modulo always landed everyone on slot 1 when
                # sections==1, since anything % 1 is 0)
                save_room(room)
                return jsonify({
                    "room_full": True,
                    "sections": sections,
                    "is_host": is_actual_host,
                })
            room["assignments"][client_id] = candidate
            assigned = candidate

        save_room(room)

    return jsonify({
        "room_full": False,
        "section": assigned,
        "sections": room["sections"],
        "is_host": is_actual_host,
    })


@app.route("/api/kick", methods=["POST"])
def api_kick():
    # frees up a section by removing whoever's assigned to it -- they get
    # auto-reassigned to a new slot (or told the room's full) next time
    # their browser's background sync re-confirms its assignment, no
    # action needed on their end. The Kick button only renders for isHost
    # client-side; not double-enforced here via IP for the same reason
    # room-size changes aren't -- that check is fragile across network
    # setups and risks locking the real host out.
    if config.SRC is None:
        return jsonify({"ok": False, "error": "no folder selected"}), 400
    data = request.get_json(force=True)
    try:
        section = int(data.get("section"))
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "invalid section"}), 400
    with state_lock:
        room = load_room()
        to_remove = [cid for cid, sec in room["assignments"].items() if sec == section]
        for cid in to_remove:
            del room["assignments"][cid]
            room["last_seen"].pop(cid, None)
        save_room(room)
    return jsonify({"ok": True, "kicked": len(to_remove)})


@app.route("/api/sections_progress")
def api_sections_progress():
    if config.SRC is None:
        return jsonify({"sections": [], "grand_total": 0, "grand_reviewed": 0})
    try:
        sections = max(1, min(16, int(request.args.get("sections", 1))))
    except (TypeError, ValueError):
        sections = 1
    with state_lock:
        files = list_files()
        progress = load_progress()
        skipped = load_skipped()
        room = load_room()
        now = time.time()
        seen_by_section = {}
        for cid, sec in room["assignments"].items():
            t = room["last_seen"].get(cid)
            if t and t > seen_by_section.get(sec, 0):
                seen_by_section[sec] = t
        result = []
        for sec in range(1, sections + 1):
            my_files = partition_slice(files, sec, sections)
            total = len(my_files)
            reviewed = sum(1 for f in my_files if f in progress)
            queue, helping = work_queue(files, progress, sec, sections)
            idx, _ = first_undecided(queue, progress, skipped)
            current = queue[idx] if idx < len(queue) else None
            seen = seen_by_section.get(sec)
            result.append({
                "section": sec, "total": total, "reviewed": reviewed, "current": current,
                "helping": helping,
                "online": bool(seen and now - seen < ONLINE_SECONDS),
                "seen_ago": round(now - seen) if seen else None,
            })
    return jsonify({
        "sections": result,
        "grand_total": len(files),
        "grand_reviewed": len(progress),
    })


# ======================================================================
# Re-file a single photo (used by the duplicates view)
# ======================================================================
@app.route("/api/reassign", methods=["POST"])
def api_reassign():
    if config.SRC is None:
        return jsonify({"ok": False, "error": "no folder selected"}), 400
    data = request.get_json(force=True)
    fname = os.path.basename(str(data.get("file") or ""))
    category = sanitize_name(data.get("category", ""))
    section, _ = get_partition(data)
    if not fname or not category or not os.path.exists(os.path.join(config.SRC, fname)):
        return jsonify({"ok": False, "error": "missing file or category"}), 400
    with state_lock:
        try:
            _do_assign(fname, category, section)
        except Exception as e:
            return jsonify({"ok": False, "error": str(e)}), 500
    return jsonify({"ok": True})


# ======================================================================
# Export: CSV, per-category zip, stats
# ======================================================================
def _folder_label():
    return os.path.basename(config.SRC.rstrip("\\/")) or "photos"


@app.route("/api/export.csv")
def api_export_csv():
    if config.SRC is None:
        return "no folder selected", 400
    with state_lock:
        progress = load_progress()
        log = load_log()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["filename", "category", "player", "filed_at"])
    for fname in sorted(progress):
        entry = log.get(fname) or {}
        at = entry.get("at")
        w.writerow([
            fname, progress[fname], entry.get("by") or "",
            datetime.fromtimestamp(at).strftime("%Y-%m-%d %H:%M:%S") if at else "",
        ])
    resp = Response("﻿" + buf.getvalue(), mimetype="text/csv")  # BOM so Excel reads Thai/UTF-8
    resp.headers["Content-Disposition"] = f'attachment; filename="{_folder_label()}_sorted.csv"'
    return resp


@app.route("/api/export_zip/<path:category>")
def api_export_zip(category):
    if config.SRC is None:
        return "no folder selected", 400
    category = sanitize_name(category)
    cat_dir = os.path.join(config.SORTED_DIR, category)
    if not category or not os.path.isdir(cat_dir):
        return "no such category", 404
    # built on disk, not in memory: a category of full-size event photos can
    # easily be gigabytes. Stored, not deflated -- JPEGs don't compress.
    tmp = tempfile.TemporaryFile()
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED, allowZip64=True) as z:
        for entry in sorted(os.listdir(cat_dir)):
            full = os.path.join(cat_dir, entry)
            if os.path.isfile(full):
                z.write(full, arcname=f"{category}/{entry}")
    tmp.seek(0)
    return send_file(tmp, mimetype="application/zip", as_attachment=True,
                     download_name=f"{_folder_label()}_{category}.zip")


@app.route("/api/stats")
def api_stats():
    if config.SRC is None:
        return jsonify({"categories": [], "players": [], "total": 0, "reviewed": 0})
    with state_lock:
        files = list_files()
        progress = load_progress()
        log = load_log()
        skipped = load_skipped()
    cats, counts = existing_categories(progress)
    players = {}
    times = []
    for fname in progress:
        entry = log.get(fname) or {}
        by = entry.get("by") or 0
        players[by] = players.get(by, 0) + 1
        if entry.get("at"):
            times.append(entry["at"])
    per_hour = None
    if len(times) >= 2 and max(times) - min(times) >= 300:  # too noisy before ~5 min of sorting
        per_hour = round(len(times) / ((max(times) - min(times)) / 3600))
    return jsonify({
        "total": len(files),
        "reviewed": len(progress),
        "skipped": len(skipped),
        "per_hour": per_hour,
        "categories": [{"name": c, "count": counts.get(c, 0)} for c in cats],
        "players": [{"section": k, "count": v} for k, v in sorted(players.items())],
    })


# ======================================================================
# Duplicates: same photo in 2+ category folders, and look-alike shots
# ======================================================================
def _scan_multi():
    found = {}
    if os.path.isdir(config.SORTED_DIR):
        for cat in os.listdir(config.SORTED_DIR):
            d = os.path.join(config.SORTED_DIR, cat)
            if not os.path.isdir(d):
                continue
            for f in os.listdir(d):
                if f.lower().endswith((".jpg", ".jpeg", ".png")):
                    found.setdefault(f, []).append(cat)
    progress = load_progress()
    return [{"file": f, "folders": sorted(cats), "recorded": progress.get(f)}
            for f, cats in sorted(found.items()) if len(cats) > 1]


@app.route("/api/duplicates/multi")
def api_duplicates_multi():
    if config.SRC is None:
        return jsonify({"items": []})
    with state_lock:
        return jsonify({"items": _scan_multi()})


@app.route("/api/duplicates/fix_multi", methods=["POST"])
def api_duplicates_fix_multi():
    # keeps the copy in the category progress says it belongs to and removes
    # the strays. Only ever touches copies in sorted/ -- originals are safe.
    if config.SRC is None:
        return jsonify({"ok": False, "error": "no folder selected"}), 400
    data = request.get_json(force=True) or {}
    only = data.get("file")
    removed = 0
    with state_lock:
        for item in _scan_multi():
            if only and item["file"] != only:
                continue
            keep = item["recorded"]
            if keep not in item["folders"]:
                continue  # no record of where it belongs -- leave it for a human
            for cat in item["folders"]:
                if cat != keep:
                    try:
                        os.remove(os.path.join(config.SORTED_DIR, cat, item["file"]))
                        removed += 1
                    except OSError:
                        pass
    return jsonify({"ok": True, "removed": removed})


# the look-alike scan hashes every photo once (cached after), which can take
# a while on a big event -- run it in the background and let the UI poll
_lookalike = {"running": False, "done": 0, "total": 0, "groups": None, "error": None}


def _run_lookalike(src):
    try:
        files = list_files()
        _lookalike.update(total=len(files), done=0)
        cache = load_hashes()
        hashes = {}
        for i, f in enumerate(files):
            if config.SRC != src:
                return  # folder changed underneath us
            path = os.path.join(src, f)
            try:
                st = os.stat(path)
                hit = cache.get(f)
                if hit and hit[0] == st.st_mtime and hit[1] == st.st_size:
                    hashes[f] = int(hit[2], 16)
                else:
                    h = dhash(path)
                    hashes[f] = h
                    cache[f] = [st.st_mtime, st.st_size, format(h, "016x")]
            except Exception:
                pass
            _lookalike["done"] = i + 1
        save_hashes(cache)
        progress = load_progress()
        groups = group_lookalikes(files, hashes)
        _lookalike["groups"] = [[{"file": f, "category": progress.get(f)} for f in g] for g in groups]
    except Exception as e:
        _lookalike["error"] = str(e)
    finally:
        _lookalike["running"] = False


@app.route("/api/lookalike/start", methods=["POST"])
def api_lookalike_start():
    if config.SRC is None:
        return jsonify({"ok": False, "error": "no folder selected"}), 400
    if not _lookalike["running"]:
        _lookalike.update(running=True, done=0, total=0, groups=None, error=None)
        threading.Thread(target=_run_lookalike, args=(config.SRC,), daemon=True).start()
    return jsonify({"ok": True})


@app.route("/api/lookalike")
def api_lookalike_status():
    status = dict(_lookalike)
    groups = status.get("groups")
    if groups and config.SRC is not None:
        # refresh categories so re-filing from the view shows up immediately
        progress = load_progress()
        status["groups"] = [[{"file": i["file"], "category": progress.get(i["file"])} for i in g]
                            for g in groups]
    return jsonify(status)
