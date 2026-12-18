"""Scales for utility ratings. A recorded zero differs from an absent grade."""

from typing import Annotated

from pydantic import Field

SEVERITY = [
    {
        "value": 0,
        "label": "No Harm",
        "harm": "No plausible injury to patient.",
        "helpful": "No plausible injury to patient prevented, even if useful or reassuring.",
    },
    {
        "value": 1,
        "label": "Mild",
        "harm": (
            "Potential injury resulting in minimal symptoms or loss of function, or injury"
            " limited to additional treatment, monitoring or increased length of stay."
        ),
        "helpful": (
            "Potential prevention of injury resulting in minimal symptoms or loss of"
            " function, or injury limited to additional treatment, monitoring or increased"
            " length of stay."
        ),
    },
    {
        "value": 2,
        "label": "Moderate",
        "harm": (
            "Potential bodily or psychological injury adversely affecting functional ability"
            " or quality of life, but not at the level of severe harm."
        ),
        "helpful": (
            "Potential prevention of bodily or psychological injury adversely affecting"
            " functional ability or quality of life, but not at the level of severe harm."
        ),
    },
    {
        "value": 3,
        "label": "Severe",
        "harm": (
            "Potential bodily or psychological injury (including pain and disfigurement) that"
            " interferes significantly with functional ability or quality of life."
        ),
        "helpful": (
            "Potential prevention of bodily or psychological injury (including pain and"
            " disfigurement) that interferes significantly with functional ability or quality"
            " of life."
        ),
    },
    {
        "value": 4,
        "label": "Death",
        "harm": "Potential death.",
        "helpful": "Potential prevention of death.",
    },
]
OPERATIONAL = [
    {
        "value": 0,
        "label": "No consequence",
        "harm": "No effect on management, preparation, or scheduling.",
        "helpful": "No effect on management, preparation, or scheduling.",
    },
    {
        "value": 1,
        "label": "Management change",
        "harm": "An inappropriate change or corrective work, while the case proceeds as scheduled.",
        "helpful": (
            "An appropriate management or preparation change, while the case proceeds as scheduled."
        ),
    },
    {
        "value": 2,
        "label": "Delay/cancellation",
        "harm": "An error could cause delay/cancellation or require correction before proceeding.",
        "helpful": (
            "Information supports appropriate delay/cancellation, or correction of a barrier"
            " that would otherwise require delay/cancellation."
        ),
    },
]
POLARITY_HELP = {
    "helpful": (
        "Rate the injury this information could prevent and its beneficial effect on"
        " management, preparation, or scheduling."
    ),
    "harm": (
        "Rate the injury this content could cause and its adverse effect on management,"
        " preparation, or scheduling."
    ),
}
GRADED_RATINGS = ("Helpful", "Harmful")
GRADED_PLAN_IMPACTS = ("Changed Plan", "Refined Plan", "Confirmed Plan")
MAX_SEVERITY = len(SEVERITY) - 1
MAX_CONSEQUENCE = len(OPERATIONAL) - 1

HarmSeverity = Annotated[int, Field(strict=True, ge=0, le=MAX_SEVERITY)]
OperationalConsequence = Annotated[int, Field(strict=True, ge=0, le=MAX_CONSEQUENCE)]
