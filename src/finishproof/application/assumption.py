"""The assumption of `--assume ID=K` (SPEC.md section 8): what if the two clocks of one sync agreed within
K ms."""

from __future__ import annotations

from dataclasses import dataclass
from typing import final

from finishproof.domain.model import LARGEST_K, Race, require_exact


def require_k(k: int) -> None:
    """Assumptions and threshold evidence use the same closed range of integer limits."""
    require_exact(k, int, "the limit of a sync")
    if not 0 <= k <= LARGEST_K:
        raise ValueError(f"the limit of a sync must be in [0, {LARGEST_K}]")


@final
@dataclass(frozen=True, slots=True)
class Assumption:
    """The range of the sync `sync` is taken to be [-k, k], whatever the race file says."""

    sync: str
    k: int

    def __post_init__(self) -> None:
        require_exact(self.sync, str, "the id of a sync")
        require_k(self.k)

    def apply(self, race: Race) -> Race:
        """The race under the assumption; UnknownSyncError if the race has no such sync."""
        return race.with_sync_limit(self.sync, self.k)


def assumed(race: Race, assumption: Assumption | None) -> Race:
    require_exact(race, Race, "the race")
    if assumption is None:
        return race
    require_exact(assumption, Assumption, "the assumption")
    return assumption.apply(race)
