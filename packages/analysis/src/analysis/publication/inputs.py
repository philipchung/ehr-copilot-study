"""In-memory inputs for the Nature Medicine renderers."""

from dataclasses import dataclass

import pandas as pd


@dataclass
class FigureInputs:
    panels: dict[str, pd.DataFrame]
    strata: pd.DataFrame
    timing_pairs: pd.DataFrame
    simulation: dict
    allocation: dict
    synthetic: bool = False

    def panel_set(self, stem, letters):
        return {letter: self.panels[f"{stem}_{letter}"] for letter in letters}
