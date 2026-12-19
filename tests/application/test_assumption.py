"""The assumption of `--assume ID=K` (SPEC.md section 8): K is an integer from 0 to 2 000 000 000 000.

The same check holds for every k that a threshold search answers (section 7), see test_threshold.py.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from finishproof.application.assumption import Assumption

K = 2_000_000_000_000


class Unequal(int):
    """An integer for which `!=` always answers False."""

    def __ne__(self, other: object) -> bool:
        return False

    __hash__ = int.__hash__


@pytest.mark.parametrize("k", [0, 1, 4, K - 1, K])
def test_an_assumption_takes_any_k_from_0_to_2_000_000_000_000(k: int) -> None:
    assert Assumption("s1", k).k == k


@pytest.mark.parametrize(
    "k",
    [
        pytest.param(True, id="True"),
        pytest.param(False, id="False"),
        pytest.param(0.5, id="0.5"),
        pytest.param(2.0, id="2.0"),
        pytest.param(Decimal(2), id="Decimal"),
        pytest.param(Unequal(2), id="int subclass"),
        pytest.param("2", id="text"),
        pytest.param(None, id="None"),
    ],
)
def test_an_assumption_refuses_a_k_that_is_not_an_integer_with_a_type_error(k: object) -> None:
    with pytest.raises(TypeError):
        Assumption("s1", k)  # type: ignore[arg-type]


@pytest.mark.parametrize("k", [-1, K + 1, pytest.param(10**5000, id="5001 digits")])
def test_an_assumption_refuses_a_k_outside_0_to_2_000_000_000_000_with_a_value_error(k: int) -> None:
    with pytest.raises(ValueError):
        Assumption("s1", k)


class Renamed(str):
    """A string of a derived type."""


@pytest.mark.parametrize(
    "sync", [Renamed("s1"), b"s1", 1, None], ids=["str subclass", "bytes", "int", "None"]
)
def test_an_assumption_takes_only_a_string_as_the_sync(sync: object) -> None:
    with pytest.raises(TypeError):
        Assumption(sync, 2)  # type: ignore[arg-type]


def test_an_assumption_is_marked_final() -> None:
    assert getattr(Assumption, "__final__", False) is True
