"""
SonosStream – entry point.

Run with:
    python main.py          (shows console window; useful for debugging)
    pythonw main.py         (no console window; recommended for daily use)

Build a single-file executable (no console):
    pyinstaller --noconsole --onefile --name SonosStream main.py
"""

import logging
import sys

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication

import pathlib
_log_file = pathlib.Path(__file__).parent / "sonosstream.log"
logging.basicConfig(
    level=logging.DEBUG,
    format="%(asctime)s [%(name)-20s] %(levelname)s: %(message)s",
    datefmt="%H:%M:%S",
    handlers=[
        logging.FileHandler(_log_file, encoding="utf-8", mode="w"),
        logging.StreamHandler(),
    ],
)
# Reduce noise from third-party libs
logging.getLogger("urllib3").setLevel(logging.WARNING)
logging.getLogger("soco").setLevel(logging.WARNING)


def main() -> None:
    # Smooth rendering on HiDPI/mixed-DPI setups
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)   # keep alive when widget is hidden
    app.setApplicationName("SonosStream")
    app.setApplicationVersion("1.0.0")
    app.setOrganizationName("SonosStream")

    # Import here so any missing-dependency errors surface with context
    from app.tray import SonosTrayApp

    _tray = SonosTrayApp(app)   # must stay referenced; do NOT inline

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
