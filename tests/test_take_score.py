from app.assistant import take_score as ts


def doubts(**k):
    return ts.doubts(**{"cosine": 0.7, "hz": 110, "voice_hz": 109, "match": 0.95, "off_end": 0.1, "tempo": 1.0, "syllables": 12, "rough": 0} | k)


def test_a_good_take_has_no_doubts_and_each_side_is_seen_alone():
    assert ts.total(doubts()) == 0 and not ts.doubtful(doubts())
    for bad in ({"cosine": 0.45}, {"hz": 165}, {"match": 0.5}, {"off_end": 0.8}, {"tempo": 1.15}, {"rough": 1}):
        assert ts.doubtful(doubts(**bad)), bad
    assert doubts(hz=80)["pitch"] < doubts(hz=149)["pitch"]  # the same distance down and up
    # Four semitones up is noticed in every voice, four down in a high one. A deep voice may sink a little further.
    assert ts.doubtful(doubts(hz=138)) and ts.doubtful(doubts(voice_hz=260, hz=205)) and not ts.doubtful(doubts(hz=86)) and ts.doubtful(doubts(hz=77))
    assert doubts(match=0.3, syllables=2)["words"] < doubts(match=0.3)["words"]
    assert "voice" not in doubts(cosine=None) and "pitch" not in doubts(hz=None) and "words" not in doubts(match=None)


def test_one_fault_is_never_exchanged_for_another():
    unclear = doubts(match=0.4)
    assert ts.better(doubts(match=0.85), unclear)
    assert not ts.better(doubts(match=0.95, cosine=0.45), unclear)  # clear words, another person
    assert not ts.better(doubts(match=0.95, off_end=0.8), unclear)  # clear words, too late
    assert not ts.better(doubts(match=0.42), unclear)  # no real difference: the take that was there stays


def test_half_of_everything_wins_over_one_side_that_is_a_little_worse():
    # Measured in Episode 2 at 19:59: the first take sounded like another woman, the second one was only 4 semitones lower.
    stranger, lower = {"voice": 1.71, "words": 0.17, "end": 0.81}, {"voice": 0.44, "pitch": 0.78}
    assert ts.better(lower, stranger)
    assert not ts.better({"voice": 0.44, "pitch": 1.2}, stranger)  # the new fault is as easy to notice as the old one
    assert not ts.better(lower | {"sound": 1.0}, stranger)
