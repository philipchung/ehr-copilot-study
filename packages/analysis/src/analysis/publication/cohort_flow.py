"""Draw the case flow figure."""

import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, Rectangle


def draw_data(counts, eligible, *, synthetic=False):
    assert counts["accrued"] == counts["selected"] + counts["not_selected"] == 252
    assert counts["selected"] - counts["selected_excluded"] == counts["selected_retained"] == 58
    assert (
        counts["not_selected"] - counts["nonselected_excluded"]
        == counts["nonselected_retained"]
        == 171
    )
    assert counts["included"] == counts["selected_retained"] + counts["nonselected_retained"] == 229
    assert counts["primary_section_responses"] == 15 * counts["included"]
    assert counts["matched_sections_per_role"] == 15 * counts["selected_retained"]
    assert eligible - counts["timing_outliers"] == counts["timing_retained"]
    if not synthetic:
        assert counts["timing_retained"] == 50
    plt.rcParams.update(
        {"font.family": "Arial", "font.size": 9.4, "svg.fonttype": "none", "pdf.fonttype": 42}
    )
    fig, ax = plt.subplots(figsize=(7, 7.8))
    fig.subplots_adjust(left=0, right=1, bottom=0, top=1)
    ax.set_xlim(0, 7)
    ax.set_ylim(0, 7.8)
    ax.axis("off")
    edge = "#3F454B"
    fill = "#FFFFFF"
    subtle = "#F0F2F3"
    boxes = {}

    def box(key, x, y, w, h, text, shade=False, fs=9.4, top_align=False):
        ax.add_patch(
            Rectangle(
                (x - w / 2, y - h / 2),
                w,
                h,
                facecolor=subtle if shade else fill,
                edgecolor=edge,
                linewidth=0.9,
                zorder=2,
            )
        )
        if top_align:
            for line_index, line in enumerate(text.splitlines()):
                ax.text(
                    x,
                    y + h / 2 - 0.28 - line_index * fs * 1.28 / 72,
                    line,
                    ha="center",
                    va="baseline",
                    fontsize=fs,
                    zorder=3,
                )
        else:
            ax.text(x, y, text, ha="center", va="center", fontsize=fs, linespacing=1.28, zorder=3)
        boxes[key] = dict(x=x, y=y, w=w, h=h)

    def arrow(points):
        if len(points) > 2:
            ax.plot(
                [p[0] for p in points[:-1]],
                [p[1] for p in points[:-1]],
                color=edge,
                lw=0.9,
                zorder=1,
            )
        ax.add_patch(
            FancyArrowPatch(
                points[-2],
                points[-1],
                arrowstyle="-|>",
                mutation_scale=9,
                lw=0.9,
                color=edge,
                zorder=1,
                shrinkA=0,
                shrinkB=0,
            )
        )

    def bracket(left, right, y, label):
        ax.plot(
            [left, left, right, right], [y - 0.07, y, y, y - 0.07], color=edge, lw=0.9, zorder=1
        )
        ax.text(
            (left + right) / 2,
            y + 0.06,
            label,
            ha="center",
            va="bottom",
            fontsize=9.8,
            fontweight="bold",
            zorder=3,
        )

    # Panel A shows prospective selection before exclusions.
    ax.text(
        0.18,
        7.55,
        "A  Case selection and exclusions",
        ha="left",
        va="center",
        fontsize=10.7,
        fontweight="bold",
    )
    box("accrued", 3.5, 7.05, 3.1, 0.42, f"{counts['accrued']} cases accrued", fs=10.2)
    box(
        "selected",
        1.5,
        6.10,
        2.5,
        0.70,
        f"{counts['selected']} subset cases\nprospectively selected\n"
        "(balanced across 8 specialties)",
    )
    box("remaining", 5.5, 6.10, 2.5, 0.70, f"{counts['not_selected']} cases outside the subset")
    arrow([(3.5, 6.84), (3.5, 6.66), (1.5, 6.66), (1.5, 6.45)])
    arrow([(3.5, 6.66), (5.5, 6.66), (5.5, 6.45)])

    box(
        "excluded_subset",
        2.98,
        5.36,
        0.92,
        0.38,
        f"{counts['selected_excluded']} excluded",
        shade=True,
    )
    box(
        "excluded_other",
        4.02,
        5.36,
        0.92,
        0.38,
        f"{counts['nonselected_excluded']} excluded",
        shade=True,
    )
    arrow([(1.5, 5.36), (2.52, 5.36)])
    arrow([(5.5, 5.36), (4.48, 5.36)])
    ax.text(
        3.5,
        4.98,
        "Protocol violations: postoperative information\nin AI chart review",
        ha="center",
        va="center",
        fontsize=8.8,
        fontstyle="italic",
        linespacing=1.2,
    )
    box(
        "retained_subset",
        1.5,
        4.45,
        2.5,
        0.50,
        f"{counts['selected_retained']} subset cases retained",
        fs=10,
    )
    box(
        "retained_other",
        5.5,
        4.45,
        2.5,
        0.50,
        f"{counts['nonselected_retained']} other cases retained",
        fs=10,
    )
    arrow([(1.5, 5.75), (1.5, 4.70)])
    arrow([(5.5, 5.75), (5.5, 4.70)])

    # Brackets convey overlapping populations without connectors between columns.
    ax.text(
        0.18,
        3.80,
        "B  Analysis populations",
        ha="left",
        va="center",
        fontsize=10.7,
        fontweight="bold",
    )
    bracket(
        0.18,
        6.82,
        3.40,
        f"{counts['included']} retained cases ({counts['selected_retained']} subset + "
        f"{counts['nonselected_retained']} other)",
    )
    bracket(2.47, 6.82, 3.10, f"{counts['selected_retained']} subset cases")
    box(
        "primary",
        1.21,
        2.41,
        2.06,
        1.12,
        "Primary utility analysis\n\nReviewer 1\n"
        f"{counts['included']} cases\n{counts['primary_section_responses']} section ratings",
        top_align=True,
    )
    box(
        "matched",
        3.5,
        2.41,
        2.06,
        1.12,
        "Subset utility assessments\nCase clinician,\nReviewer 1, Reviewer 2\n"
        f"{counts['selected_retained']} cases per role\n"
        f"{counts['matched_sections_per_role']} section ratings per role",
        top_align=True,
    )
    box(
        "timing_eligible",
        5.79,
        2.41,
        2.06,
        1.12,
        f"Paired timing analysis\nCase clinician vs\nAI-review clinician\n{eligible} pairs",
        top_align=True,
    )
    box("timing_retained", 5.79, 0.83, 2.06, 0.44, f"{counts['timing_retained']} pairs analyzed")
    arrow([(5.79, 1.85), (5.79, 1.05)])
    ax.text(
        5.66,
        1.45,
        f"{counts['timing_outliers']} outliers excluded\n(Tukey fences)",
        ha="right",
        va="center",
        fontsize=8.8,
        fontstyle="italic",
        linespacing=1.2,
    )

    return fig
