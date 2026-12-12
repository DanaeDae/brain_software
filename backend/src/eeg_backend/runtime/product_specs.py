"""Product capabilities shared with the Vite build and release packager."""

import json
from dataclasses import dataclass
from functools import cache
from importlib.resources import files


@dataclass(frozen=True)
class ProductProfile:
    channel_counts: tuple[int, ...]
    minimum_cutoff: float
    maximum_cutoff: float


@cache
def _catalog():
    resource = files("eeg_backend").joinpath("resources/product-specs.json")
    return json.loads(resource.read_text("utf-8"))


def product_profile(spec: str) -> ProductProfile:
    catalog = _catalog()
    if spec not in catalog["specifications"]:
        raise ValueError("未知产品规格")
    entry = catalog["specifications"][spec]
    bandpass = catalog["bandpass"][entry["bandpass"]]
    return ProductProfile(tuple(entry["channel_counts"]), bandpass["minimum"], bandpass["maximum"])
