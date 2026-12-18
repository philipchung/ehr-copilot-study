"""Random streams for the v5 analyses. Restart the stream for each stratum."""

from dataclasses import dataclass

import numpy as np

BOOTSTRAPS = 10_000


@dataclass(frozen=True)
class Design:
    seed: int
    unit: str
    order: str
    draws: int | None = BOOTSTRAPS

    def rng(self):
        return np.random.default_rng(self.seed)


UTILITY = Design(20261018, "clinician within stratum", "author ID")
PLAN = Design(20261019, "clinician, multinomial weights", "author ID")
AGREEMENT = Design(20261103, "case including all paired items", "case ID")
REVIEWER = Design(11, "case with both assessments", "case ID")
ASA = Design(20260604, "case", "archived ASA case order")
# Use one generator for both stages, without restarting it between stages.
ALLOCATION = Design(20260604, "subset then assignment", "accrual then username", None)
SUBSET_DRAWS = 20_000
ASSIGNMENT_DRAWS = 2_000
JITTER = Design(20261031, "display only", "plot order", None)
