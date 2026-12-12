"""EpisodeRule: the one "blocked" rule the panel (BlockedEpisodes) and the inbox follower's block feed share."""
from agent_panel.episodes import BEGAN, ENDED, FORGET_AFTER, RESUMED, EpisodeRule


def test_first_block_begins_and_the_same_updated_at_is_the_same_episode():
    r = EpisodeRule()
    assert r.see("a", True, "t1") == BEGAN
    assert r.see("a", True, "t1") is None
    assert r.known == {"a": "t1"}


def test_a_new_updated_at_is_a_new_episode_even_with_no_read_between():
    r = EpisodeRule()
    r.see("a", True, "t1")
    assert r.see("a", True, "t2") == BEGAN


def test_a_read_showing_it_unblocked_ends_the_episode():
    r = EpisodeRule()
    r.see("a", True, "t1")
    assert r.see("a", False) == ENDED
    assert "a" not in r.known
    assert r.see("a", True, "t1") == BEGAN  # the same stamp after a real unblock is reported again


def test_unblocked_without_an_episode_is_nothing():
    r = EpisodeRule()
    assert r.see("a", False) is None


def test_a_gap_then_the_same_episode_resumes():
    r = EpisodeRule()
    r.see("a", True, "t1")
    assert r.see("a", False, read=False) is None  # no Rex read for it
    assert r.see("a", True, "t1") == RESUMED
    assert r.see("a", True, "t1") is None


def test_a_gap_then_another_episode_begins():
    r = EpisodeRule()
    r.see("a", True, "t1")
    r.see("a", False, read=False)
    assert r.see("a", True, "t2") == BEGAN


def test_a_gap_then_a_read_unblocked_forgets_the_resume():
    r = EpisodeRule()
    r.see("a", True, "t1")
    r.see("a", False, read=False)
    r.see("a", False)
    assert r.see("a", True, "t1") == BEGAN


def test_a_ship_missing_from_reads_keeps_its_episode_until_forget_after():
    r = EpisodeRule()
    r.see("a", True, "t1")
    for _ in range(FORGET_AFTER - 1):
        assert r.forget(set()) == set()
    assert r.see("a", True, "t1") is None  # back with the same stamp: the same episode, not reported again
    r.forget({"a"})
    for _ in range(FORGET_AFTER - 1):
        r.forget(set())
    assert r.forget(set()) == {"a"}
    assert "a" not in r.known


def test_a_landed_ship_is_forgotten_at_once():
    r = EpisodeRule()
    r.see("a", True, "t1")
    assert r.forget(set(), landed=("a",)) == {"a"}


def test_preloaded_known_is_the_same_episode():
    r = EpisodeRule()
    r.known["a"] = "t1"  # the feed's marker, from before a restart
    assert r.see("a", True, "t1") is None
    assert r.see("a", True, "t2") == BEGAN


def test_no_updated_at_counts_once_per_block():
    r = EpisodeRule()
    assert r.see("a", True, None) == BEGAN
    assert r.see("a", True, None) is None
    r.see("a", False)
    assert r.see("a", True, None) == BEGAN


def test_drop_makes_the_next_read_new_again():
    r = EpisodeRule()
    r.see("a", True, "t1")
    r.drop("a")
    assert r.see("a", True, "t1") == BEGAN
