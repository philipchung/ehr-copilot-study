"""Build a complete edition in a new directory, without touching the frozen figures."""

import hashlib
import io
import json
import os
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

import matplotlib.pyplot as plt
import pandas as pd
from matplotlib import font_manager
from matplotlib.colors import to_rgb
from matplotlib.text import Text
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from PIL import Image, ImageDraw, ImageFont

from ..inputs import FigureInputs
from .registry import ASSETS, BUILDERS, EXTENDED, MASTER, SCREENS, folder
from .vision import previews


def source_data(base, panels):
    base.parent.mkdir(exist_ok=True)
    with pd.ExcelWriter(base.with_suffix(".xlsx"), engine="openpyxl") as writer:
        for letter, frame in panels.items():
            frame.to_csv(base.with_name(f"{base.name}_{letter}.csv"), index=False)
            frame.to_excel(writer, sheet_name=letter, index=False)
            sheet = writer.sheets[letter]
            sheet.freeze_panes = "B2"
            sheet.auto_filter.ref = sheet.dimensions
            sheet.row_dimensions[1].height = 20
            for j, column in enumerate(sheet.columns, 1):
                column[0].fill = PatternFill("solid", fgColor="154866")
                column[0].font = Font(name="Arial", bold=True, color="FFFFFF", size=10)
                width = max(len(str(c.value)) for c in column)
                sheet.column_dimensions[get_column_letter(j)].width = max(13, min(120, width + 6))


def render_master(output):
    """Render a temporary copy so LibreOffice cannot lock or modify the tracked master."""
    with TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        slide = work / "Figure_1.pptx"
        shutil.copyfile(MASTER, slide)
        env = os.environ.copy()
        fonts = Path("/System/Library/Fonts/Supplemental")
        if (fonts / "Arial.ttf").is_file():
            # The headless Mac distribution otherwise substitutes Liberation Sans.
            config = work / "fonts.conf"
            config.write_text(
                f"<fontconfig><dir>{fonts}</dir><cachedir>{work}/cache</cachedir></fontconfig>"
            )
            env["FONTCONFIG_FILE"] = str(config)
        subprocess.run(
            [
                "soffice",
                f"-env:UserInstallation={(work / 'profile').as_uri()}",
                "--headless",
                "--convert-to",
                "pdf",
                "--outdir",
                work,
                slide,
            ],
            check=True,
            env=env,
            timeout=120,
        )
        shutil.copyfile(slide.with_suffix(".pdf"), output)


NOTICE = "SYNTHETIC DATA"


