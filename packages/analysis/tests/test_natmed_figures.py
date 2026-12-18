"""Edition checks that do not need study data or Mac fonts."""

import json
from pathlib import Path
from types import SimpleNamespace
from xml.etree import ElementTree
from zipfile import ZipFile

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import pytest
from analysis.publication.natmed.__main__ import source_data
from analysis.publication.natmed.choices import OPTIONS, delta_e, distances, lab
from analysis.publication.natmed.registry import (
    ASSETS,
    ED_NAMES,
    EXTENDED,
    MAIN,
    MASTER,
    SCREENS,
    SUPPLEMENT,
)
from analysis.publication.natmed.style import (
    BLUE,
    MISS,
    PLAN_COLORS,
    RED,
    butterfly,
    contrast_text,
    page,
)
from analysis.publication.natmed.vision import MATRICES, simulate
from matplotlib.colors import to_hex


def test_tracked_artwork():
    for name in SCREENS:
        assert (ASSETS / f"{name}.png").stat().st_size > 0
    with ZipFile(MASTER) as deck:
        assert deck.testzip() is None
        assert [
            n for n in deck.namelist() if n.startswith("ppt/slides/slide") and n.endswith(".xml")
        ] == ["ppt/slides/slide1.xml"]
        slide = deck.read("ppt/slides/slide1.xml")
        assert b"A65316" in slide.upper()
        shapes = ElementTree.fromstring(slide).findall(".//{*}sp")
        labels = ["".join(t.text or "" for t in s.findall(".//{*}t")) for s in shapes]
        codebook = (
            Path(__file__).parents[2]
            / "study_app/src/study_app/services/reviews/data/codebook.v3.json"
        )
        sections = json.loads(codebook.read_text())["sections"]
        assert len(sections) == 15
        assert all(labels.count(section["label"]) == 1 for section in sections)


def test_nature_allocation():
    assert [letters for _, letters in MAIN.values()] == ["abcdef", "abcdef", "abc", "ab"]
    assert len(EXTENDED) == 5 and len(SUPPLEMENT) + len(SCREENS) == 5
    assert sorted(v[1] for v in EXTENDED.values()) == ["ab", "ab", "ab", "abc", "abcdefg"]
    assert list(ED_NAMES.values()) == list(EXTENDED)


@pytest.mark.parametrize("matrix", MATRICES.values())
def test_neutral_colors(matrix):
    rgb = np.repeat(np.arange(256, dtype="uint8")[:, None], 3, axis=1)
    np.testing.assert_array_equal(simulate(rgb, matrix), rgb)


def test_panel_round_trip(tmp_path):
    panels = {
        "a": pd.DataFrame({"class": ["I", "II"], "cases": [1, 2]}),
        "b": pd.DataFrame({"difference": [-0.25, 0.5]}),
    }
    source_data(tmp_path / "figure", panels)
    sheets = pd.read_excel(tmp_path / "figure.xlsx", sheet_name=None)
    assert list(sheets) == ["a", "b"]
    for letter, frame in sheets.items():
        pd.testing.assert_frame_equal(frame, panels[letter])
        pd.testing.assert_frame_equal(frame, pd.read_csv(tmp_path / f"figure_{letter}.csv"))


@pytest.mark.parametrize(
    "a,b,expected",
    [
        ((50, 2.6772, -79.7751), (50, 0, -82.7485), 2.0425),
        ((50, 3.1571, -77.2803), (50, 0, -82.7485), 2.8615),
        ((50, 0, 0), (50, -1, 2), 2.3669),
        ((50, 2.5, 0), (50, 0, -2.5), 4.3065),
    ],
)
def test_ciede2000_reference_pairs(a, b, expected):
    # Sharma, Wu and Dalal reference data, including zero chroma and hue wrap.
    assert delta_e(a, b) == pytest.approx(expected, abs=0.00005)
    assert delta_e(b, a) == pytest.approx(expected, abs=0.00005)


def test_colour_options():
    np.testing.assert_allclose(lab([1, 1, 1]), [100, 0, 0], atol=0.0001)
    np.testing.assert_allclose(
        [min(distances(c)) for c in OPTIONS], [12.3, 15.8, 10.4, 2.4], atol=0.05
    )


def test_option_d_and_palette_four():
    assert [BLUE, RED, MISS, *PLAN_COLORS[2:]] == [
        "#0072B2",
        "#D55E00",
        "#44AA99",
        "#C9ACEE",
        "#542788",
    ]
    rows = pd.DataFrame({"group": ["Harmful", "Helpful", "Near Miss"], "count": [1, 3, 2]})
    fig = page(70)
    try:
        for j in range(2):
            butterfly(fig, 90 * j, 10, j, rows, [RED, BLUE, MISS], "D")
            assert fig.axes[j].get_yticklabels()[0].get_text() == "None (0)"
            bars = fig.axes[j].patches
            assert [b.get_width() for b in bars] == [-1, 3, 2]
            assert [to_hex(b.get_facecolor()).upper() for b in bars] == [RED, BLUE, MISS]
            assert [b.get_height() for b in bars] == pytest.approx([0.32] * 3)
            assert bars[1].get_y() + bars[1].get_height() < bars[2].get_y()
            centers = [b.get_y() + b.get_height() / 2 for b in bars]
            assert centers[0] == pytest.approx((centers[1] + centers[2]) / 2)
        assert fig.axes[0].get_xlim() == fig.axes[1].get_xlim()
        assert fig.axes[0].get_position().width == pytest.approx(fig.axes[1].get_position().width)
    finally:
        plt.close(fig)


def test_heatmap_contrast():
    for gray in np.linspace(0, 1, 101):
        luminance = gray / 12.92 if gray <= 0.04045 else ((gray + 0.055) / 1.055) ** 2.4
        label = contrast_text((gray, gray, gray, 1))
        contrast = 1.05 / (luminance + 0.05) if label == "white" else (luminance + 0.05) / 0.05
        assert contrast >= 4.5


def test_section_grades_use_panel_counts(monkeypatch):
    from analysis.publication.natmed import profiles

    def sections(inputs, family):
        return pd.DataFrame(
            [
                dict(
                    section=str(i),
                    label_count=n,
                    severity_0=n,
                    severity_1=0,
                    severity_2=0,
                    severity_3=0,
                    severity_4=0,
                    operational_0=n,
                    operational_1=0,
                    operational_2=0,
                    severity_ge_1=0,
                    severity_ge_2=0,
                )
                for i, n in enumerate([3, 9] + [0] * 13)
            ]
        )

    monkeypatch.setattr(profiles, "section_data", sections)
    fig, _ = profiles.grade_map(SimpleNamespace(synthetic=False), roles=False)
    try:
        for bar, ax, limit in [(fig.axes[0], fig.axes[1], 120), (fig.axes[2], fig.axes[3], 10)]:
            assert bar.get_xlim() == (0, limit)
            assert ax.patches[0].get_facecolor() != ax.patches[8].get_facecolor()
            assert to_hex(ax.patches[-8].get_facecolor()) == "#ffffff"
            assert any(t.get_text() == "–" for t in ax.texts)
    finally:
        plt.close(fig)
