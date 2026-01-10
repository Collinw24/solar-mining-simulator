# gui/app.py
"""Main dashboard application for the solar mining simulator."""

import sys
from typing import Optional, List, Dict
from functools import partial

from PySide6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QLabel, QPushButton, QSlider, QComboBox, QGroupBox, QFrame,
    QScrollArea, QSplitter, QSpinBox, QDoubleSpinBox, QCheckBox,
    QTabWidget, QSizePolicy, QApplication
)
from PySide6.QtCore import Qt, QTimer, Signal, Slot
from PySide6.QtGui import QFont

from .theme import DarkTheme, apply_theme
from .widgets import (
    StatusCard, GaugeWidget, MinerCard, WeatherIndicator, VerticalBar
)
from .charts import ChartPanel, ChartConfig

from simulation_v2 import EnhancedSimulator, EnhancedSimulationState
from controller_v2 import CONTROLLER_MAP_V2, get_controller_v2
from models.miner import MinerStatus


class ControlPanel(QGroupBox):
    """Control panel for simulation parameters."""

    # Signals
    start_requested = Signal()
    stop_requested = Signal()
    reset_requested = Signal()
    speed_changed = Signal(float)
    param_changed = Signal(str, object)

    def __init__(self, parent=None):
        super().__init__("Controls", parent)

        layout = QVBoxLayout(self)
        layout.setSpacing(12)

        # Control buttons
        btn_layout = QHBoxLayout()

        self.start_btn = QPushButton("Start")
        self.start_btn.setObjectName("startButton")
        self.start_btn.clicked.connect(self.start_requested.emit)
        btn_layout.addWidget(self.start_btn)

        self.stop_btn = QPushButton("Pause")
        self.stop_btn.setObjectName("stopButton")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self.stop_requested.emit)
        btn_layout.addWidget(self.stop_btn)

        self.reset_btn = QPushButton("Reset")
        self.reset_btn.setObjectName("resetButton")
        self.reset_btn.clicked.connect(self.reset_requested.emit)
        btn_layout.addWidget(self.reset_btn)

        layout.addLayout(btn_layout)

        # Speed control
        speed_group = QHBoxLayout()
        speed_group.addWidget(QLabel("Speed:"))

        self.speed_slider = QSlider(Qt.Orientation.Horizontal)
        self.speed_slider.setMinimum(1)
        self.speed_slider.setMaximum(100)
        self.speed_slider.setValue(10)
        self.speed_slider.valueChanged.connect(self._on_speed_changed)
        speed_group.addWidget(self.speed_slider)

        self.speed_label = QLabel("1.0x")
        self.speed_label.setMinimumWidth(50)
        speed_group.addWidget(self.speed_label)

        layout.addLayout(speed_group)

        # Controller selection
        ctrl_layout = QHBoxLayout()
        ctrl_layout.addWidget(QLabel("Controller:"))

        self.controller_combo = QComboBox()
        self.controller_combo.addItems(list(CONTROLLER_MAP_V2.keys()))
        self.controller_combo.currentTextChanged.connect(
            lambda v: self.param_changed.emit("controller", v)
        )
        ctrl_layout.addWidget(self.controller_combo)

        layout.addLayout(ctrl_layout)

        # Divider
        divider = QFrame()
        divider.setObjectName("divider")
        divider.setFrameShape(QFrame.Shape.HLine)
        layout.addWidget(divider)

        # Parameters grid
        params_layout = QGridLayout()
        params_layout.setColumnStretch(1, 1)

        # Number of miners
        params_layout.addWidget(QLabel("Miners:"), 0, 0)
        self.miners_spin = QSpinBox()
        self.miners_spin.setRange(1, 50)
        self.miners_spin.setValue(20)
        self.miners_spin.valueChanged.connect(
            lambda v: self.param_changed.emit("num_miners", v)
        )
        params_layout.addWidget(self.miners_spin, 0, 1)

        # Max solar
        params_layout.addWidget(QLabel("Max Solar (kW):"), 1, 0)
        self.solar_spin = QSpinBox()
        self.solar_spin.setRange(10, 200)
        self.solar_spin.setValue(60)
        self.solar_spin.valueChanged.connect(
            lambda v: self.param_changed.emit("max_solar", v)
        )
        params_layout.addWidget(self.solar_spin, 1, 1)

        # Day length
        params_layout.addWidget(QLabel("Day Length (s):"), 2, 0)
        self.day_spin = QSpinBox()
        self.day_spin.setRange(60, 3600)
        self.day_spin.setValue(180)
        self.day_spin.setSingleStep(30)
        self.day_spin.valueChanged.connect(
            lambda v: self.param_changed.emit("day_length", v)
        )
        params_layout.addWidget(self.day_spin, 2, 1)

        # Battery capacity
        params_layout.addWidget(QLabel("Battery (kWh):"), 3, 0)
        self.battery_spin = QSpinBox()
        self.battery_spin.setRange(5, 100)
        self.battery_spin.setValue(20)
        self.battery_spin.valueChanged.connect(
            lambda v: self.param_changed.emit("battery_capacity", v)
        )
        params_layout.addWidget(self.battery_spin, 3, 1)

        layout.addLayout(params_layout)

        # Feature toggles
        toggle_layout = QVBoxLayout()

        self.clouds_check = QCheckBox("Enable Clouds")
        self.clouds_check.setChecked(True)
        self.clouds_check.toggled.connect(
            lambda v: self.param_changed.emit("enable_clouds", v)
        )
        toggle_layout.addWidget(self.clouds_check)

        self.thermal_check = QCheckBox("Enable Thermal")
        self.thermal_check.setChecked(True)
        self.thermal_check.toggled.connect(
            lambda v: self.param_changed.emit("enable_thermal", v)
        )
        toggle_layout.addWidget(self.thermal_check)

        self.inverter_check = QCheckBox("Inverter Losses")
        self.inverter_check.setChecked(True)
        self.inverter_check.toggled.connect(
            lambda v: self.param_changed.emit("enable_inverter", v)
        )
        toggle_layout.addWidget(self.inverter_check)

        layout.addLayout(toggle_layout)
        layout.addStretch()

    def _on_speed_changed(self, value):
        speed = value / 10.0
        self.speed_label.setText(f"{speed:.1f}x")
        self.speed_changed.emit(speed)

    def set_running(self, running: bool):
        """Update button states based on running state."""
        self.start_btn.setEnabled(not running)
        self.stop_btn.setEnabled(running)
        self.start_btn.setText("Resume" if not running else "Start")


