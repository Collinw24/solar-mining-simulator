# gui/theme.py
"""Dark theme and styling for the dashboard."""

from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QPalette, QColor, QFont
from PySide6.QtCore import Qt


class DarkTheme:
    """Color palette for dark dashboard theme."""

    # Background colors
    BG_DARKEST = "#0d1117"      # Main background
    BG_DARK = "#161b22"         # Card background
    BG_MEDIUM = "#21262d"       # Input fields, hover
    BG_LIGHT = "#30363d"        # Borders, dividers

    # Text colors
    TEXT_PRIMARY = "#e6edf3"    # Main text
    TEXT_SECONDARY = "#8b949e"  # Secondary text
    TEXT_MUTED = "#6e7681"      # Muted text

    # Accent colors
    ACCENT_BLUE = "#58a6ff"     # Primary accent
    ACCENT_GREEN = "#3fb950"    # Success, positive
    ACCENT_YELLOW = "#d29922"   # Warning, solar
    ACCENT_ORANGE = "#db6d28"   # Caution
    ACCENT_RED = "#f85149"      # Error, critical
    ACCENT_PURPLE = "#a371f7"   # Special

    # Status colors
    STATUS_ON = "#3fb950"       # Running, online
    STATUS_OFF = "#6e7681"      # Off, idle
    STATUS_WARNING = "#d29922"  # Warning state
    STATUS_ERROR = "#f85149"    # Error state
    STATUS_STARTING = "#58a6ff" # Starting up

    # Chart colors
    CHART_SOLAR = "#f0c000"     # Solar power
    CHART_LOAD = "#f85149"      # Load/consumption
    CHART_BATTERY = "#3fb950"   # Battery
    CHART_HASH = "#58a6ff"      # Hashrate
    CHART_TEMP = "#ff7b72"      # Temperature
    CHART_EFFICIENCY = "#a371f7" # Efficiency

    # Gradients for gauges
    SOC_GRADIENT = ["#f85149", "#d29922", "#3fb950"]  # Low to high
    TEMP_GRADIENT = ["#3fb950", "#d29922", "#f85149"]  # Cool to hot


