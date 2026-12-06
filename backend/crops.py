"""Crop weather-suitability knowledge (kept separate from prompt strings).

IMPORTANT
---------
These are broad, commonly cited *screening* ranges for temperature and water
needs during establishment / early growth. They are deliberately conservative
and are **not** a substitute for local agronomic advice, soil tests,
variety-specific guidance or irrigation design. Weather alone never determines
crop suitability.

The ranges are approximate and gathered from widely published extension /
FAO-style crop guidance; they can be tuned here without touching the chatbot
logic. Only crops with reasonably well-documented broad ranges are included.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, List, Tuple

SOURCES = (
    "FAO crop water information / FAO EcoCrop-style ranges",
    "Public extension-service crop guides (broad screening ranges)",
)


@dataclass(frozen=True)
class CropRequirement:
    key: str
    name: str
    aliases: Tuple[str, ...]
    temp_abs_min_c: float
    temp_optimal_min_c: float
    temp_optimal_max_c: float
    temp_abs_max_c: float
    weekly_rain_min_mm: float
    weekly_rain_optimal_mm: float
    heavy_rain_mm: float
    frost_sensitive: bool
    water_requirement: str
    notes: str
    sources: Tuple[str, ...] = SOURCES

    def summary(self) -> str:
        return (
            f"{self.name}: approximate optimal temperature "
            f"{self.temp_optimal_min_c:g}-{self.temp_optimal_max_c:g}°C; "
            f"{self.water_requirement} water need"
        )


CROPS: dict[str, CropRequirement] = {
    "rice": CropRequirement(
        key="rice",
        name="Rice",
        aliases=("rice", "paddy", "paddy rice"),
        temp_abs_min_c=10.0,
        temp_optimal_min_c=22.0,
        temp_optimal_max_c=32.0,
        temp_abs_max_c=38.0,
        weekly_rain_min_mm=40.0,
        weekly_rain_optimal_mm=60.0,
        heavy_rain_mm=50.0,
        frost_sensitive=True,
        water_requirement="high",
        notes=(
            "Paddy rice is usually grown under flooded conditions and needs "
            "reliable irrigation or ample rainfall. Upland/aerobic varieties "
            "have different water needs."
        ),
    ),
    "wheat": CropRequirement(
        key="wheat",
        name="Wheat",
        aliases=("wheat",),
        temp_abs_min_c=3.0,
        temp_optimal_min_c=15.0,
        temp_optimal_max_c=25.0,
        temp_abs_max_c=35.0,
        weekly_rain_min_mm=15.0,
        weekly_rain_optimal_mm=25.0,
        heavy_rain_mm=40.0,
        frost_sensitive=False,
        water_requirement="medium",
        notes=(
            "Broad screening range for vegetative growth. Frost around "
            "flowering can still damage the crop, so local variety guidance matters."
        ),
    ),
    "maize": CropRequirement(
        key="maize",
        name="Maize / corn",
        aliases=("maize", "corn", "sweet corn", "sweetcorn"),
        temp_abs_min_c=8.0,
        temp_optimal_min_c=18.0,
        temp_optimal_max_c=32.0,
        temp_abs_max_c=38.0,
        weekly_rain_min_mm=20.0,
        weekly_rain_optimal_mm=35.0,
        heavy_rain_mm=50.0,
        frost_sensitive=True,
        water_requirement="medium-high",
        notes=(
            "Sensitive to frost and to waterlogging during establishment. "
            "Water need peaks around tasselling and silking."
        ),
    ),
    "tomato": CropRequirement(
        key="tomato",
        name="Tomato",
        aliases=("tomato", "tomatoes"),
        temp_abs_min_c=10.0,
        temp_optimal_min_c=18.0,
        temp_optimal_max_c=27.0,
        temp_abs_max_c=35.0,
        weekly_rain_min_mm=20.0,
        weekly_rain_optimal_mm=30.0,
        heavy_rain_mm=40.0,
        frost_sensitive=True,
        water_requirement="medium",
        notes=(
            "Usually transplanted; frost-sensitive. High humidity and leaf "
            "wetness can increase disease pressure, which weather data alone "
            "cannot quantify."
        ),
    ),
    "potato": CropRequirement(
        key="potato",
        name="Potato",
        aliases=("potato", "potatoes"),
        temp_abs_min_c=5.0,
        temp_optimal_min_c=15.0,
        temp_optimal_max_c=22.0,
        temp_abs_max_c=30.0,
        weekly_rain_min_mm=25.0,
        weekly_rain_optimal_mm=35.0,
        heavy_rain_mm=50.0,
        frost_sensitive=True,
        water_requirement="medium",
        notes=(
            "Cool-season crop; heat and waterlogging reduce tuber set. "
            "Soil drainage and variety choice are important."
        ),
    ),
}


def get_crop(key: str) -> CropRequirement | None:
    if not key:
        return None
    return CROPS.get(key.strip().lower())


def find_crops(text: str) -> List[CropRequirement]:
    """Return crops whose aliases appear in the text (word-boundary match)."""
    if not text:
        return []
    found: List[CropRequirement] = []
    seen: set[str] = set()
    lower = text.lower()
    for crop in CROPS.values():
        for alias in crop.aliases:
            pattern = r"\b" + re.escape(alias.lower()).replace(r"\ ", r"\s+") + r"\b"
            if re.search(pattern, lower):
                if crop.key not in seen:
                    seen.add(crop.key)
                    found.append(crop)
                break
    return found


def crop_options() -> Iterable[str]:
    return (crop.name for crop in CROPS.values())
