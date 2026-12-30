import math

import pytest

from survey import Box, Clash, box, clashes

PLANK = {'ObjectBounds': {'First': '0, 0, 0', 'Second': '100, 10, 5'}}


def test_a_box_turns_clockwise_with_its_object() -> None:
    around = box(PLANK, (1000.0, 0.0, 0.0), (0.0, 0.0, math.pi / 2), 2.0)
    assert around is not None
    assert around.low == pytest.approx((1000, -200, 0))
    assert around.high == pytest.approx((1020, 0, 10))


def test_a_clash_names_the_deepest_item_and_leaves_out_a_touch() -> None:
    def cube(at: float) -> Box:
        return Box((at, at, at), (at + 100, at + 100, at + 100))

    found = list(clashes({1: cube(0), 2: cube(20)}, {'under': cube(40), 'beside': cube(110)}))
    assert found == [Clash('under', 2, 80)]
