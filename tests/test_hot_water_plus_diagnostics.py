"""Issue #24: distinguish an absent end time from a reported zero."""

from custom_components.mystiebel.diagnostics import _hot_water_plus_values


def test_hot_water_plus_preserves_zero_beyond_first_twenty():
    values = {str(i): i for i in range(30)}
    values.update({"2394": 0, "2487": "0", "2488": 0, "65553": 123})
    assert _hot_water_plus_values(values) == {"2394": 0, "2487": "0", "2488": 0}


def test_missing_end_time_is_not_synthesized():
    assert _hot_water_plus_values({"2487": 1}) == {"2487": 1}
