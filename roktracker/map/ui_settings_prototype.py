"""Tunable settings for the map scanner feasibility prototype.

Every value here is a *starting guess*. Because the exact pixel layout of the RoK
world map depends on the emulator resolution, none of these can be known to be
correct up front. Run the prototype, inspect the annotated debug images it writes
to ``debug_map/<run_id>/``, and tune the values via the ``map_prototype`` block in
``config.json`` (which overrides these defaults) until detection, OCR and the
coordinate read all line up.

Mirrors the static-settings pattern used by ``roktracker/seed/ui_settings.py``.
"""

from dataclasses import dataclass, field
from typing import Tuple


@dataclass
class MapPrototypeSettings:
    # --- Name-banner detection (classical CV) -------------------------------
    # RoK renders a light-text name banner above each player city. We detect the
    # bright text directly: threshold for bright pixels, morphologically close
    # characters into a line blob, then keep blobs shaped like a name banner.
    text_brightness_threshold: int = 180  # 0-255, pixels brighter than this = text
    morph_kernel_w: int = 25  # horizontal close to merge letters into a line
    morph_kernel_h: int = 5
    min_banner_width: int = 40
    max_banner_width: int = 420
    min_banner_height: int = 12
    max_banner_height: int = 60
    min_aspect_ratio: float = 1.5  # width / height lower bound (banners are wide)
    max_aspect_ratio: float = 18.0
    # Restrict detection to a vertical band of the screen to avoid HUD/chrome.
    # (x, y, w, h); 0 height means "use full frame".
    detect_region: Tuple[int, int, int, int] = (0, 0, 0, 0)

    # --- Banner OCR ---------------------------------------------------------
    banner_pad: int = 6  # px padding added around a detected box before OCR
    banner_ocr_threshold: int = 90
    banner_ocr_invert: bool = True  # light text on dark -> invert for black-on-white

    # --- Tap-to-read coordinate path ----------------------------------------
    # The city footprint sits below its name banner. Tap anchor = banner bottom
    # center shifted by this offset.
    tap_anchor_dx: int = 0
    tap_anchor_dy: int = 35
    # Region of RoK's coordinate readout (x, y, w, h). PLACEHOLDER - must be
    # calibrated. Default assumption: bottom-left center-coordinate display.
    coord_readout_region: Tuple[int, int, int, int] = (40, 840, 240, 40)
    coord_ocr_threshold: int = 150
    coord_ocr_invert: bool = True
    # A safe empty point to tap to dismiss the selection panel between cities.
    close_panel_tap: Tuple[int, int] = (60, 450)
    # Seconds to wait after tapping a city before reading the coordinate.
    coord_open_wait: float = 1.0

    @staticmethod
    def from_config(config) -> "MapPrototypeSettings":
        """Build settings, overriding defaults with any ``map_prototype`` block."""
        settings = MapPrototypeSettings()
        overrides = config.get("map_prototype", {}) if config else {}
        for key, value in overrides.items():
            if hasattr(settings, key):
                # tuples arrive from JSON as lists; normalise them back
                current = getattr(settings, key)
                if isinstance(current, tuple) and isinstance(value, list):
                    value = tuple(value)
                setattr(settings, key, value)
        return settings