class MetricsBar(QWidget):
    """Horizontal bar of key metric cards."""

    def __init__(self, parent=None):
        super().__init__(parent)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        # Solar power
        self.solar_card = StatusCard(
            "Solar Power", "kW", "",
            DarkTheme.CHART_SOLAR
        )
        layout.addWidget(self.solar_card)

        # Miner load
        self.load_card = StatusCard(
            "Miner Load", "kW", "",
            DarkTheme.CHART_LOAD
        )
        layout.addWidget(self.load_card)

        # Net power
        self.net_card = StatusCard(
            "Net Power", "kW", "",
            DarkTheme.ACCENT_BLUE
        )
        layout.addWidget(self.net_card)

        # Battery
        self.battery_card = StatusCard(
            "Battery", "%", "",
            DarkTheme.CHART_BATTERY
        )
        layout.addWidget(self.battery_card)

        # Hashrate
        self.hash_card = StatusCard(
            "Hashrate", "TH/s", "",
            DarkTheme.CHART_HASH
        )
        layout.addWidget(self.hash_card)

        # Efficiency
        self.eff_card = StatusCard(
            "Efficiency", "J/TH", "",
            DarkTheme.CHART_EFFICIENCY
        )
        layout.addWidget(self.eff_card)

        # Active miners
        self.miners_card = StatusCard(
            "Active Miners", "", "",
            DarkTheme.ACCENT_GREEN
        )
        layout.addWidget(self.miners_card)

        layout.addStretch()

    def update_metrics(self, state: EnhancedSimulationState):
        """Update all metric cards."""
        self.solar_card.set_value(state.current_solar_kw)
        self.load_card.set_value(state.total_actual_power_kw)
        self.net_card.set_value(state.net_power_kw)
        self.battery_card.set_value(state.battery_soc * 100, decimals=0)
        self.hash_card.set_value(state.total_hashrate_ths, decimals=0)
        self.eff_card.set_value(state.average_efficiency_jth)
        self.miners_card.set_value(state.miners_on + state.miners_starting, decimals=0)


