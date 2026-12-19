import pytest

from app.assistant.dub_fit import final_mix, placement, plan


@pytest.mark.parametrize("duration,available,speed,length,status", [
    (0.4, 2, 1, 1, "fits"),
    (1, 1, 1, 1, "fits"),
    (1.15, 2, 1.15, 1, "sped up"),
    (1.25, 2, 1.25, 1, "sped up"),
    (1.4, 2, 1, 1.4, "fits"),
    (1.5, 1.2, 1.25, 1.2, "sped up"),
    (1.51, 1.2, 1.25, 1.2, "too long"),
    (1, 0.7, 1.25, 0.7, "too long"),
])
def test_ratio(duration, available, speed, length, status):
    fit = plan(duration, 1, available)
    assert fit.speed == pytest.approx(speed)
    assert (fit.length, fit.status) == (length, status)


def test_filters():
    assert "atempo" not in placement(1, 0, 1, 1)
    assert "atempo=1.250000000,apad,atrim=end_sample=24000,adelay=12000S:all=1" in placement(2, .25, 1.25, .5)
    mix = final_mix("[d1][d2]", 2, 3)
    assert "normalize=0,loudnorm=" in mix and "apad,atrim=end_sample=144000" in mix
