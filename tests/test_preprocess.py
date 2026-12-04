import pytest

from pyromof.preprocessing_functions.preprocess import matches_scenario


@pytest.mark.parametrize(
    ("scenario_to_check", "expected"),
    [
        ("PyORC", True),
        ("PyORC, PyCHP", True),
        ("PyORC_1", False),
        ("all", True),
    ],
)
def test_matches_scenario(scenario_to_check, expected):
    assert matches_scenario(scenario_to_check, "PyORC") is expected
