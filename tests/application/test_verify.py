"""The use case verify: a certificate checked against a race, possibly under an assumption about one sync.

Expected answers come from SPEC.md sections 5.4, 6.1, 7 and 8. The race of the last example of section 7 is
written out below; the range of its sync is not given there, and `--assume` replaces it anyway.
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from finishproof.application.assumption import Assumption
from finishproof.application.audit import audit
from finishproof.application.verify import VerifyReport, verify
from finishproof.domain.certificate import ConflictCertificate, ProvenCertificate
from finishproof.domain.model import Interval, Race, UnknownSyncError, Verdict
from finishproof.domain.verifier import Reason

from ..domain.races import clock, observation, photo_finish, race, sync


def late_right_clock() -> Race:
    """Section 7: C(left) in [0, 0], C(right) in [-6, -3], A at 10000 and B at 10007 with errors 1.

    gap = 7 + C(right) - C(left) + (error of B - error of A). With s1 at [-k, k], C(right) >= -k, so a
    scenario needs k >= 3 and the gap is [5 - min(k, 6), 6]: A is proven up to k = 4 and not at k = 5.
    """
    return race(
        [clock("left", 0, 0), clock("right", -6, -3)],
        [observation("o1", "A", "left", 10000, 1), observation("o2", "B", "right", 10007, 1)],
        [sync("s1", "left", "right", -100, 100)],
    )


def test_the_certificate_of_the_audit_is_verified_and_the_report_names_its_verdict() -> None:
    race_ = photo_finish(-2, 2)
    report = verify(race_, audit(race_).certificate)
    assert report == VerifyReport(verdict=Verdict.A_PROVEN, rejection=None, assumption=None)
    assert report.verified


def test_a_certificate_with_a_wrong_verdict_is_rejected_and_the_report_names_the_claimed_verdict() -> None:
    race_ = photo_finish(-2, 2)
    certificate = audit(race_).certificate
    assert isinstance(certificate, ProvenCertificate)
    report = verify(race_, replace(certificate, verdict=Verdict.A_OR_TIE))
    assert not report.verified
    assert report.verdict is Verdict.A_OR_TIE
    assert report.rejection is not None
    assert report.rejection.reason is Reason.R_VERDICT


def test_a_valid_certificate_of_inconsistency_is_verified() -> None:
    race_ = photo_finish(10, 12)
    certificate = audit(race_).certificate
    assert isinstance(certificate, ConflictCertificate)
    report = verify(race_, certificate)
    assert report.verified
    assert report.verdict is Verdict.INCONSISTENT


def test_a_certificate_for_k_2_is_verified_against_the_race_with_k_4_only_under_the_assumption_k_2() -> None:
    certificate = audit(photo_finish(-2, 2)).certificate
    assumed = verify(photo_finish(-4, 4), certificate, Assumption("s1", 2))
    assert assumed.verified
    assert assumed.assumption == Assumption("s1", 2)
    plain = verify(photo_finish(-4, 4), certificate)
    assert plain.rejection is not None
    assert plain.rejection.reason is Reason.R_CHAIN_WEIGHT


@pytest.mark.parametrize(
    ("k", "verdict", "gap"),
    [
        pytest.param(3, Verdict.A_PROVEN, Interval(2, 6), id="k=3"),
        pytest.param(4, Verdict.A_PROVEN, Interval(1, 6), id="k=4"),
        pytest.param(5, Verdict.A_OR_TIE, Interval(0, 6), id="k=5"),
    ],
)
def test_the_certificates_of_section_7_are_verified_against_the_original_race_under_their_assumption(
    k: int, verdict: Verdict, gap: Interval
) -> None:
    report = audit(late_right_clock(), Assumption("s1", k))
    assert (report.verdict, report.gap) == (verdict, gap)
    assert verify(late_right_clock(), report.certificate, Assumption("s1", k)).verified
    assert not verify(late_right_clock(), report.certificate, Assumption("s1", k + 1)).verified


def test_the_conflict_below_the_smallest_consistent_k_of_section_7_is_verified_under_its_assumption() -> None:
    report = audit(late_right_clock(), Assumption("s1", 2))
    assert report.verdict is Verdict.INCONSISTENT
    assert verify(late_right_clock(), report.certificate, Assumption("s1", 2)).verified
    rejected = verify(late_right_clock(), report.certificate, Assumption("s1", 3)).rejection
    assert rejected is not None
    assert rejected.reason is Reason.R_CYCLE_WEIGHT


def test_an_assumption_about_a_sync_that_the_race_does_not_have_is_an_unknown_sync() -> None:
    race_ = photo_finish(-2, 2)
    with pytest.raises(UnknownSyncError) as raised:
        verify(race_, audit(race_).certificate, Assumption("s2", 2))
    assert raised.value.sync_id == "s2"
