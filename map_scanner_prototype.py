import logging
import threading
from dummy_root import get_app_root
from roktracker.utils.check_python import check_py_version
from roktracker.utils.exception_handling import ConsoleExceptionHander

logging.basicConfig(
    filename=str(get_app_root() / "map-scanner-prototype.log"),
    encoding="utf-8",
    format="%(asctime)s %(module)s %(levelname)s %(message)s",
    level=logging.INFO,
    datefmt="%Y-%m-%d %H:%M:%S",
)

check_py_version((3, 11))

import questionary
import sys

from roktracker.map.scanner_prototype import MapScannerPrototype
from roktracker.utils.adb import AdbError, get_bluestacks_port
from roktracker.utils.console import console
from roktracker.utils.exceptions import ConfigError
from roktracker.utils.general import is_string_int, load_config
from roktracker.utils.ocr import get_supported_langs
from roktracker.utils.validator import validate_installation


logger = logging.getLogger(__name__)
ex_handler = ConsoleExceptionHander(logger)

sys.excepthook = ex_handler.handle_exception
threading.excepthook = ex_handler.handle_thread_exception


def main():
    if not validate_installation().success:
        sys.exit(2)

    root_dir = get_app_root()

    try:
        config = load_config()
    except ConfigError as e:
        logger.fatal(str(e))
        console.log(str(e))
        sys.exit(3)

    console.print(
        "Tesseract languages available: "
        + get_supported_langs(str(root_dir / "deps" / "tessdata"))
    )
    console.print(
        "[yellow]Open RoK on the WORLD MAP, zoomed so city name banners are "
        "visible, before continuing.[/yellow]"
    )

    try:
        bluestacks_device_name = questionary.text(
            message="Name of your bluestacks instance:",
            default=config["general"]["bluestacks"]["name"],
        ).unsafe_ask()

        bluestacks_port = int(
            questionary.text(
                f"Adb port of device (detected {get_bluestacks_port(bluestacks_device_name, config)}):",
                default=str(get_bluestacks_port(bluestacks_device_name, config)),
                validate=lambda port: is_string_int(port),
            ).unsafe_ask()
        )

        max_coord_reads = int(
            questionary.text(
                message="How many detected cities to attempt coordinate reads on:",
                default="3",
                validate=lambda v: is_string_int(v),
            ).unsafe_ask()
        )
    except:
        console.log("User abort. Exiting prototype.")
        sys.exit(3)

    try:
        scanner = MapScannerPrototype(config, bluestacks_port)
        results = scanner.scan_current_view(max_coord_reads)

        console.print("\n[bold]Summary[/bold]")
        console.print(f"  banners detected: {len(results)}")
        named = sum(1 for r in results if r.raw_text.strip())
        coords = sum(1 for r in results if r.coord_x is not None)
        console.print(f"  banners with OCR text: {named}")
        console.print(f"  coordinates read: {coords}")
        for r in results:
            coord = (
                f"({r.coord_x}, {r.coord_y})" if r.coord_x is not None else "-"
            )
            console.print(f"  [{r.alliance}] {r.name!r} -> {coord}")
    except AdbError as error:
        logger.error(
            "An error with the adb connection occured (probably wrong port). "
            "Exact message: " + str(error)
        )
        console.print(
            "An error with the adb connection occured. Please verify that you "
            "use the correct port.\nExact message: " + str(error)
        )


if __name__ == "__main__":
    main()
    input("Press enter to exit...")