DARK_STYLESHEET = f"""
QWidget {{
    background-color: {DarkTheme.BG_DARKEST};
    color: {DarkTheme.TEXT_PRIMARY};
    font-size: 13px;
}}

QMainWindow {{
    background-color: {DarkTheme.BG_DARKEST};
}}

/* Group boxes */
QGroupBox {{
    background-color: {DarkTheme.BG_DARK};
    border: 1px solid {DarkTheme.BG_LIGHT};
    border-radius: 8px;
    margin-top: 16px;
    padding: 12px;
    font-weight: 600;
}}

QGroupBox::title {{
    subcontrol-origin: margin;
    subcontrol-position: top left;
    padding: 4px 12px;
    background-color: {DarkTheme.BG_DARK};
    border: 1px solid {DarkTheme.BG_LIGHT};
    border-radius: 4px;
    color: {DarkTheme.TEXT_PRIMARY};
}}

/* Buttons */
QPushButton {{
    background-color: {DarkTheme.BG_MEDIUM};
    border: 1px solid {DarkTheme.BG_LIGHT};
    border-radius: 6px;
    padding: 8px 16px;
    font-weight: 500;
    min-height: 20px;
}}

QPushButton:hover {{
    background-color: {DarkTheme.BG_LIGHT};
    border-color: {DarkTheme.ACCENT_BLUE};
}}

QPushButton:pressed {{
    background-color: {DarkTheme.BG_DARK};
}}

QPushButton:disabled {{
    background-color: {DarkTheme.BG_DARK};
    color: {DarkTheme.TEXT_MUTED};
}}

QPushButton#startButton {{
    background-color: #238636;
    border-color: #2ea043;
}}

QPushButton#startButton:hover {{
    background-color: #2ea043;
}}

QPushButton#stopButton {{
    background-color: #9e6a03;
    border-color: #bb8009;
}}

QPushButton#stopButton:hover {{
    background-color: #bb8009;
}}

QPushButton#resetButton {{
    background-color: #b62324;
    border-color: #da3633;
}}

QPushButton#resetButton:hover {{
    background-color: #da3633;
}}

/* Line edits */
QLineEdit {{
    background-color: {DarkTheme.BG_MEDIUM};
    border: 1px solid {DarkTheme.BG_LIGHT};
    border-radius: 6px;
    padding: 6px 10px;
    selection-background-color: {DarkTheme.ACCENT_BLUE};
}}

QLineEdit:focus {{
    border-color: {DarkTheme.ACCENT_BLUE};
}}

QLineEdit:disabled {{
    background-color: {DarkTheme.BG_DARK};
    color: {DarkTheme.TEXT_MUTED};
}}

/* Combo boxes */
QComboBox {{
    background-color: {DarkTheme.BG_MEDIUM};
    border: 1px solid {DarkTheme.BG_LIGHT};
    border-radius: 6px;
    padding: 6px 10px;
    min-height: 20px;
}}

QComboBox:hover {{
    border-color: {DarkTheme.ACCENT_BLUE};
}}

QComboBox::drop-down {{
    border: none;
    width: 20px;
}}

QComboBox::down-arrow {{
    image: none;
    border-left: 5px solid transparent;
    border-right: 5px solid transparent;
    border-top: 6px solid {DarkTheme.TEXT_SECONDARY};
    margin-right: 8px;
}}

QComboBox QAbstractItemView {{
    background-color: {DarkTheme.BG_MEDIUM};
    border: 1px solid {DarkTheme.BG_LIGHT};
    selection-background-color: {DarkTheme.ACCENT_BLUE};
}}

/* Sliders */
QSlider::groove:horizontal {{
    background-color: {DarkTheme.BG_LIGHT};
    height: 6px;
    border-radius: 3px;
}}

QSlider::handle:horizontal {{
    background-color: {DarkTheme.ACCENT_BLUE};
    width: 16px;
    height: 16px;
    margin: -5px 0;
    border-radius: 8px;
}}

QSlider::handle:horizontal:hover {{
    background-color: #79c0ff;
}}

/* Scroll areas */
QScrollArea {{
    background-color: transparent;
    border: none;
}}

QScrollBar:vertical {{
    background-color: {DarkTheme.BG_DARK};
    width: 12px;
    border-radius: 6px;
}}

QScrollBar::handle:vertical {{
    background-color: {DarkTheme.BG_LIGHT};
    border-radius: 6px;
    min-height: 30px;
}}

QScrollBar::handle:vertical:hover {{
    background-color: {DarkTheme.TEXT_MUTED};
}}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}

QScrollBar:horizontal {{
    background-color: {DarkTheme.BG_DARK};
    height: 12px;
    border-radius: 6px;
}}

QScrollBar::handle:horizontal {{
    background-color: {DarkTheme.BG_LIGHT};
    border-radius: 6px;
    min-width: 30px;
}}

/* Labels */
QLabel {{
    background-color: transparent;
}}

QLabel#headerLabel {{
    font-size: 24px;
    font-weight: 700;
    color: {DarkTheme.TEXT_PRIMARY};
}}

QLabel#subheaderLabel {{
    font-size: 11px;
    color: {DarkTheme.TEXT_SECONDARY};
}}

QLabel#valueLabel {{
    font-size: 28px;
    font-weight: 700;
}}

QLabel#unitLabel {{
    font-size: 14px;
    color: {DarkTheme.TEXT_SECONDARY};
}}

QLabel#statusLabel {{
    font-size: 12px;
    font-weight: 600;
    padding: 4px 8px;
    border-radius: 4px;
}}

/* Tab widget */
QTabWidget::pane {{
    background-color: {DarkTheme.BG_DARK};
    border: 1px solid {DarkTheme.BG_LIGHT};
    border-radius: 8px;
}}

QTabBar::tab {{
    background-color: {DarkTheme.BG_MEDIUM};
    border: 1px solid {DarkTheme.BG_LIGHT};
    border-bottom: none;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    padding: 8px 16px;
    margin-right: 2px;
}}

QTabBar::tab:selected {{
    background-color: {DarkTheme.BG_DARK};
    border-bottom: 2px solid {DarkTheme.ACCENT_BLUE};
}}

QTabBar::tab:hover:!selected {{
    background-color: {DarkTheme.BG_LIGHT};
}}

/* Progress bars */
QProgressBar {{
    background-color: {DarkTheme.BG_LIGHT};
    border-radius: 4px;
    height: 8px;
    text-align: center;
}}

QProgressBar::chunk {{
    background-color: {DarkTheme.ACCENT_GREEN};
    border-radius: 4px;
}}

/* Frames */
QFrame#cardFrame {{
    background-color: {DarkTheme.BG_DARK};
    border: 1px solid {DarkTheme.BG_LIGHT};
    border-radius: 8px;
}}

QFrame#divider {{
    background-color: {DarkTheme.BG_LIGHT};
    max-height: 1px;
}}

/* Tool tips */
QToolTip {{
    background-color: {DarkTheme.BG_MEDIUM};
    border: 1px solid {DarkTheme.BG_LIGHT};
    border-radius: 4px;
    padding: 6px;
    color: {DarkTheme.TEXT_PRIMARY};
}}
"""


def apply_theme(app: QApplication):
    """Apply the dark theme to the application."""
    app.setStyleSheet(DARK_STYLESHEET)

    # Set application font - use system default for cross-platform compatibility
    import sys
    if sys.platform == "darwin":
        font = QFont(".AppleSystemUIFont", 10)
    elif sys.platform == "win32":
        font = QFont("Segoe UI", 10)
    else:
        font = QFont("Sans", 10)
    app.setFont(font)