class GaugePanel(QGroupBox):
    """Panel with circular gauges for key metrics."""

    def __init__(self, parent=None):
        super().__init__("System Status", parent)

        layout = QGridLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        # Battery SoC gauge
        self.soc_gauge = GaugeWidget(
            title="Battery",
            min_val=0, max_val=100,
            unit="%",
            colors=DarkTheme.SOC_GRADIENT,
        )
        layout.addWidget(self.soc_gauge, 0, 0)

        # Temperature gauge
        self.temp_gauge = GaugeWidget(
            title="Chip Temp",
            min_val=20, max_val=100,
            unit="°C",
            colors=DarkTheme.TEMP_GRADIENT,
        )
        layout.addWidget(self.temp_gauge, 0, 1)

        # Inverter efficiency
        self.inverter_gauge = GaugeWidget(
            title="Inverter",
            min_val=80, max_val=100,
            unit="%",
            colors=[DarkTheme.ACCENT_RED, DarkTheme.ACCENT_YELLOW, DarkTheme.ACCENT_GREEN],
        )
        layout.addWidget(self.inverter_gauge, 1, 0)

        # Solar utilization
        self.util_gauge = GaugeWidget(
            title="Solar Use",
            min_val=0, max_val=100,
            unit="%",
            colors=[DarkTheme.ACCENT_BLUE],
        )
        layout.addWidget(self.util_gauge, 1, 1)

    def update_gauges(self, state: EnhancedSimulationState):
        """Update all gauges."""
        self.soc_gauge.set_value(state.battery_soc * 100)
        self.temp_gauge.set_value(state.max_chip_temp_c)
        self.inverter_gauge.set_value(state.inverter_efficiency * 100)

        # Solar utilization
        if state.current_solar_kw > 0.1:
            util = min(100, (state.total_load_kw / state.current_solar_kw) * 100)
        else:
            util = 0
        self.util_gauge.set_value(util)


class BatteryDetailPanel(QGroupBox):
    """Detailed battery information panel."""

    def __init__(self, parent=None):
        super().__init__("Battery Details", parent)

        layout = QGridLayout(self)
        layout.setSpacing(8)

        # Voltage
        layout.addWidget(QLabel("Voltage:"), 0, 0)
        self.voltage_label = QLabel("--")
        self.voltage_label.setStyleSheet(f"font-weight: 600; color: {DarkTheme.ACCENT_BLUE};")
        layout.addWidget(self.voltage_label, 0, 1)

        # Power flow
        layout.addWidget(QLabel("Power Flow:"), 1, 0)
        self.power_label = QLabel("--")
        layout.addWidget(self.power_label, 1, 1)

        # Energy
        layout.addWidget(QLabel("Energy:"), 2, 0)
        self.energy_label = QLabel("--")
        layout.addWidget(self.energy_label, 2, 1)

        # Health
        layout.addWidget(QLabel("Health:"), 3, 0)
        self.health_label = QLabel("--")
        layout.addWidget(self.health_label, 3, 1)

        # Cycles
        layout.addWidget(QLabel("Cycles:"), 4, 0)
        self.cycles_label = QLabel("--")
        layout.addWidget(self.cycles_label, 4, 1)

        # Temperature
        layout.addWidget(QLabel("Temperature:"), 5, 0)
        self.temp_label = QLabel("--")
        layout.addWidget(self.temp_label, 5, 1)

    def update_battery(self, state: EnhancedSimulationState):
        """Update battery display."""
        self.voltage_label.setText(f"{state.battery_voltage:.1f} V")

        # Power flow with color
        power = state.battery_power_kw
        if power > 0.1:
            self.power_label.setText(f"+{power:.2f} kW")
            self.power_label.setStyleSheet(f"font-weight: 600; color: {DarkTheme.ACCENT_GREEN};")
        elif power < -0.1:
            self.power_label.setText(f"{power:.2f} kW")
            self.power_label.setStyleSheet(f"font-weight: 600; color: {DarkTheme.ACCENT_RED};")
        else:
            self.power_label.setText("0.00 kW")
            self.power_label.setStyleSheet(f"font-weight: 600; color: {DarkTheme.TEXT_SECONDARY};")

        self.energy_label.setText(f"{state.battery_energy_kwh:.2f} / {state.battery_capacity_kwh:.1f} kWh")
        self.health_label.setText(f"{state.battery_health * 100:.1f}%")
        self.cycles_label.setText(f"{state.battery_cycles:.1f}")
        self.temp_label.setText(f"{state.battery_temp_c:.1f}°C")


