# gui/widgets.py
"""Custom widgets for the dashboard."""

import sys
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QFrame,
    QGridLayout, QProgressBar, QSizePolicy
)
from PySide6.QtCore import Qt, Signal, Property, QPropertyAnimation, QEasingCurve
from PySide6.QtGui import QPainter, QColor, QPen, QBrush, QLinearGradient, QFont
import math

from .theme import DarkTheme


def get_system_font(size: int = 10, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    """Get a system-appropriate font."""
    if sys.platform == "darwin":
        font = QFont(".AppleSystemUIFont", size)
    elif sys.platform == "win32":
        font = QFont("Segoe UI", size)
    else:
        font = QFont("Sans", size)
    font.setWeight(weight)
    return font


class StatusCard(QFrame):
    """A card displaying a single metric with label, value, and optional trend."""

    def __init__(
        self,
        title: str,
        unit: str = "",
        icon: str = "",
        color: str = DarkTheme.ACCENT_BLUE,
        parent=None
    ):
        super().__init__(parent)
        self.setObjectName("cardFrame")
        self.color = color
        self._value = 0.0
        self._trend = 0.0

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(2)

        # Header row
        header_layout = QHBoxLayout()
        header_layout.setSpacing(4)

        if icon:
            icon_label = QLabel(icon)
            icon_label.setStyleSheet(f"font-size: 14px; color: {color};")
            header_layout.addWidget(icon_label)

        title_label = QLabel(title)
        title_label.setStyleSheet(f"font-size: 11px; color: {DarkTheme.TEXT_SECONDARY}; font-weight: 500;")
        header_layout.addWidget(title_label)
        header_layout.addStretch()

        self.trend_label = QLabel("")
        self.trend_label.setStyleSheet(f"font-size: 10px;")
        header_layout.addWidget(self.trend_label)

        layout.addLayout(header_layout)

        # Value row
        value_layout = QHBoxLayout()
        value_layout.setSpacing(2)

        self.value_label = QLabel("--")
        self.value_label.setStyleSheet(f"font-size: 20px; font-weight: 700; color: {color};")
        value_layout.addWidget(self.value_label)

        if unit:
            unit_label = QLabel(unit)
            unit_label.setStyleSheet(f"font-size: 11px; color: {DarkTheme.TEXT_SECONDARY}; padding-top: 4px;")
            value_layout.addWidget(unit_label)

        value_layout.addStretch()
        layout.addLayout(value_layout)

        # Use size policy for flexibility
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(100)
        self.setFixedHeight(70)

    def set_value(self, value: float, decimals: int = 1, trend: float = None):
        """Update the displayed value."""
        self._value = value
        if decimals == 0:
            self.value_label.setText(f"{int(value)}")
        else:
            self.value_label.setText(f"{value:.{decimals}f}")

        if trend is not None:
            self._trend = trend
            if trend > 0.1:
                self.trend_label.setText(f"+{trend:.1f}")
                self.trend_label.setStyleSheet(f"font-size: 11px; color: {DarkTheme.ACCENT_GREEN};")
            elif trend < -0.1:
                self.trend_label.setText(f"{trend:.1f}")
                self.trend_label.setStyleSheet(f"font-size: 11px; color: {DarkTheme.ACCENT_RED};")
            else:
                self.trend_label.setText("")


class GaugeWidget(QWidget):
    """A circular gauge for displaying percentage values."""

    def __init__(
        self,
        title: str = "",
        min_val: float = 0,
        max_val: float = 100,
        unit: str = "%",
        colors: list = None,
        parent=None
    ):
        super().__init__(parent)
        self.title = title
        self.min_val = min_val
        self.max_val = max_val
        self.unit = unit
        self.colors = colors or [DarkTheme.ACCENT_GREEN]
        self._value = min_val
        self._animated_value = min_val

        self.setMinimumSize(90, 110)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        # Animation
        self._animation = QPropertyAnimation(self, b"animated_value")
        self._animation.setDuration(300)
        self._animation.setEasingCurve(QEasingCurve.Type.OutCubic)

    def get_animated_value(self):
        return self._animated_value

    def set_animated_value(self, val):
        self._animated_value = val
        self.update()

    animated_value = Property(float, get_animated_value, set_animated_value)

    def set_value(self, value: float):
        """Set the gauge value with animation."""
        self._value = max(self.min_val, min(self.max_val, value))
        self._animation.stop()
        self._animation.setStartValue(self._animated_value)
        self._animation.setEndValue(self._value)
        self._animation.start()

    def get_color_for_value(self, value: float) -> QColor:
        """Get interpolated color based on value."""
        if len(self.colors) == 1:
            return QColor(self.colors[0])

        normalized = (value - self.min_val) / (self.max_val - self.min_val)
        normalized = max(0, min(1, normalized))

        if len(self.colors) == 2:
            idx = normalized
            c1 = QColor(self.colors[0])
            c2 = QColor(self.colors[1])
        else:
            segment = normalized * (len(self.colors) - 1)
            idx = segment - int(segment)
            c1 = QColor(self.colors[int(segment)])
            c2 = QColor(self.colors[min(int(segment) + 1, len(self.colors) - 1)])

        r = int(c1.red() + (c2.red() - c1.red()) * idx)
        g = int(c1.green() + (c2.green() - c1.green()) * idx)
        b = int(c1.blue() + (c2.blue() - c1.blue()) * idx)
        return QColor(r, g, b)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        width = self.width()
        height = self.height()

        # Reserve space for title
        title_height = 18 if self.title else 0
        available_height = height - title_height

        # Calculate gauge size to fit
        size = min(width, available_height) - 8
        x = (width - size) // 2
        y = 4

        # Arc thickness scales with size
        arc_width = max(6, size // 12)

        # Draw background arc
        pen = QPen(QColor(DarkTheme.BG_LIGHT))
        pen.setWidth(arc_width)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)

        margin = arc_width + 2
        arc_rect = (x + margin, y + margin, size - margin * 2, size - margin * 2)
        painter.drawArc(*arc_rect, 225 * 16, -270 * 16)

        # Draw value arc
        normalized = (self._animated_value - self.min_val) / (self.max_val - self.min_val)
        angle = -270 * normalized

        color = self.get_color_for_value(self._animated_value)
        pen.setColor(color)
        painter.setPen(pen)
        painter.drawArc(*arc_rect, 225 * 16, int(angle * 16))

        # Draw value text - scale font with size
        painter.setPen(QColor(DarkTheme.TEXT_PRIMARY))
        font_size = max(10, size // 6)
        font = get_system_font(font_size, QFont.Weight.Bold)
        painter.setFont(font)

        if self._animated_value >= 100 or self._animated_value == int(self._animated_value):
            value_text = f"{int(self._animated_value)}"
        else:
            value_text = f"{self._animated_value:.1f}"

        # Center text in gauge
        center_y = y + size // 2 - font_size // 2
        text_rect = (x, center_y - 4, size, font_size + 8)
        painter.drawText(*text_rect, Qt.AlignmentFlag.AlignCenter, value_text)

        # Draw unit below value
        unit_font_size = max(8, size // 10)
        font = get_system_font(unit_font_size, QFont.Weight.Normal)
        painter.setFont(font)
        painter.setPen(QColor(DarkTheme.TEXT_SECONDARY))
        unit_rect = (x, center_y + font_size - 2, size, unit_font_size + 4)
        painter.drawText(*unit_rect, Qt.AlignmentFlag.AlignCenter, self.unit)

        # Draw title at bottom
        if self.title:
            title_font_size = max(8, min(10, size // 9))
            font = get_system_font(title_font_size, QFont.Weight.Normal)
            painter.setFont(font)
            painter.setPen(QColor(DarkTheme.TEXT_SECONDARY))
            title_rect = (0, height - title_height, width, title_height)
            painter.drawText(*title_rect, Qt.AlignmentFlag.AlignCenter, self.title)


class MinerCard(QFrame):
    """Compact card showing individual miner status."""

    STATUS_COLORS = {
        "OFF": DarkTheme.STATUS_OFF,
        "STARTING": DarkTheme.STATUS_STARTING,
        "RUNNING": DarkTheme.STATUS_ON,
        "STOPPING": DarkTheme.STATUS_WARNING,
        "VOLT_LIMITED": DarkTheme.STATUS_ERROR,
        "PWR_LIMITED": DarkTheme.STATUS_WARNING,
        "THERMAL_LIMITED": DarkTheme.ACCENT_ORANGE,
        "ERROR": DarkTheme.STATUS_ERROR,
    }

    def __init__(self, miner_id: int, parent=None):
        super().__init__(parent)
        self.miner_id = miner_id
        self.setObjectName("cardFrame")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 4, 6, 4)
        layout.setSpacing(2)

        # Header - ID and status indicator
        header = QHBoxLayout()
        header.setSpacing(4)
        self.id_label = QLabel(f"#{miner_id + 1}")
        self.id_label.setStyleSheet(f"font-weight: 600; font-size: 10px; color: {DarkTheme.TEXT_SECONDARY};")
        header.addWidget(self.id_label)

        self.status_indicator = QLabel("")
        self.status_indicator.setFixedSize(6, 6)
        self.status_indicator.setStyleSheet(f"background-color: {DarkTheme.STATUS_OFF}; border-radius: 3px;")
        header.addWidget(self.status_indicator)
        header.addStretch()

        layout.addLayout(header)

        # Metrics - power and hashrate on one line
        metrics = QHBoxLayout()
        metrics.setSpacing(4)

        self.power_label = QLabel("0.0")
        self.power_label.setStyleSheet(f"font-size: 11px; font-weight: 600; color: {DarkTheme.CHART_LOAD};")
        metrics.addWidget(self.power_label)

        self.hash_label = QLabel("0")
        self.hash_label.setStyleSheet(f"font-size: 11px; font-weight: 600; color: {DarkTheme.CHART_HASH};")
        metrics.addWidget(self.hash_label)
        metrics.addStretch()

        layout.addLayout(metrics)

        # Temperature only (efficiency hidden for compactness)
        self.temp_label = QLabel("--°C")
        self.temp_label.setStyleSheet(f"font-size: 10px; color: {DarkTheme.TEXT_SECONDARY};")
        layout.addWidget(self.temp_label)

        # Startup progress bar (hidden when not starting)
        self.progress_bar = QProgressBar()
        self.progress_bar.setMaximumHeight(3)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.hide()
        layout.addWidget(self.progress_bar)

        # Flexible size
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(70)
        self.setFixedHeight(58)

    def update_status(
        self,
        status: str,
        power_kw: float,
        hashrate_ths: float,
        temp_c: float,
        efficiency_jth: float,
        startup_progress: float = 1.0
    ):
        """Update the miner card display."""
        # Status indicator color
        color = self.STATUS_COLORS.get(status, DarkTheme.STATUS_OFF)
        self.status_indicator.setStyleSheet(f"background-color: {color}; border-radius: 3px;")

        # Metrics - compact format
        self.power_label.setText(f"{power_kw:.1f}kW")
        self.hash_label.setText(f"{hashrate_ths:.0f}TH")

        # Temperature with color coding
        if temp_c > 85:
            temp_color = DarkTheme.ACCENT_RED
        elif temp_c > 75:
            temp_color = DarkTheme.ACCENT_ORANGE
        else:
            temp_color = DarkTheme.TEXT_SECONDARY
        self.temp_label.setText(f"{temp_c:.0f}°C")
        self.temp_label.setStyleSheet(f"font-size: 10px; color: {temp_color};")

        # Startup progress
        if status == "STARTING" and startup_progress < 1.0:
            self.progress_bar.setValue(int(startup_progress * 100))
            self.progress_bar.show()
        else:
            self.progress_bar.hide()


class WeatherIndicator(QWidget):
    """Visual weather/cloud indicator."""

    WEATHER_ICONS = {
        "CLEAR": "",
        "clear": "",
        "PARTLY_CLOUDY": "",
        "partly_cloudy": "",
        "OVERCAST": "",
        "overcast": "",
        "STORMY": "",
        "stormy": "",
    }

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)

        # Weather icon and name in a row
        top_row = QHBoxLayout()
        self.icon_label = QLabel("")
        self.icon_label.setStyleSheet("font-size: 24px;")
        top_row.addWidget(self.icon_label)

        self.weather_label = QLabel("Clear")
        self.weather_label.setStyleSheet(f"font-size: 11px; color: {DarkTheme.TEXT_PRIMARY}; font-weight: 500;")
        top_row.addWidget(self.weather_label)
        top_row.addStretch()
        layout.addLayout(top_row)

        # Cloud coverage bar
        coverage_layout = QHBoxLayout()
        coverage_layout.setSpacing(4)
        cov_label = QLabel("Cov:")
        cov_label.setStyleSheet(f"font-size: 10px; color: {DarkTheme.TEXT_SECONDARY};")
        coverage_layout.addWidget(cov_label)
        self.coverage_bar = QProgressBar()
        self.coverage_bar.setMaximumHeight(6)
        self.coverage_bar.setTextVisible(False)
        self.coverage_bar.setStyleSheet(f"""
            QProgressBar {{ background-color: {DarkTheme.BG_LIGHT}; border-radius: 3px; }}
            QProgressBar::chunk {{ background-color: {DarkTheme.TEXT_SECONDARY}; border-radius: 3px; }}
        """)
        coverage_layout.addWidget(self.coverage_bar)
        self.coverage_label = QLabel("0%")
        self.coverage_label.setStyleSheet(f"font-size: 10px; color: {DarkTheme.TEXT_SECONDARY};")
        self.coverage_label.setMinimumWidth(30)
        coverage_layout.addWidget(self.coverage_label)
        layout.addLayout(coverage_layout)

        # Predictions - compact grid
        pred_layout = QGridLayout()
        pred_layout.setSpacing(2)

        lbl_1m = QLabel("1m:")
        lbl_1m.setStyleSheet(f"font-size: 10px; color: {DarkTheme.TEXT_SECONDARY};")
        pred_layout.addWidget(lbl_1m, 0, 0)
        self.pred_1m_label = QLabel("0%")
        self.pred_1m_label.setStyleSheet(f"font-size: 10px; font-weight: 500;")
        pred_layout.addWidget(self.pred_1m_label, 0, 1)

        lbl_5m = QLabel("5m:")
        lbl_5m.setStyleSheet(f"font-size: 10px; color: {DarkTheme.TEXT_SECONDARY};")
        pred_layout.addWidget(lbl_5m, 0, 2)
        self.pred_5m_label = QLabel("0%")
        self.pred_5m_label.setStyleSheet(f"font-size: 10px; font-weight: 500;")
        pred_layout.addWidget(self.pred_5m_label, 0, 3)

        lbl_conf = QLabel("Conf:")
        lbl_conf.setStyleSheet(f"font-size: 10px; color: {DarkTheme.TEXT_SECONDARY};")
        pred_layout.addWidget(lbl_conf, 1, 0)
        self.confidence_label = QLabel("--")
        self.confidence_label.setStyleSheet(f"font-size: 10px; font-weight: 500;")
        pred_layout.addWidget(self.confidence_label, 1, 1, 1, 3)

        layout.addLayout(pred_layout)

        self.setMinimumWidth(130)

    def update_weather(
        self,
        pattern: str,
        coverage: float,
        pred_1min: float,
        pred_5min: float,
        confidence: float
    ):
        """Update weather display."""
        icon = self.WEATHER_ICONS.get(pattern, "")
        self.icon_label.setText(icon)

        # Format pattern name - compact
        name = pattern.replace("_", " ").title()
        if len(name) > 10:
            name = name[:8] + ".."
        self.weather_label.setText(name)

        # Coverage
        self.coverage_bar.setValue(int(coverage * 100))
        self.coverage_label.setText(f"{coverage:.0%}")

        # Predictions
        self.pred_1m_label.setText(f"{pred_1min:.0%}")
        self.pred_5m_label.setText(f"{pred_5min:.0%}")

        # Prediction direction indicator
        if pred_1min > coverage + 0.1:
            self.pred_1m_label.setStyleSheet(f"font-size: 10px; font-weight: 500; color: {DarkTheme.ACCENT_RED};")
        elif pred_1min < coverage - 0.1:
            self.pred_1m_label.setStyleSheet(f"font-size: 10px; font-weight: 500; color: {DarkTheme.ACCENT_GREEN};")
        else:
            self.pred_1m_label.setStyleSheet(f"font-size: 10px; font-weight: 500; color: {DarkTheme.TEXT_PRIMARY};")

        self.confidence_label.setText(f"{confidence:.0%}")


class VerticalBar(QWidget):
    """Vertical bar indicator for quick value display."""

    def __init__(
        self,
        label: str = "",
        min_val: float = 0,
        max_val: float = 100,
        unit: str = "",
        color: str = DarkTheme.ACCENT_BLUE,
        parent=None
    ):
        super().__init__(parent)
        self.label = label
        self.min_val = min_val
        self.max_val = max_val
        self.unit = unit
        self.color = color
        self._value = min_val

        self.setMinimumSize(50, 100)

    def set_value(self, value: float):
        self._value = max(self.min_val, min(self.max_val, value))
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        width = self.width()
        height = self.height()
        bar_width = 20
        bar_height = height - 40
        x = (width - bar_width) // 2
        y = 10

        # Background
        painter.setBrush(QColor(DarkTheme.BG_LIGHT))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRoundedRect(x, y, bar_width, bar_height, 4, 4)

        # Value bar
        normalized = (self._value - self.min_val) / (self.max_val - self.min_val)
        fill_height = int(bar_height * normalized)
        painter.setBrush(QColor(self.color))
        painter.drawRoundedRect(x, y + bar_height - fill_height, bar_width, fill_height, 4, 4)

        # Value text
        painter.setPen(QColor(DarkTheme.TEXT_PRIMARY))
        font = get_system_font(10, QFont.Weight.Bold)
        painter.setFont(font)
        value_text = f"{self._value:.0f}"
        painter.drawText(0, height - 25, width, 15, Qt.AlignmentFlag.AlignCenter, value_text)

        # Label
        font.setPointSize(9)
        font.setWeight(QFont.Weight.Normal)
        painter.setFont(font)
        painter.setPen(QColor(DarkTheme.TEXT_SECONDARY))
        painter.drawText(0, height - 12, width, 12, Qt.AlignmentFlag.AlignCenter, self.label)
