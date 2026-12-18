"""Full-strength Machado et al. (2009) simulations in linear RGB."""

import numpy as np
from PIL import Image

MATRICES = {
    "deuteranopia": [
        [0.367322, 0.860646, -0.227968],
        [0.280085, 0.672501, 0.047413],
        [-0.01182, 0.04294, 0.968881],
    ],
    "protanopia": [
        [0.152286, 1.052583, -0.204868],
        [0.114503, 0.786281, 0.099216],
        [-0.003882, -0.048116, 1.051998],
    ],
}


def simulate(rgb, matrix):
    v = rgb / 255.0
    linear = np.where(v <= 0.04045, v / 12.92, ((v + 0.055) / 1.055) ** 2.4)
    x = np.clip(linear @ np.asarray(matrix).T, 0, 1)
    return np.rint(
        255 * np.where(x <= 0.0031308, x * 12.92, 1.055 * x ** (1 / 2.4) - 0.055)
    ).astype("uint8")


def previews(path, dest):
    with Image.open(path) as im:
        im.thumbnail((940, 1300))
        rgb = np.array(im.convert("RGB"))
    for name, matrix in MATRICES.items():
        Image.fromarray(simulate(rgb, matrix)).save(dest / f"{path.stem}_{name}.png")