class MinerFleetPanel(QGroupBox):
    """Panel showing all miner status cards."""

    def __init__(self, num_miners: int = 20, parent=None):
        super().__init__("Miner Fleet", parent)

        self.miner_cards: List[MinerCard] = []

        main_layout = QVBoxLayout(self)

        # Summary row
        summary_layout = QHBoxLayout()

        self.running_label = QLabel("Running: 0")
        self.running_label.setStyleSheet(f"color: {DarkTheme.STATUS_ON}; font-weight: 600;")
        summary_layout.addWidget(self.running_label)

        self.starting_label = QLabel("Starting: 0")
        self.starting_label.setStyleSheet(f"color: {DarkTheme.STATUS_STARTING}; font-weight: 600;")
        summary_layout.addWidget(self.starting_label)

        self.throttled_label = QLabel("Throttled: 0")
        self.throttled_label.setStyleSheet(f"color: {DarkTheme.ACCENT_ORANGE}; font-weight: 600;")
        summary_layout.addWidget(self.throttled_label)

        summary_layout.addStretch()
        main_layout.addLayout(summary_layout)

        # Scroll area for miner cards
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        scroll_widget = QWidget()
        self.grid_layout = QGridLayout(scroll_widget)
        self.grid_layout.setSpacing(8)

        scroll.setWidget(scroll_widget)
        main_layout.addWidget(scroll)

        self._create_miner_cards(num_miners)

    def _create_miner_cards(self, num_miners: int):
        """Create miner card widgets."""
        # Clear existing
        for card in self.miner_cards:
            card.deleteLater()
        self.miner_cards.clear()

        # Clear the grid layout
        while self.grid_layout.count():
            item = self.grid_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        # Create new cards in grid (dynamic columns based on count)
        cols = 6 if num_miners > 12 else 5
        for i in range(num_miners):
            card = MinerCard(i)
            row = i // cols
            col = i % cols
            self.grid_layout.addWidget(card, row, col)
            self.miner_cards.append(card)

    def update_num_miners(self, num_miners: int):
        """Update the number of miners displayed."""
        self._create_miner_cards(num_miners)

    def update_miners(self, miner_states: List):
        """Update all miner cards."""
        running = 0
        starting = 0
        throttled = 0

        for i, state in enumerate(miner_states):
            if i < len(self.miner_cards):
                self.miner_cards[i].update_status(
                    status=state.status.value,
                    power_kw=state.actual_power_kw,
                    hashrate_ths=state.hashrate_ths,
                    temp_c=state.chip_temp_c,
                    efficiency_jth=state.efficiency_jth,
                    startup_progress=state.startup_progress,
                )

                if state.status == MinerStatus.RUNNING:
                    running += 1
                elif state.status == MinerStatus.STARTING:
                    starting += 1
                if state.status == MinerStatus.THERMAL_LIMITED:
                    throttled += 1

        self.running_label.setText(f"Running: {running}")
        self.starting_label.setText(f"Starting: {starting}")
        self.throttled_label.setText(f"Throttled: {throttled}")


class StatusPanel(QWidget):
    """Combined status panel with gauges, weather, and battery."""

    def __init__(self, parent=None):
        super().__init__(parent)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        # Top row: Gauges
        self.gauges = GaugePanel()
        layout.addWidget(self.gauges)

        # Bottom row: Weather and Battery side by side
        bottom_row = QHBoxLayout()
        bottom_row.setSpacing(8)

        # Weather
        weather_group = QGroupBox("Weather")
        weather_layout = QVBoxLayout(weather_group)
        weather_layout.setContentsMargins(8, 8, 8, 8)
        self.weather = WeatherIndicator()
        weather_layout.addWidget(self.weather)
        bottom_row.addWidget(weather_group)

        # Battery
        self.battery = BatteryDetailPanel()
        bottom_row.addWidget(self.battery)

        layout.addLayout(bottom_row)

    def update_status(self, state: EnhancedSimulationState):
        """Update all status displays."""
        self.gauges.update_gauges(state)
        self.weather.update_weather(
            pattern=state.weather_pattern,
            coverage=state.cloud_coverage,
            pred_1min=state.predicted_coverage_1min,
            pred_5min=state.predicted_coverage_5min,
            confidence=state.prediction_confidence,
        )
        self.battery.update_battery(state)


