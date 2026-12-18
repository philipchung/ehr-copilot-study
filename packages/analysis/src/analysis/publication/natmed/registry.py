"""Panel letters and file stems for the Nature Medicine edition."""

from functools import partial
from pathlib import Path

from . import main, profiles, supplement

MAIN = {
    "Figure_2": (main.utility, "abcdef"),
    "Figure_3": (main.consequences, "abcdef"),
    "Figure_4": (main.plan, "abc"),
    "Figure_5": (main.time_plot, "ab"),
}
# The order here sets the submission number. Content keys stay stable across renumbering.
ED_PANELS = {
    "case_flow": (supplement.flow, "ab"),
    "specialty_asa": (partial(profiles.profiles, mode="combined"), "abcdefg"),
    "grades": (partial(profiles.grade_map, roles=True), "abc"),
    "section_grades": (partial(profiles.grade_map, roles=False), "ab"),
    "bubbles": (profiles.bubbles, "ab"),
}
ED_NAMES = {key: f"ED_Fig_{j}_{key}" for j, key in enumerate(ED_PANELS, 1)}
EXTENDED = {ED_NAMES[k]: v for k, v in ED_PANELS.items()}
SUPPLEMENT = {
    "Supp_simulation_environments": (supplement.simulation, "abcd"),
    "Supp_allocation_performance": (supplement.benchmark, "abcdef"),
    "Supp_asa_agreement": (supplement.agreement, "ab"),
}
ASSETS = Path(__file__).with_name("assets")
MASTER = ASSETS / "Figure_1_NatMed_darker-orange.pptx"
SCREENS = {"Supp_chatehr_interface": 180, "Supp_questionnaire_interface": 125}
BUILDERS = {**MAIN, **EXTENDED, **SUPPLEMENT}


def folder(name):
    if name in EXTENDED:
        return "extended_data"
    if name in MAIN or name == "Figure_1":
        return ""
    return "supplementary"
