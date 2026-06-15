"""Feasibility prototype for a RoK world-map city scanner.

This is a throwaway spike, not production code. It answers three questions against
a live emulator:

  1. Can we detect player cities in a map screenshot? (classical CV on name banners)
  2. Can we OCR the alliance tag + governor name off those banners?
  3. Can we read a city's coordinate by tapping it and OCRing RoK's readout?

Everything is built to be *calibration-friendly*: all regions/thresholds come from
``MapPrototypeSettings`` (overridable via ``config.json``), and every run dumps
annotated debug images to ``debug_map/<run_id>/`` so the operator can tune by eye.
"""

import csv
import datetime
import json
import logging
import re
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import List, Optional, Tuple

import cv2
import numpy as np
from cv2.typing import MatLike
from PIL import Image
from tesserocr import PyTessBaseAPI, PSM, OEM  # type: ignore

from dummy_root import get_app_root
from roktracker.map.ui_settings_prototype import MapPrototypeSettings
from roktracker.utils.adb import AdvancedAdbClient
from roktracker.utils.console import console
from roktracker.utils.general import (
    generate_random_id,
    wait_random_range,
    write_cv2_img,
)
from roktracker.utils.ocr import cropToRegion, preprocessImage, ocr_text

logger = logging.getLogger(__name__)


@dataclass
class Banner:
    """A detected name-banner candidate."""

    box: Tuple[int, int, int, int]  # x, y, w, h
    anchor: Tuple[int, int]  # tap point for the city below the banner


@dataclass
class CityResult:
    name: str
    alliance: str
    raw_text: str
    banner_x: int
    banner_y: int
    anchor_x: int
    anchor_y: int
    coord_x: Optional[int]
    coord_y: Optional[int]
    coord_raw: str


