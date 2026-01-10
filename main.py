# main.py
"""Entry point for the Solar Mining Simulator."""

import sys
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt

from gui import run_dashboard, apply_theme, SolarMiningDashboard


def main():
    """Run the solar mining simulator dashboard."""
    # High DPI scaling (Qt 6 handles this automatically, but we set it for good measure)
    try:
        QApplication.setHighDpiScaleFactorRoundingPolicy(
            Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
        )
    except AttributeError:
        pass

    app = QApplication(sys.argv)
    apply_theme(app)

    window = SolarMiningDashboard()
    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
