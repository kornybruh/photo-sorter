"""
Pure logic: categories, the undecided-photo queue, and splitting the photo
list across multiple players ("partitions").
"""
import os

from . import config


def sanitize_name(name):
    invalid = '<>:"/\\|?*'
    return "".join(ch for ch in (name or "").strip() if ch not in invalid)


def existing_categories(progress):
    cats = []
    if os.path.exists(config.SORTED_DIR):
        cats = [d for d in os.listdir(config.SORTED_DIR)
                if os.path.isdir(os.path.join(config.SORTED_DIR, d))]
    counts = {}
    for c in progress.values():
        counts[c] = counts.get(c, 0) + 1
    cats = [c for c in cats if counts.get(c, 0) > 0]
    if config.TRASH_CATEGORY not in cats:
        cats.append(config.TRASH_CATEGORY)  # always shown, even empty

    def sort_key(name):
        if name == config.TRASH_CATEGORY:
            return (3, 0)  # always last
        if name.startswith("people_"):
            try:
                return (0, int(name.split("_")[1]))
            except (IndexError, ValueError):
                pass
        if name == "atmosphere":
            return (1, 0)
        return (2, name)
    return sorted(cats, key=sort_key), counts


def category_last_photo(progress, cat):
    last = None
    for fname, c in progress.items():
        if c == cat:
            last = fname
    return last


def next_new_person_number(progress):
    cats, _ = existing_categories(progress)
    nums = []
    for name in cats:
        if name.startswith("people_"):
            try:
                nums.append(int(name.split("_")[1]))
            except (IndexError, ValueError):
                pass
    return (max(nums) + 1) if nums else 1


def first_undecided(files, progress, skipped=None):
    skipped = skipped or set()
    for i, f in enumerate(files):
        if f not in progress and f not in skipped:
            return i, False
    for i, f in enumerate(files):
        if f not in progress:
            return i, True
    return len(files), False


def get_partition(args_source):
    try:
        sections = max(1, min(16, int(args_source.get("sections", 1))))
    except (TypeError, ValueError):
        sections = 1
    try:
        section = max(1, min(sections, int(args_source.get("section", 1))))
    except (TypeError, ValueError):
        section = 1
    return section, sections


def partition_slice(files, section, sections):
    n = len(files)
    if sections <= 1:
        return files
    base, rem = divmod(n, sections)
    start = 0
    for i in range(1, section):
        start += base + (1 if i <= rem else 0)
    length = base + (1 if section <= rem else 0)
    return files[start:start + length]


def undecided_in(slice_, progress):
    return [f for f in slice_ if f not in progress]


def work_queue(files, progress, section, sections):
    """The list of files this player should work through, and which section
    they're helping (None when working their own).

    Auto-balance: once your own section has nothing undecided left, you get
    handed part of whoever has the most left. Finished players are spread
    over the busiest sections round-robin; a section with h helpers has its
    remaining photos cut into h+1 chunks -- the owner keeps working from the
    front as usual, each helper starts at the front of their own chunk -- so
    nobody lands on the same photo until the very end. Fully deterministic
    from progress alone, so every endpoint agrees without extra state.
    """
    mine = partition_slice(files, section, sections)
    if sections <= 1:
        return mine, None
    left = {s: undecided_in(partition_slice(files, s, sections), progress)
            for s in range(1, sections + 1)}
    if left[section]:
        return mine, None
    finished = [s for s in range(1, sections + 1) if not left[s]]
    # need at least 2 left, or a helper would just collide with the owner
    donors = sorted((s for s in left if len(left[s]) >= 2),
                    key=lambda s: (-len(left[s]), s))
    if not donors:
        return mine, None
    helpers = {d: [] for d in donors}
    for i, s in enumerate(finished):
        helpers[donors[i % len(donors)]].append(s)
    for d, hs in helpers.items():
        if section in hs:
            rem = left[d]
            k = len(hs) + 1
            j = hs.index(section) + 1
            chunk = rem[len(rem) * j // k: len(rem) * (j + 1) // k] or rem[-1:]
            return chunk, d
    return mine, None


def group_lookalikes(names, hashes, threshold=6, window=4):
    """Group near-identical photos by perceptual-hash distance. Only compares
    each photo with the few before it in filename order (= shooting order
    for camera files), which is where bursts / re-takes live, and keeps it
    O(n) instead of comparing every pair."""
    parent = {n: n for n in names}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i, a in enumerate(names):
        ha = hashes.get(a)
        if ha is None:
            continue
        for b in names[max(0, i - window):i]:
            hb = hashes.get(b)
            if hb is not None and bin(ha ^ hb).count("1") <= threshold:
                parent[find(a)] = find(b)
    groups = {}
    for n in names:
        groups.setdefault(find(n), []).append(n)
    return [g for g in groups.values() if len(g) > 1]
