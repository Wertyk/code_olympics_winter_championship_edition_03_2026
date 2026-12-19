"""The assumption of `--assume ID=K` (SPEC.md section 8): what if the two clocks of one sync agreed within
K ms."""

from __future__ import annotations

from dataclasses import dataclass

from finishproof.domain.model import Race


@dataclass(frozen=True, slots=True)
class Assumption:
    """The range of the sync `sync` is taken to be [-k, k], whatever the race file says."""

    sync: str
    k: int

    def apply(self, race: Race) -> Race:
        """The race under the assumption; UnknownSyncError if the race has no such sync."""
        return race.with_sync_limit(self.sync, self.k)


def assumed(race: Race, assumption: Assumption | None) -> Race:
    return race if assumption is None else assumption.apply(race)
