from app.assistant import take_score as ts


def doubts(**k):
    return ts.doubts(**{"cosine": 0.7, "hz": 110, "voice_hz": 109, "match": 0.95, "off_end": 0.1, "tempo": 1.0, "syllables": 12, "rough": 0} | k)


def test_a_good_take_has_no_doubts_and_each_side_is_seen_alone():
    assert ts.total(doubts()) == 0 and not ts.doubtful(doubts())
    for bad in ({"cosine": 0.45}, {"hz": 165}, {"match": 0.5}, {"off_end": 0.8}, {"tempo": 1.15}, {"rough": 1}):
        assert ts.doubtful(doubts(**bad)), bad
    assert doubts(hz=80)["pitch"] < doubts(hz=149)["pitch"]  # the same distance down and up
    assert doubts(match=0.3, syllables=2)["words"] < doubts(match=0.3)["words"]
    assert "voice" not in doubts(cosine=None) and "pitch" not in doubts(hz=None) and "words" not in doubts(match=None)


def test_one_fault_is_never_exchanged_for_another():
    unclear = doubts(match=0.4)
    assert ts.better(doubts(match=0.85), unclear)
    assert not ts.better(doubts(match=0.95, cosine=0.45), unclear)  # clear words, another person
    assert not ts.better(doubts(match=0.95, off_end=0.8), unclear)  # clear words, too late
    assert not ts.better(doubts(match=0.42), unclear)  # no real difference: the take that was there stays
