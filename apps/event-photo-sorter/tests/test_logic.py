"""Pure logic: splitting photos between players and auto-balance."""
import pytest

from sorter.logic import partition_slice, work_queue, group_lookalikes, sanitize_name, first_undecided


@pytest.mark.parametrize("n", [0, 1, 5, 12, 13, 100])
@pytest.mark.parametrize("sections", [1, 2, 3, 7, 16])
def test_partition_covers_everything_once(n, sections):
    files = [f"f{i:03d}" for i in range(n)]
    slices = [partition_slice(files, s, sections) for s in range(1, sections + 1)]
    flat = [f for sl in slices for f in sl]
    assert flat == files  # every photo, exactly once, in order
    sizes = [len(sl) for sl in slices]
    assert max(sizes) - min(sizes) <= 1  # fair split


def _queues(files, progress, sections):
    return {s: work_queue(files, progress, s, sections) for s in range(1, sections + 1)}


def test_work_queue_is_own_section_while_unfinished():
    files = [f"f{i:02d}" for i in range(30)]
    for s, (queue, helping) in _queues(files, {}, 3).items():
        assert helping is None
        assert queue == partition_slice(files, s, 3)


def test_finished_player_helps_busiest_without_overlap():
    files = [f"f{i:02d}" for i in range(30)]
    # player 1 is done, player 3 has done a little, player 2 nothing
    progress = {f: "x" for f in partition_slice(files, 1, 3)}
    progress.update({f: "x" for f in partition_slice(files, 3, 3)[:4]})
    q = _queues(files, progress, 3)
    helper_queue, helping = q[1]
    assert helping == 2  # player 2 has the most left
    owner_next = [f for f in q[2][0] if f not in progress][0]
    helper_next = [f for f in helper_queue if f not in progress][0]
    assert owner_next != helper_next  # they don't land on the same photo
    assert set(helper_queue) <= set(partition_slice(files, 2, 3))


def test_two_finished_players_split_between_two_busy_sections():
    files = [f"f{i:02d}" for i in range(40)]
    progress = {f: "x" for s in (1, 2) for f in partition_slice(files, s, 4)}
    q = _queues(files, progress, 4)
    assert {q[1][1], q[2][1]} == {3, 4}  # one helper each, not both on the same one


def test_nobody_helps_when_only_one_photo_left():
    files = [f"f{i}" for i in range(4)]
    progress = {"f0": "x", "f1": "x", "f2": "x"}  # p1 done, p2 has 1 left
    queue, helping = work_queue(files, progress, 1, 2)
    assert helping is None


def test_solo_never_balances():
    files = ["a", "b"]
    assert work_queue(files, {"a": "x", "b": "x"}, 1, 1) == (files, None)


def test_first_undecided_returns_skipped_only_at_the_end():
    files = ["a", "b", "c"]
    assert first_undecided(files, {}, {"a"}) == (1, False)
    assert first_undecided(files, {"b": "x", "c": "x"}, {"a"}) == (0, True)
    assert first_undecided(files, {"a": 1, "b": 1, "c": 1}) == (3, False)


def test_sanitize_name_strips_path_characters():
    assert sanitize_name('  ../evil:name?  ') == "..evilname"
    assert "/" not in sanitize_name("a/b\\c")


def test_lookalikes_groups_close_neighbours_only():
    names = ["a", "b", "c", "d"]
    hashes = {"a": 0b1111, "b": 0b1110, "c": 0xFFFF_0000_0000, "d": 0xFFFF_0000_0001}
    groups = sorted(sorted(g) for g in group_lookalikes(names, hashes, threshold=2))
    assert groups == [["a", "b"], ["c", "d"]]
