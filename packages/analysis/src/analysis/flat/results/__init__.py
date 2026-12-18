"""Clinical results from validated study records only."""

from . import (
    consequence_joint,
    error_types,
    grades_by_role,
    helpful_harmful_bubbles,
    plan_associations,
    plan_impact,
    section_grades,
    utility_strata,
)


def panels(study, *, strata=None):
    frames = {"Figure_2_d": error_types.classify(study)[0]}
    frames.update(utility_strata.panels(study, strata=strata))
    for producer in (
        section_grades,
        grades_by_role,
        consequence_joint,
        helpful_harmful_bubbles,
        plan_impact,
        plan_associations,
    ):
        frames.update(producer.panels(study))
    return frames
