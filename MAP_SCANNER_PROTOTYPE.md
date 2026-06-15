# Map Scanner Prototype — Handoff / Run Notes

> **Purpose of this file:** the code in this repo is edited on WSL but must be **run on
> Windows** (where the venv, `cv2`/`tesserocr`/`rich`, ADB, and the Bluestacks emulator
> live). This doc keeps anyone — human or AI, on either side — on the same page about
> what was built, why, how to run it, and how to tune it. Read this first.

## What this is

A **throwaway feasibility prototype** answering: can RokTracker locate player cities on the
RoK **world map** (not the leaderboards the existing scanners use)? It tests three things
end-to-end against a live emulator:

1. **Detect** player cities via classical CV on the floating name banners RoK draws above
   cities (no ML model / no training).
2. **OCR** the alliance tag + governor name off each banner.
3. **Read coordinates** by tapping a city and OCRing RoK's coordinate readout.

This is a spike to decide whether to build a full `roktracker/map/` module. It is **not**
production code. Background and the decision to do this is in `roktracker/research.md` and
the approved plan (`~/.claude/plans/alright-lets-create-a-joyful-barto.md`).

## Files in this prototype

| File | Role |
|------|------|
| `map_scanner_prototype.py` | Console entry point. Mirrors the existing `*_scanner_console.py` setup (logging, `validate_installation`, `load_config`, Bluestacks/port prompts) + a prompt for how many cities to attempt coordinate reads on. |
| `roktracker/map/scanner_prototype.py` | The spike: capture → detect banners → OCR names → tap-to-read coordinates → write results + annotated debug images. |
| `roktracker/map/ui_settings_prototype.py` | All tunable params (detection thresholds, tap-anchor offset, coordinate-readout region). Reads overrides from config, falls back to defaults. |
| `config.json` → `map_prototype` block | Non-breaking config block holding the tunables, so calibration is done by editing JSON, **not** code. Existing scanners ignore it. |

It **reuses** existing utilities (no reinvention): `AdvancedAdbClient` (capture/tap/adb) from
`roktracker/utils/adb.py`, and `cropToRegion` / `preprocessImage` / `ocr_text` /
`write_cv2_img` / `wait_random_range` from `roktracker/utils/{ocr,general}.py`. The only new
logic is classical banner detection (bright-text threshold → morphological close → contour
filtering by size/aspect ratio).

## How to run (Windows only)

The WSL `rich`/`ModuleNotFoundError` is expected — WSL doesn't have the deps. Run in the
**Windows** environment that already runs the other scanners:

```powershell
# from the RokTracker folder in a normal Windows terminal
./venv/Scripts/activate          # or set up per README if no venv: python -m venv venv ; pip install -r requirements_win64.txt
python map_scanner_prototype.py
```

Before running: open RoK and go to the **world map**, zoomed so city **name banners are
visible**, over a populated area (an alliance hub or near your own city). Then answer the
Bluestacks name / ADB port prompts and set N (cities to coord-read) to ~3.

## Outputs to inspect after each run

- `debug_map/<run_id>/00_annotated.png` — the screenshot with detected banner boxes,
  tap-anchors (magenta dots), and the coordinate-readout region (blue box) drawn on it.
- `debug_map/<run_id>/banner_<i>.png` — each detected banner crop.
- `debug_map/<run_id>/coord_<i>_raw.png` / `coord_<i>_crop.png` — the screen after tapping
  city *i* and the exact crop that was OCR'd for its coordinate.
- `scans_map/map-proto-<date>-[<run_id>].csv` / `.jsonl` — results: name, alliance, raw OCR,
  banner/anchor pixel positions, and read coordinates.
- `map-scanner-prototype.log` — run log.

## The calibration loop (this IS the deliverable)

The exact pixels depend on the emulator resolution, so **the first run will almost certainly
not be correct end-to-end** — especially `coord_readout_region`, which is a placeholder guess
for where RoK shows X/Y. That's expected. Iterate:

1. **Detection** — open `00_annotated.png`. Boxes should land on name banners with few
   misses/false positives. If not, tune in `config.json` → `map_prototype`:
   - `text_brightness_threshold` (lower if text isn't being caught; raise if terrain noise is)
   - `morph_kernel_w/h` (wider merges letters into one line better)
   - `min/max_banner_width/height`, `min/max_aspect_ratio`
   - `detect_region` `[x,y,w,h]` to restrict to a band and exclude HUD (`[0,0,0,0]` = full frame)
2. **OCR** — check `scans_map/*.csv` + `banner_*.png`. Tune `banner_ocr_threshold`,
   `banner_ocr_invert` (banners are light-on-dark, so invert is normally `true`).
3. **Coordinates** — check the blue box in `00_annotated.png` sits over the real X/Y text, and
   `coord_<i>_crop.png` shows clean digits. Tune `coord_readout_region` `[x,y,w,h]` first; if
   tapping selects the wrong thing, tune `tap_anchor_dx/dy` and `close_panel_tap`.

Re-run after each change. No code edits needed for tuning.

### Key unknown to resolve first
**How does RoK expose a city's coordinate after you tap it on this build/resolution?** The
prototype assumes a bottom-left center-coordinate readout. If RoK instead shows coords in a
city info bubble/panel, the fix is just pointing `coord_readout_region` at that panel (and
possibly adjusting `tap_anchor_dy` so the tap opens it). Confirm this from `coord_0_raw.png`.

## What to report back (so tuning can continue on the WSL side)

Paste/describe:
- `00_annotated.png` (or a description of where boxes landed vs. actual banners)
- the resulting `scans_map/*.csv`
- one `coord_0_raw.png` so we can locate the real coordinate readout

From that we adjust the `map_prototype` defaults in code/config and hand back.

## Feasibility verdict (fill in after runs)

- Detection hit-rate (boxes on real banners): _____
- OCR accuracy on names/alliance: _____
- Coordinates readable & correct: _____
- Verdict → build full `roktracker/map/` module? _____

## Explicitly out of scope (next steps if the spike works)

- Pixel ↔ map-tile calibration and deterministic panning/stitching across the kingdom.
- Persistent location database + dedup + refresh (the "find by name" model).
- A trained YOLO detector (only if classical banner detection proves too weak).
- A UI version (`map_scanner_ui.py`) and full config/output-format integration.

## Risk note

Same ToS/ban-risk class as the existing scanners (automated access), but map scanning is a
higher-visibility capability. Be deliberate. Flagged in `roktracker/research.md`.
