"""Draw the ASA agreement figure."""

import matplotlib
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.legend_handler import HandlerLine2D
from matplotlib.lines import Line2D


def cohen_kappa_score(a, b, weights):
    levels = np.union1d(a, b)
    matrix = np.zeros((len(levels), len(levels)))
    for left, right in zip(a, b, strict=False):
        matrix[np.searchsorted(levels, left), np.searchsorted(levels, right)] += 1
    expected = np.outer(matrix.sum(axis=1), matrix.sum(axis=0)) / matrix.sum()
    distance = np.abs(np.arange(len(levels))[:, None] - np.arange(len(levels))[None, :])
    if weights == "quadratic":
        distance = distance**2
    if weights == "unweighted":
        distance = (distance != 0).astype(float)
    return 1 - (distance * matrix).sum() / (distance * expected).sum()


def draw_data(counts, plotted_rows):
    BLUE = "#356A91"
    GRAY = "#747B82"
    plt.rcParams.update(
        {
            "font.family": "Arial",
            "font.size": 8.5,
            "axes.titlesize": 10,
            "axes.labelsize": 9,
            "pdf.fonttype": 42,
            "ps.fonttype": 42,
            "svg.fonttype": "none",
        }
    )
    assert [
        sum(row["comparator"] == group for row in plotted_rows)
        for group in ["current", "AI vs clinician", "Clinician vs clinician"]
    ] == [3, 5, 11]

    fig = plt.figure(figsize=(7.4, 8.6), facecolor="white")
    heatmap_left, heatmap_width = 1.60, 4.35
    heatmap_bottom, heatmap_height = 6.64, 1.40
    ax = fig.add_axes(
        [heatmap_left / 7.4, heatmap_bottom / 8.6, heatmap_width / 7.4, heatmap_height / 8.6]
    )
    row_pct = counts / counts.sum(axis=1, keepdims=True) * 100
    cmap = LinearSegmentedColormap.from_list("quiet_blue", ["#FFFFFF", "#DFEAF2", BLUE])
    im = ax.imshow(row_pct, cmap=cmap, vmin=0, vmax=100, aspect="auto")
    for i in range(4):
        for j in range(7):
            if counts[i, j] == 0:
                continue
            text = f"{counts[i, j]}\n({row_pct[i, j]:.1f}%)"
            ax.text(
                j,
                i,
                text,
                ha="center",
                va="center",
                fontsize=8,
                color="white" if row_pct[i, j] > 65 else "#222222",
            )
    ax.set_xticks(range(7), ["I", "II", "III", "IV", "V", "VI", "No class"])
    ax.set_yticks(
        range(4),
        [
            f"{x} (n={n})"
            for x, n in zip(["I", "II", "III", "IV"], counts.sum(axis=1), strict=False)
        ],
    )
    ax.set_xlabel("AI-assigned ASA class")
    ax.set_ylabel("Clinician-assigned\nASA class")
    ax.set_xticks(np.arange(-0.5, 7, 1), minor=True)
    ax.set_yticks(np.arange(-0.5, 4, 1), minor=True)
    ax.grid(which="minor", color="white", linewidth=1.5)
    ax.tick_params(which="both", length=0)
    for sp in ax.spines.values():
        sp.set_visible(False)
    cax = fig.add_axes(
        [
            (heatmap_left + heatmap_width + 0.148) / 7.4,
            heatmap_bottom / 8.6,
            0.019,
            heatmap_height / 8.6,
        ]
    )
    cb = fig.colorbar(im, cax=cax)
    cb.set_label("Row %", fontsize=8)
    cb.outline.set_visible(False)
    fig.text(0.035, 0.955, "A", weight="bold", fontsize=11)
    fig.text(0.072, 0.955, "ASA classification in 229 cases", fontsize=10, weight="bold")

    # Translate Panel B by the saved matrix height and a smaller inter-panel gap.
    panel_b_shift = heatmap_bottom - 0.66 * 8.6 + 0.052
    # Preserve Panel B's fonts, row spacing, and section headers.
    row_step = 0.15
    section_titles = {
        "Linear": "Linear weighting",
        "Quadratic": "Quadratic weighting",
        "Unweighted": "Unweighted",
        "Not specified": "Weighting not specified",
    }
    # Wrap only labels that would enter the count column, without reducing type size.
    from matplotlib.font_manager import FontProperties

    renderer = fig.canvas.get_renderer()
    label_font = FontProperties(family="Arial", size=8.1)

    def wrap_label(label):
        lines, line = [], ""
        for word in label.split():
            candidate = f"{line} {word}".strip()
            width = renderer.get_text_width_height_descent(candidate, label_font, False)[0]
            if line and width > 3.28 * fig.dpi:
                lines.append(line)
                line = word
            else:
                line = candidate
        return "\n".join(lines + [line])

    entries = []
    for weighting in section_titles:
        selected_rows = [r for r in plotted_rows if r["weighting"] == weighting]
        if not selected_rows:
            continue
        entries.append({"kind": "section", "label": section_titles[weighting]})
        for comparator in ["current", "AI vs clinician", "Clinician vs clinician"]:
            group = [r for r in selected_rows if r["comparator"] == comparator]
            if not group:
                continue
            if comparator != "current":
                entries.append({"kind": "subgroup", "label": comparator})
            entries.extend({"kind": "row", "row": row} for row in group)
    y = 0.0
    for index, entry in enumerate(entries):
        if index:
            previous = entries[index - 1]["kind"]
            kind = entry["kind"]
            if kind == "section":
                y += 0.20
            elif kind == "subgroup":
                y += 0.18
            elif previous == "section":
                y += 0.16
            else:
                y += row_step
            # Reserve extra leading only for a wrapped study label.
            for neighbor in (entries[index - 1], entry):
                if neighbor["kind"] == "row":
                    y += 0.05 * wrap_label(neighbor["row"]["label"]).count("\n")
        entry["y"] = y

    forest_bottom = 4.55 - y - 0.16 + panel_b_shift
    forest_height = y + 0.51
    # Reduce the gap beside the Cases column without moving the label or value columns.
    forest_left, forest_width = 0.535, 0.22
    label_column_x = (0.51 - 1.94 * 0.245 - forest_left) / forest_width
    value_column_x = 1 + 0.11 * 0.245 / forest_width
    forest = fig.add_axes([forest_left, forest_bottom / 8.6, forest_width, forest_height / 8.6])
    forest.set_xlim(0, 1)
    forest.set_ylim(y + 0.16, -0.35)
    forest.set_xticks([0, 0.25, 0.5, 0.75, 1], ["0", "0.25", "0.50", "0.75", "1.00"])
    forest.set_xlabel("κ", labelpad=3)
    forest.set_yticks([])
    forest.grid(axis="x", color="#E6E8EA", linewidth=0.6)
    for sp in ["top", "left", "right"]:
        forest.spines[sp].set_visible(False)
    forest.spines["bottom"].set_color("#A9AFB4")
    fig.text(0.035, 0.59 + panel_b_shift / 8.6, "B", weight="bold", fontsize=11)
    fig.text(
        0.072,
        0.59 + panel_b_shift / 8.6,
        "Agreement in this study and selected primary studies",
        fontsize=10,
        weight="bold",
    )
    trans = forest.get_yaxis_transform()
    forest.text(
        label_column_x, -0.25, "Study and comparison", transform=trans, weight="bold", va="center"
    )
    forest.text(-0.055, -0.25, "Cases", transform=trans, weight="bold", va="center", ha="right")
    forest.text(
        value_column_x, -0.25, "κ (95% CI or range)", transform=trans, weight="bold", va="center"
    )

    def jama_number(value):
        return str(value) if value < 10000 else f"{value:,}".replace(",", "\u2009")

    y_by_label = []
    for entry in entries:
        y = entry["y"]
        if entry["kind"] == "section":
            if entry is not entries[0]:
                forest.plot(
                    [label_column_x, 1],
                    [y - 0.10, y - 0.10],
                    transform=trans,
                    color="#D5D8DB",
                    linewidth=0.5,
                    clip_on=False,
                    gid="section-rule",
                )
            forest.text(
                label_column_x,
                y,
                entry["label"],
                transform=trans,
                color="#222222",
                fontsize=9.1,
                weight="bold",
                va="center",
            )
            continue
        if entry["kind"] == "subgroup":
            clinical = entry["label"] == "Clinician vs clinician"
            color = "#4F555B" if clinical else GRAY
            forest.plot(
                label_column_x + 0.04 / (7.4 * forest_width),
                y,
                transform=trans,
                clip_on=False,
                marker="o" if clinical else "s",
                linestyle="none",
                markersize=4,
                markerfacecolor="none" if clinical else color,
                markeredgecolor=color,
                color=color,
                gid="subgroup-marker",
            )
            forest.text(
                label_column_x + 0.16 / (7.4 * forest_width),
                y,
                entry["label"],
                transform=trans,
                color="#222222",
                fontsize=8.1,
                weight="bold",
                va="center",
            )
            continue
        row = entry["row"]
        current = row["comparator"] == "current"
        clinician = row["comparator"] == "Clinician vs clinician"
        color = BLUE if current else "#4F555B" if clinician else GRAY
        label_x = label_column_x if current else label_column_x + 0.12 / (7.4 * forest_width)
        forest.text(
            label_x,
            y,
            wrap_label(row["label"]),
            transform=trans,
            fontsize=8.1,
            color=BLUE if current else "#222222",
            va="center",
            weight="bold" if current else "normal",
            linespacing=1.1,
        )
        forest.text(
            -0.055, y, jama_number(row["n"]), transform=trans, ha="right", va="center", fontsize=8.1
        )
        if row["interval_kind"] == "Range, not CI":
            assert row["kappa"] is None
            forest.hlines(y, row["lower"], row["upper"], color=color, linestyle="--", linewidth=1.4)
            forest.plot(
                [row["lower"], row["upper"]],
                [y, y],
                linestyle="none",
                marker="|",
                color=color,
                markersize=6,
            )
            val = f"{row['lower']:.2f}–{row['upper']:.2f} (range)"
        else:
            forest.plot(
                row["kappa"],
                y,
                marker="o" if clinician else "s",
                linestyle="none",
                markersize=4,
                markerfacecolor="none" if clinician else color,
                markeredgecolor=color,
                color=color,
                zorder=3,
            )
            if row["lower"] is not None:
                forest.hlines(y, row["lower"], row["upper"], color=color, linewidth=1.2)
                val = f"{row['kappa']:.2f} ({row['lower']:.2f}–{row['upper']:.2f})"
            else:
                val = f"{row['kappa']:.2f} (CI unavailable)"
        forest.text(
            value_column_x, y, val, transform=trans, va="center", fontsize=8.1, color="#222222"
        )
        y_by_label.append((row["label"], y))
    key_handles = [
        Line2D([], [], color=BLUE, marker="s", linestyle="none", markersize=4, label="This study"),
        Line2D(
            [], [], color=GRAY, marker="s", linestyle="none", markersize=4, label="AI vs clinician"
        ),
        Line2D(
            [],
            [],
            color="#4F555B",
            marker="o",
            markerfacecolor="none",
            linestyle="none",
            markersize=4,
            label="Clinician vs clinician",
        ),
        Line2D([], [], color="#4F555B", linewidth=1.2, label="95% CI"),
        Line2D(
            [],
            [],
            color="#4F555B",
            linestyle="--",
            marker="|",
            markersize=6,
            linewidth=1.4,
            label="Published range, not a CI",
        ),
    ]
    key_top = forest_bottom - 0.45
    key_columns = 5

    def draw_key(columns):
        return fig.legend(
            handles=key_handles,
            loc="upper left",
            ncol=columns,
            frameon=False,
            bbox_to_anchor=(0.072, key_top / 8.6),
            bbox_transform=fig.transFigure,
            fontsize=8,
            borderaxespad=0,
            handlelength=1.5,
            handletextpad=0.5,
            columnspacing=1,
            numpoints=1,
            handler_map={key_handles[-1]: HandlerLine2D(numpoints=2)},
        )

    key = draw_key(key_columns)
    fig.canvas.draw()
    key_bounds = key.get_window_extent(fig.canvas.get_renderer()).transformed(
        fig.dpi_scale_trans.inverted()
    )
    if key_bounds.x1 > 7.4 - 0.25:
        key.remove()
        key_columns = 3
        key = draw_key(key_columns)
        fig.canvas.draw()
        key_bounds = key.get_window_extent(fig.canvas.get_renderer()).transformed(
            fig.dpi_scale_trans.inverted()
        )
    figure_height = max(8.8, np.ceil((8.6 - key_bounds.y0 + 0.10) * 10) / 10)
    return fig, matplotlib.transforms.Bbox.from_bounds(0, 8.6 - figure_height, 7.4, figure_height)