class MapScannerPrototype:
    def __init__(self, config, port: int):
        self.config = config
        self.settings = MapPrototypeSettings.from_config(config)
        self.run_id = generate_random_id(8)
        self.start_date = datetime.date.today()

        self.root_dir = get_app_root()
        self.tesseract_path = Path(self.root_dir / "deps" / "tessdata")
        self.img_path = Path(self.root_dir / "temp_images")
        self.img_path.mkdir(parents=True, exist_ok=True)
        self.scan_path = Path(self.root_dir / "scans_map")
        self.scan_path.mkdir(parents=True, exist_ok=True)
        self.debug_path = Path(self.root_dir / "debug_map" / str(self.run_id))
        self.debug_path.mkdir(parents=True, exist_ok=True)

        self.adb_client = AdvancedAdbClient(
            str(self.root_dir / "deps" / "platform-tools" / "adb.exe"),
            port,
            config["general"]["emulator"],
            self.root_dir / "deps" / "inputs",
        )

    # --- capture ------------------------------------------------------------
    def capture(self, name: str) -> MatLike:
        """Screenshot the device and return it as a BGR cv2 image.

        Saves the PNG into temp_images (mirrors how the other scanners persist
        screenshots) so it can be re-inspected.
        """
        pil_img: Image.Image = self.adb_client.secure_adb_screencap()
        rgb = np.array(pil_img.convert("RGB"))
        bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
        write_cv2_img(bgr, self.img_path / f"{name}.png", "png")
        return bgr

    # --- detection ----------------------------------------------------------
    def detect_banners(self, image: MatLike) -> List[Banner]:
        s = self.settings
        h_img, w_img = image.shape[:2]

        # optional crop to a detection band
        ox, oy = 0, 0
        region = image
        if s.detect_region[2] > 0 and s.detect_region[3] > 0:
            ox, oy = s.detect_region[0], s.detect_region[1]
            region = cropToRegion(image, tuple(s.detect_region))  # type: ignore

        gray = cv2.cvtColor(region, cv2.COLOR_BGR2GRAY)
        _, bright = cv2.threshold(
            gray, s.text_brightness_threshold, 255, cv2.THRESH_BINARY
        )
        kernel = cv2.getStructuringElement(
            cv2.MORPH_RECT, (s.morph_kernel_w, s.morph_kernel_h)
        )
        merged = cv2.morphologyEx(bright, cv2.MORPH_CLOSE, kernel)

        contours, _ = cv2.findContours(
            merged, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
        )

        banners: List[Banner] = []
        for c in contours:
            x, y, w, h = cv2.boundingRect(c)
            if not (s.min_banner_width <= w <= s.max_banner_width):
                continue
            if not (s.min_banner_height <= h <= s.max_banner_height):
                continue
            aspect = w / h if h else 0
            if not (s.min_aspect_ratio <= aspect <= s.max_aspect_ratio):
                continue

            # translate back to full-frame coords
            fx, fy = x + ox, y + oy
            anchor = (
                fx + w // 2 + s.tap_anchor_dx,
                fy + h + s.tap_anchor_dy,
            )
            # keep anchor on-screen
            anchor = (max(0, min(anchor[0], w_img - 1)), max(0, min(anchor[1], h_img - 1)))
            banners.append(Banner(box=(fx, fy, w, h), anchor=anchor))

        # top-to-bottom, left-to-right for stable ordering
        banners.sort(key=lambda b: (b.box[1], b.box[0]))
        logger.info("Detected %d banner candidates", len(banners))
        return banners

    # --- banner OCR ---------------------------------------------------------
    def read_banner_text(self, image: MatLike, banner: Banner, api) -> Tuple[str, str, str]:
        s = self.settings
        x, y, w, h = banner.box
        pad = s.banner_pad
        region = (
            max(0, x - pad),
            max(0, y - pad),
            w + 2 * pad,
            h + 2 * pad,
        )
        crop = cropToRegion(image, region)
        try:
            bw = preprocessImage(crop, 3, s.banner_ocr_threshold, 8, s.banner_ocr_invert)
        except Exception:
            return "", "", ""
        raw = ocr_text(api, bw).strip()

        alliance = ""
        name = raw
        match = re.search(r"\[([^\]]+)\]", raw)
        if match:
            alliance = match.group(1).strip()
            name = raw.replace(match.group(0), "").strip()
        return name, alliance, raw

    # --- coordinate read ----------------------------------------------------
    def read_coordinate(self, banner: Banner, index: int, api) -> Tuple[Optional[int], Optional[int], str]:
        s = self.settings
        # tap the city below the banner
        self.adb_client.secure_adb_tap(banner.anchor)
        wait_random_range(s.coord_open_wait, 0.3)

        shot = self.capture(f"coord_{index}_raw")
        write_cv2_img(shot, self.debug_path / f"coord_{index}_raw.png", "png")

        crop = cropToRegion(shot, tuple(s.coord_readout_region))  # type: ignore
        try:
            bw = preprocessImage(crop, 3, s.coord_ocr_threshold, 8, s.coord_ocr_invert)
        except Exception:
            bw = crop
        write_cv2_img(bw, self.debug_path / f"coord_{index}_crop.png", "png")

        api.SetPageSegMode(PSM.SINGLE_LINE)
        api.SetVariable("tessedit_char_whitelist", "0123456789XYxy:., ")
        api.SetImage(Image.fromarray(bw))
        raw = api.GetUTF8Text().strip()

        nums = re.findall(r"\d+", raw)
        coord_x = int(nums[0]) if len(nums) >= 1 else None
        coord_y = int(nums[1]) if len(nums) >= 2 else None

        # dismiss the selection panel before the next city
        self.adb_client.secure_adb_tap(s.close_panel_tap)
        wait_random_range(0.4, 0.3)

        return coord_x, coord_y, raw

    # --- debug overlay ------------------------------------------------------
    def save_annotated(self, image: MatLike, banners: List[Banner], scanned: int) -> None:
        s = self.settings
        canvas = image.copy()
        for i, b in enumerate(banners):
            x, y, w, h = b.box
            colour = (0, 255, 0) if i < scanned else (0, 200, 255)
            cv2.rectangle(canvas, (x, y), (x + w, y + h), colour, 2)
            cv2.circle(canvas, b.anchor, 5, (255, 0, 255), -1)
            cv2.putText(
                canvas, str(i), (x, max(0, y - 4)),
                cv2.FONT_HERSHEY_SIMPLEX, 0.5, colour, 1, cv2.LINE_AA,
            )
        # draw the coordinate-readout region being OCR'd
        cx, cy, cw, ch = s.coord_readout_region
        cv2.rectangle(canvas, (cx, cy), (cx + cw, cy + ch), (255, 0, 0), 2)
        cv2.putText(
            canvas, "coord readout", (cx, max(0, cy - 4)),
            cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 0, 0), 1, cv2.LINE_AA,
        )
        write_cv2_img(canvas, self.debug_path / "00_annotated.png", "png")

    # --- orchestration ------------------------------------------------------
    def scan_current_view(self, max_coord_reads: int) -> List[CityResult]:
        console.print(f"Run id: [green]{self.run_id}[/green]")
        console.print("Connecting to emulator...")
        self.adb_client.start_adb()

        console.print("Capturing world map...")
        image = self.capture("map_view")

        banners = self.detect_banners(image)
        console.print(f"Detected [cyan]{len(banners)}[/cyan] banner candidate(s).")

        results: List[CityResult] = []
        to_read = min(max_coord_reads, len(banners))

        with PyTessBaseAPI(
            path=str(self.tesseract_path), psm=PSM.SINGLE_LINE, oem=OEM.LSTM_ONLY
        ) as api:
            # 1) read names for every detected banner
            for i, b in enumerate(banners):
                api.SetPageSegMode(PSM.SINGLE_LINE)
                api.SetVariable("tessedit_char_whitelist", "")
                name, alliance, raw = self.read_banner_text(image, b, api)

                bw = None
                try:
                    crop = cropToRegion(
                        image,
                        (
                            max(0, b.box[0] - self.settings.banner_pad),
                            max(0, b.box[1] - self.settings.banner_pad),
                            b.box[2] + 2 * self.settings.banner_pad,
                            b.box[3] + 2 * self.settings.banner_pad,
                        ),
                    )
                    write_cv2_img(crop, self.debug_path / f"banner_{i}.png", "png")
                except Exception:
                    pass

                coord_x = coord_y = None
                coord_raw = ""
                # 2) tap-to-read coordinates for the first N
                if i < to_read:
                    console.print(
                        f"Reading coordinate for banner {i}: "
                        f"'{raw}' (anchor {b.anchor})"
                    )
                    coord_x, coord_y, coord_raw = self.read_coordinate(b, i, api)

                results.append(
                    CityResult(
                        name=name,
                        alliance=alliance,
                        raw_text=raw,
                        banner_x=b.box[0],
                        banner_y=b.box[1],
                        anchor_x=b.anchor[0],
                        anchor_y=b.anchor[1],
                        coord_x=coord_x,
                        coord_y=coord_y,
                        coord_raw=coord_raw,
                    )
                )

        self.save_annotated(image, banners, to_read)
        self._write_results(results)
        self.adb_client.kill_adb()
        return results

    def _write_results(self, results: List[CityResult]) -> None:
        base = f"map-proto-{self.start_date}-[{self.run_id}]"
        csv_file = self.scan_path / f"{base}.csv"
        jsonl_file = self.scan_path / f"{base}.jsonl"

        fields = list(CityResult.__annotations__.keys())
        with open(csv_file, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fields)
            writer.writeheader()
            for r in results:
                writer.writerow(asdict(r))

        with open(jsonl_file, "w", encoding="utf-8") as f:
            for r in results:
                f.write(json.dumps(asdict(r), ensure_ascii=False) + "\n")

        console.print(f"Results written to [green]{csv_file}[/green]")
        console.print(f"Debug images in [green]{self.debug_path}[/green]")
