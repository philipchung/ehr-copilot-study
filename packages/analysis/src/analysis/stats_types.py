"""Result types shared by the statistics modules.

`stats.py` re-exports the estimators in `stats_agreement.py`, `stats_tests.py`
and `stats_resampling.py`. Those modules therefore cannot import from
`stats.py`, because that would close an import cycle. They import the shared
result type from here instead, so one `Estimate` class serves every module and
`isinstance` and equality hold across them.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, TypeAlias

import numpy as np
import pandas as pd

#: A column of ratings, as these estimators actually accept it.
#:
#: Every one of them calls `np.asarray` on what it is given, so a numpy array or a
#: pandas Series is as valid as a list. Neither is a `Sequence` subtype, though, so
#: annotating the parameters as `Sequence` made a type checker reject the real call
#: sites -- which pass a DataFrame column or a matrix slice almost every time.
Ratings: TypeAlias = Sequence[Any] | np.ndarray | pd.Series


@dataclass(frozen=True)
class Estimate:
    """A point estimate with a two-sided confidence interval.

    `n` is the number of units the estimate rests on. For a clustered bootstrap
    that is the number of clusters, not the number of rows.
    """

    estimate: float
    ci_low: float
    ci_high: float
    n: int

    def as_dict(self) -> dict[str, float | int]:
        return {
            "estimate": self.estimate,
            "ci_low": self.ci_low,
            "ci_high": self.ci_high,
            "n": self.n,
        }