class SolarMiningDashboard(QMainWindow):
    """Main dashboard window for the solar mining simulator."""

    def __init__(self):
        super().__init__()

        self.setWindowTitle("Solar Mining Simulator")
        self.setMinimumSize(1400, 900)

        # Initialize simulation
        self.simulator: Optional[EnhancedSimulator] = None
        self.controller = None
        self.is_running = False
        self.sim_speed = 1.0

        # Timer for simulation updates
        self.timer = QTimer()
        self.timer.timeout.connect(self._simulation_tick)
        self.base_tick_ms = 100

        # Build UI
        self._setup_ui()

        # Initialize simulator with default params
        self._init_simulator()

    def _setup_ui(self):
        """Build the main UI."""
        central = QWidget()
        self.setCentralWidget(central)

        main_layout = QHBoxLayout(central)
        main_layout.setContentsMargins(12, 12, 12, 12)
        main_layout.setSpacing(12)

        # Left sidebar with controls
        sidebar = QWidget()
        sidebar.setMaximumWidth(280)
        sidebar_layout = QVBoxLayout(sidebar)
        sidebar_layout.setContentsMargins(0, 0, 0, 0)

        # Header
        header = QLabel("Solar Mining Simulator")
        header.setObjectName("headerLabel")
        sidebar_layout.addWidget(header)

        subheader = QLabel("Real-time Power Management")
        subheader.setObjectName("subheaderLabel")
        sidebar_layout.addWidget(subheader)

        sidebar_layout.addSpacing(12)

        # Control panel
        self.controls = ControlPanel()
        self.controls.start_requested.connect(self._start_simulation)
        self.controls.stop_requested.connect(self._stop_simulation)
        self.controls.reset_requested.connect(self._reset_simulation)
        self.controls.speed_changed.connect(self._set_speed)
        self.controls.param_changed.connect(self._on_param_changed)
        sidebar_layout.addWidget(self.controls)

        # Time display
        time_group = QGroupBox("Simulation Time")
        time_layout = QVBoxLayout(time_group)

        self.time_label = QLabel("00:00:00")
        self.time_label.setStyleSheet(f"font-size: 24px; font-weight: 700; color: {DarkTheme.ACCENT_BLUE};")
        self.time_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        time_layout.addWidget(self.time_label)

        self.day_phase_label = QLabel("Day")
        self.day_phase_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        time_layout.addWidget(self.day_phase_label)

        sidebar_layout.addWidget(time_group)

        main_layout.addWidget(sidebar)

        # Main content area
        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(12)

        # Metrics bar at top
        self.metrics = MetricsBar()
        content_layout.addWidget(self.metrics)

        # Splitter for main panels
        splitter = QSplitter(Qt.Orientation.Vertical)

        # Top section: Status and miners
        top_widget = QWidget()
        top_layout = QHBoxLayout(top_widget)
        top_layout.setContentsMargins(0, 0, 0, 0)
        top_layout.setSpacing(12)

        # Status panel (gauges, weather, battery)
        self.status_panel = StatusPanel()
        self.status_panel.setMinimumWidth(350)
        self.status_panel.setMaximumWidth(450)
        top_layout.addWidget(self.status_panel)

        # Miner fleet
        self.miner_panel = MinerFleetPanel(20)
        top_layout.addWidget(self.miner_panel)

        top_layout.setStretch(0, 0)
        top_layout.setStretch(1, 1)

        splitter.addWidget(top_widget)

        # Bottom section: Charts
        self.charts = ChartPanel()
        splitter.addWidget(self.charts)

        splitter.setSizes([320, 450])
        splitter.setCollapsible(0, False)
        splitter.setCollapsible(1, False)

        content_layout.addWidget(splitter)
        main_layout.addWidget(content)

        main_layout.setStretch(0, 0)
        main_layout.setStretch(1, 1)

    def _init_simulator(self):
        """Initialize the simulator with current parameters."""
        self.simulator = EnhancedSimulator(
            num_miners=self.controls.miners_spin.value(),
            battery_capacity_kwh=self.controls.battery_spin.value(),
            max_solar_kw=self.controls.solar_spin.value(),
            day_length_seconds=self.controls.day_spin.value(),
            enable_clouds=self.controls.clouds_check.isChecked(),
            enable_thermal=self.controls.thermal_check.isChecked(),
            enable_inverter_losses=self.controls.inverter_check.isChecked(),
        )

        # Initialize controller
        controller_type = self.controls.controller_combo.currentText()
        self.controller = get_controller_v2(controller_type)

        # Initial UI update
        self._update_ui(self.simulator.state)

    @Slot()
    def _start_simulation(self):
        """Start or resume simulation."""
        if not self.is_running:
            self.is_running = True
            self.simulator.state.is_running = True
            self.controls.set_running(True)
            self.timer.start(self.base_tick_ms)

    @Slot()
    def _stop_simulation(self):
        """Pause simulation."""
        if self.is_running:
            self.is_running = False
            self.simulator.state.is_running = False
            self.controls.set_running(False)
            self.timer.stop()

    @Slot()
    def _reset_simulation(self):
        """Reset simulation to initial state."""
        self._stop_simulation()
        self._init_simulator()
        self.charts.clear_all()

    @Slot(float)
    def _set_speed(self, speed: float):
        """Set simulation speed multiplier."""
        self.sim_speed = speed

    @Slot(str, object)
    def _on_param_changed(self, param: str, value):
        """Handle parameter changes."""
        was_running = self.is_running
        self._stop_simulation()

        if param == "controller":
            self.controller = get_controller_v2(value)
        elif param == "num_miners":
            self.simulator.update_num_miners(value)
            self.miner_panel.update_num_miners(value)
        elif param == "max_solar":
            self.simulator.state.max_solar_kw = value
        elif param == "day_length":
            self.simulator.state.day_length_seconds = value
        elif param == "battery_capacity":
            # Need full reinit for battery
            self._init_simulator()
        elif param in ["enable_clouds", "enable_thermal", "enable_inverter"]:
            # Need full reinit for these
            self._init_simulator()

        if was_running:
            self._start_simulation()

    def _simulation_tick(self):
        """Execute one simulation tick."""
        if not self.simulator or not self.controller:
            return

        # Run multiple steps based on speed
        steps_per_tick = max(1, int(self.sim_speed))

        for _ in range(steps_per_tick):
            # Get controller decisions
            decisions = self.controller.get_decisions(self.simulator)

            # Step simulation
            state = self.simulator.step(decisions)

        # Update UI
        self._update_ui(state)

    def _update_ui(self, state: EnhancedSimulationState):
        """Update all UI elements with current state."""
        # Time display
        total_seconds = int(state.time_seconds)
        hours = total_seconds // 3600
        minutes = (total_seconds % 3600) // 60
        seconds = total_seconds % 60
        self.time_label.setText(f"{hours:02d}:{minutes:02d}:{seconds:02d}")

        # Day phase
        if self.simulator.is_night():
            self.day_phase_label.setText("Night")
            self.day_phase_label.setStyleSheet(f"color: {DarkTheme.ACCENT_PURPLE};")
        else:
            self.day_phase_label.setText("Day")
            self.day_phase_label.setStyleSheet(f"color: {DarkTheme.CHART_SOLAR};")

        # Metrics bar
        self.metrics.update_metrics(state)

        # Status panel
        self.status_panel.update_status(state)

        # Miner panel
        self.miner_panel.update_miners(self.simulator.get_miner_states())

        # Charts
        time = state.time_seconds

        self.charts.update_power(
            time=time,
            raw_solar=state.raw_solar_kw,
            solar=state.current_solar_kw,
            miner_load=state.total_actual_power_kw,
            base_load=state.base_load_kw,
            net=state.net_power_kw,
        )

        self.charts.update_battery(
            time=time,
            soc=state.battery_soc * 100,
            voltage=state.battery_voltage,
            power_flow=state.battery_power_kw,
        )

        self.charts.update_thermal(
            time=time,
            max_chip=state.max_chip_temp_c,
            container=state.container_temp_c,
            ambient=state.ambient_temp_c,
            battery=state.battery_temp_c,
        )

        self.charts.update_hashrate(
            time=time,
            hashrate=state.total_hashrate_ths,
            efficiency=state.average_efficiency_jth,
            active_miners=state.miners_on + state.miners_starting,
        )

    def closeEvent(self, event):
        """Handle window close."""
        self._stop_simulation()
        self.charts.force_update_all()
        super().closeEvent(event)


def run_dashboard():
    """Run the dashboard application."""
    app = QApplication.instance() or QApplication(sys.argv)
    apply_theme(app)

    window = SolarMiningDashboard()
    window.show()

    return app.exec()


if __name__ == "__main__":
    sys.exit(run_dashboard())