def label_static(source, target, *, slide=False):
    """Use a separate banner for the static examples, leaving source assets intact."""
    with Image.open(source) as im:
        h = im.width // 20
        labeled = Image.new("RGB", (im.width, im.height + h), "white")
        labeled.paste(im, (0, h))
        font = ImageFont.truetype(font_manager.findfont("Arial"), h // 2)
        ImageDraw.Draw(labeled).text(
            (im.width // 2, h // 2), NOTICE, font=font, fill="black", anchor="mm"
        )
        labeled.save(target, dpi=(450, 450) if slide else im.info.get("dpi", (300, 300)))
        if slide:
            Image.init()
            labeled.save(target.with_suffix(".pdf"), resolution=450)


def build(inputs: FigureInputs, dest, slide_pdf=None):
    # The interactive Mac backend rounds the canvas size to whole screen pixels.
    plt.switch_backend("Agg")
    if not __debug__:
        raise RuntimeError("Enable Python assertions")
    font_manager.findfont("Arial", fallback_to_default=False)
    if slide_pdf is not None and not slide_pdf.is_file():
        raise FileNotFoundError(slide_pdf)
    dest.mkdir(parents=True, exist_ok=False)
    checks = dest / "checks"
    checks.mkdir()
    (dest / "supplementary").mkdir()
    source = dest / "source_data"
    source.mkdir()
    if slide_pdf is None:
        render_master(dest / "Figure_1.pdf")
    else:
        shutil.copyfile(slide_pdf, dest / "Figure_1.pdf")
    subprocess.run(
        ["pdftoppm", "-singlefile", "-r", "450", "-png", dest / "Figure_1.pdf", dest / "Figure_1"],
        check=True,
    )
    if inputs.synthetic:
        label_static(dest / "Figure_1.png", dest / "Figure_1.png", slide=True)
    previews(dest / "Figure_1.png", checks)
    manifest = {
        "Figure_1": dict(
            stem="Figure_1",
            width_mm=180,
            height_mm=192,
            panels="abc",
            source_script="__main__.py (slide PDF and pdftoppm)",
            source_data=slide_pdf.name if slide_pdf else f"assets/{MASTER.name}",
            source_sha256=hashlib.sha256((slide_pdf or MASTER).read_bytes()).hexdigest(),
        )
    }
    for name, width in SCREENS.items():
        path = ASSETS / f"{name}.png"
        stem = f"supplementary/{name}"
        if inputs.synthetic:
            label_static(path, dest / f"{stem}.png")
        else:
            shutil.copyfile(path, dest / f"{stem}.png")
        with Image.open(path) as im:
            assert im.width * 25.4 / width >= 300
            manifest[name] = dict(
                stem=stem,
                width_mm=width,
                height_mm=round(width * im.height / im.width, 2),
                source_script="__main__.py (unchanged image)",
                source_data=f"assets/{path.name}",
                source_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
            )
    for name, (builder, letters) in BUILDERS.items():
        print("Rendering", name, flush=True)
        fig, panels = builder(inputs)
        assert "".join(panels) == letters
        base = dest / folder(name) / name
        base.parent.mkdir(exist_ok=True)
        source_data(source / name, panels)
        fig.canvas.draw()
        labels = [
            t
            for t in fig.findobj(Text)
            if t.get_visible()
            and t.get_text()
            and (t.axes is None or t.axes.axison or t in t.axes.texts)
        ]
        if len(letters) > 1:
            assert sorted(t.get_text() for t in labels if t.get_fontsize() == 8) == list(letters)
        for t in labels:
            if len(letters) > 1 and t.get_text() in list(letters) and t.get_text().isalpha():
                assert t.get_fontsize() == 8 and t.get_weight() == "bold"
            assert len(set(to_rgb(t.get_color()))) == 1, (name, t.get_text(), t.get_color())
            if not 5 <= t.get_fontsize() <= 7 and t.get_text() not in list(letters):
                raise ValueError((name, t.get_text(), t.get_fontsize()))
        if inputs.synthetic:
            fig.text(
                0.5,
                0.5,
                NOTICE,
                ha="center",
                va="center",
                fontsize=24,
                weight="bold",
                rotation=25,
                alpha=0.25,
                zorder=100,
            )
        fig.savefig(base.with_suffix(".pdf"), dpi=300, metadata={"CreationDate": None})
        # Encode the opaque canvas as RGB without changing the rendered colours.
        with io.BytesIO() as canvas:
            fig.savefig(canvas, format="png", dpi=450)
            with Image.open(canvas) as raster:
                assert raster.getextrema()[3] == (255, 255)
                raster.convert("RGB").save(base.with_suffix(".png"), dpi=(450, 450))
        previews(base.with_suffix(".png"), checks)
        w, h = (fig.get_size_inches() * 25.4).round(2)
        manifest[name] = dict(
            panels=letters, width_mm=w, height_mm=h, stem=str(base.relative_to(dest))
        )
        fn = getattr(builder, "func", builder)
        manifest[name].update(
            source_script=fn.__module__.split(".")[-1] + ".py:" + fn.__name__,
            source_data=f"source_data/{name}.xlsx",
        )
        if name in EXTENDED:
            path = base.with_suffix(".jpg")
            fig.savefig(path, dpi=300, pil_kwargs={"quality": 95, "subsampling": 0})
            manifest[name]["jpeg"] = str(path.relative_to(dest))
            previews(path, checks)
        plt.close(fig)
    hashes = {
        str(p.relative_to(dest)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(dest.rglob("*"))
        if p.is_file()
    }
    if inputs.synthetic:
        manifest["Figure_1"]["height_mm"] = 201
        for name in SCREENS:
            with Image.open(dest / (manifest[name]["stem"] + ".png")) as im:
                manifest[name]["height_mm"] = round(SCREENS[name] * im.height / im.width, 2)
            manifest[name]["source_script"] = "__main__.py (synthetic example)"
    for name, row in manifest.items():
        row["files"] = [
            f
            for f in hashes
            if Path(f).stem == name or f.startswith((f"checks/{name}_", f"source_data/{name}_"))
        ]
    (dest / "figure_manifest.json").write_text(
        json.dumps(
            dict(
                edition="synthetic" if inputs.synthetic else "v5-NatMed",
                figures=manifest,
                sha256=hashes,
            ),
            indent=2,
        )
        + "\n"
    )


if __name__ == "__main__":
    from ...flat.run import main

    main()
