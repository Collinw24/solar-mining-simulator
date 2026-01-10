# minesimulator/gui.py
import sys
import json
import os
import math
from typing import List, Tuple, Dict
from collections import deque
import numpy as np # For rolling average calculation
import traceback
import pandas as pd # Often used with Plotly, useful for rolling average

# --- Qt Imports ---
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QSlider, QLineEdit, QPushButton,
    QGroupBox, QFormLayout, QComboBox, QFileDialog, QMessageBox, QFrame,
    QScrollArea, QSizePolicy, QApplication
)
from PySide6.QtCore import QTimer, Qt, Slot, Signal, QUrl
from PySide6.QtGui import QPalette, QColor, QIntValidator, QDoubleValidator, QFont
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWebEngineCore import QWebEnginePage

# --- Plotly Import ---
import plotly.graph_objects as go
from plotly.utils import PlotlyJSONEncoder

# --- Simulation Imports ---
from simulation import Simulator, SimulationState, MinerState, INTERNAL_SIM_STEP_SECONDS # <-- Added INTERNAL_SIM_STEP_SECONDS
from controller import get_controller_decision, CONTROLLER_MAP
from utils import (
    DEFAULT_MAX_SOLAR_KW, DEFAULT_DAY_LENGTH_SECONDS, DEFAULT_BATTERY_CAPACITY_KWH,
    DEFAULT_NUM_MINERS, PLOT_DATA_POINTS, TIMER_INTERVAL_MS,
    DEFAULT_CONTROLLER_TYPE,
    MINER_NOMINAL_POWER_KW, MINER_MIN_POWER_KW, MINER_MAX_POWER_KW, MINER_OFF_POWER_KW,
    MINER_STATUS_OFF, MINER_STATUS_RUNNING, MINER_STATUS_VOLT_LIMITED, MINER_STATUS_PWR_LIMITED,
    save_sim_state, load_sim_state, clamp
)

# --- Constants ---
ROLLING_HASHRATE_WINDOW_SECONDS = 3600 # 1 hour rolling average
PLOT_UPDATE_BATCH_SIZE = 10 # Update plot every N ticks to improve performance

# --- Miner Status Widget ---
class MinerStatusWidget(QWidget):
    STATUS_COLORS = {
        MINER_STATUS_OFF: QColor("dimgray"),
        MINER_STATUS_RUNNING: QColor("limegreen"),
        MINER_STATUS_VOLT_LIMITED: QColor("darkred"),
        MINER_STATUS_PWR_LIMITED: QColor("orange"),
    }
    DARK_THRESHOLD = 0.4

    def __init__(self, miner_id, parent=None):
        super().__init__(parent)
        self.miner_id = miner_id
        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(4, 2, 4, 2)
        self.layout.setSpacing(1)

        top_layout = QHBoxLayout()
        self.id_label = QLabel(f"Miner {self.miner_id+1}:")
        self.status_indicator = QLabel("OFF")
        self.status_indicator.setFixedWidth(110)
        self.status_indicator.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_indicator.setAutoFillBackground(True)
        font = self.status_indicator.font()
        font.setBold(True)
        self.status_indicator.setFont(font)

        top_layout.addWidget(self.id_label)
        top_layout.addStretch()
        top_layout.addWidget(self.status_indicator)
        self.layout.addLayout(top_layout)

        power_layout = QHBoxLayout()
        self.power_label = QLabel("Pwr: --- / --- kW")
        self.power_label.setToolTip("Actual Power / Requested Power (kW)")
        self.power_label.setAlignment(Qt.AlignmentFlag.AlignRight)
        power_layout.addStretch()
        power_layout.addWidget(self.power_label)
        self.layout.addLayout(power_layout)

        bottom_layout = QHBoxLayout()
        self.hash_label = QLabel("Rate: --- TH/s") # <-- Changed default unit
        self.hash_label.setToolTip("Estimated Hashrate (TeraHashes/Second)")
        self.uptime_label = QLabel("Up: ---%")
        self.uptime_label.setToolTip("Individual Miner Time On / Total Simulation Time")

        bottom_layout.addWidget(self.hash_label)
        bottom_layout.addStretch()
        bottom_layout.addWidget(self.uptime_label)
        self.layout.addLayout(bottom_layout)

        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        line.setFrameShadow(QFrame.Shadow.Sunken)
        self.layout.addWidget(line)

        self.update_display(MINER_STATUS_OFF, 0.0, 0.0, 0.0, 0.0, 0.0)

    def update_display(self, status_str, actual_kw, requested_kw, hashrate_mhs, total_on_time_sec, total_sim_time_sec):
        """Updates the miner widget labels and status indicator color."""
        self.status_indicator.setText(status_str)
        palette = self.status_indicator.palette()
        color = self.STATUS_COLORS.get(status_str, QColor("white"))

        if isinstance(color, QColor) and color.isValid():
             palette.setColor(QPalette.ColorRole.Window, color)
             luminance = (0.299 * color.redF() + 0.587 * color.greenF() + 0.114 * color.blueF())
             text_color = QColor("white") if luminance < self.DARK_THRESHOLD else QColor("black")
             palette.setColor(QPalette.ColorRole.WindowText, text_color)
        else:
             print(f"Warning: Invalid color generated for status {status_str}")
             palette.setColor(QPalette.ColorRole.Window, QColor("white"))
             palette.setColor(QPalette.ColorRole.WindowText, QColor("black"))
        self.status_indicator.setPalette(palette)

        self.power_label.setText(f"Pwr: {actual_kw:.2f} / {requested_kw:.2f} kW")

        # --- Hashrate Unit Display Change ---
        hashrate_ths = hashrate_mhs / 1_000_000.0 # Convert MH/s to TH/s
        self.hash_label.setText(f"Rate: {hashrate_ths:.3f} TH/s") # Display in TH/s

        if total_sim_time_sec > 0:
            uptime_pct = (total_on_time_sec / total_sim_time_sec) * 100.0
            self.uptime_label.setText(f"Up: {uptime_pct:.1f}%")
        else:
             self.uptime_label.setText("Up: --%")

# --- Main Application Window ---
class SolarMiningApp(QWidget):
    request_load_state = Signal(dict)

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Dynamic Solar Mining Controller Simulator")
        self.resize(1300, 850)

        self.sim = Simulator()
        self._plot_update_counter = 0
        self._plot_data_buffer = []

        # --- Multi-Step Sim Loop Change ---
        self.current_sim_speed_multiplier = 1.0 # Store speed locally

        self.history = {
            'time': [], 'solar': [], 'miner_load': [], 'base_load': [],
            'soc': [], 'voltage': [], 'mine_uptime_pct': [], 'total_hashrate_ths': [],
        }
        self.rolling_hashrate_history = deque()

        self._init_ui()

        self.timer = QTimer(self)
        self.timer.setInterval(TIMER_INTERVAL_MS)
        self.timer.timeout.connect(self.tick)

        self.request_load_state.connect(self.handle_state_load)

        # --- Multi-Step Sim Loop Change ---
        # Get initial speed setting from GUI slider (set in _init_ui)
        self.update_simulation_speed() # Sets self.current_sim_speed_multiplier

        self._initializing = False
        self.update_gui_from_state(self.sim.state)
        self._update_miner_widgets()
        self.update_status_labels(self.sim.state)
        self.update_simulation_run_status_label()

    def _init_ui(self):
        """Initializes all UI elements, including Plotly chart."""
        self._initializing = True
        main_layout = QVBoxLayout(self)
        top_section_layout = QHBoxLayout()
        left_controls_layout = QVBoxLayout()
        left_controls_layout.setSpacing(10)

        # --- Simulation Control Buttons ---
        sim_control_group = QGroupBox("Simulation Control")
        sim_control_layout = QHBoxLayout()
        self.start_button = QPushButton("▶ Start")
        self.stop_button = QPushButton("❚❚ Pause")
        self.reset_button = QPushButton("↺ Reset")
        self.start_button.setStyleSheet("background-color: lightgreen; font-weight: bold; padding: 5px;")
        self.stop_button.setStyleSheet("background-color: orange; font-weight: bold; padding: 5px;")
        self.reset_button.setStyleSheet("background-color: lightcoral; padding: 5px;")
        self.start_button.clicked.connect(self.start_simulation)
        self.stop_button.clicked.connect(self.stop_simulation)
        self.reset_button.clicked.connect(self.reset_simulation_action)
        self.simulation_status_label = QLabel("Status: RESET")
        font = self.simulation_status_label.font(); font.setBold(True)
        self.simulation_status_label.setFont(font)
        self.simulation_status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sim_control_layout.addWidget(self.start_button)
        sim_control_layout.addWidget(self.stop_button)
        sim_control_layout.addWidget(self.reset_button)
        sim_control_layout.addStretch()
        sim_control_layout.addWidget(self.simulation_status_label)
        sim_control_group.setLayout(sim_control_layout)
        left_controls_layout.addWidget(sim_control_group)

        # --- Controls Panel (Simulation Parameters) ---
        controls_group = QGroupBox("Simulation Parameters")
        controls_form_layout = QFormLayout()
        # Max Solar Power
        solar_layout = QHBoxLayout()
        self.solar_slider = QSlider(Qt.Orientation.Horizontal); self.solar_slider.setRange(0, 1000); self.solar_slider.setSingleStep(10); self.solar_slider.setPageStep(100); self.solar_slider.setMinimumWidth(150)
        self.solar_input = QLineEdit(); self.solar_input.setValidator(QDoubleValidator(0.0, 1000.0, 1)); self.solar_input.setFixedWidth(60)
        self.solar_input_label = QLabel("kW")
        solar_layout.addWidget(self.solar_slider, 3); solar_layout.addWidget(self.solar_input, 1); solar_layout.addWidget(self.solar_input_label)
        self.solar_slider.valueChanged.connect(self._sync_solar_input_from_slider)
        self.solar_input.editingFinished.connect(self._sync_solar_slider_from_input)
        controls_form_layout.addRow("Max Solar Power:", solar_layout)
        # Day Length
        self.day_length_input = QLineEdit(); self.day_length_input.setValidator(QDoubleValidator(1.0, 86400.0 * 10, 1)); self.day_length_input.setToolTip("Simulation day length in seconds"); self.day_length_input.editingFinished.connect(self.update_day_length)
        controls_form_layout.addRow("Day Length (s):", self.day_length_input)
        # Cloud Cover
        self.cloud_slider = QSlider(Qt.Orientation.Horizontal); self.cloud_slider.setRange(0, 100)
        self.cloud_slider_label = QLabel(f"-- %"); self.cloud_slider.valueChanged.connect(self.update_cloud_cover)
        cloud_layout = QHBoxLayout(); cloud_layout.addWidget(self.cloud_slider); cloud_layout.addWidget(self.cloud_slider_label)
        controls_form_layout.addRow("Cloud Cover:", cloud_layout)
        # Battery Capacity
        self.battery_capacity_input = QLineEdit(); self.battery_capacity_input.setValidator(QDoubleValidator(1.0, 100000.0, 1)); self.battery_capacity_input.setToolTip("Total initial battery capacity in kWh"); self.battery_capacity_input.editingFinished.connect(self.update_battery_capacity)
        controls_form_layout.addRow("Battery Capacity (kWh):", self.battery_capacity_input)
        # Number of Miners
        self.num_miners_input = QLineEdit(); self.num_miners_input.setValidator(QIntValidator(0, 1000)); self.num_miners_input.setToolTip("Number of mining units"); self.num_miners_input.editingFinished.connect(self.update_num_miners)
        controls_form_layout.addRow("Number of Miners:", self.num_miners_input)
        # Controller Logic
        self.controller_combo = QComboBox(); self.controller_combo.addItems(CONTROLLER_MAP.keys()); self.controller_combo.setCurrentText(DEFAULT_CONTROLLER_TYPE); self.controller_combo.currentTextChanged.connect(self.update_controller_type)
        controls_form_layout.addRow("Controller Logic:", self.controller_combo)
        # Simulation Speed
        self.sim_speed_slider = QSlider(Qt.Orientation.Horizontal); self.sim_speed_slider.setRange(1, 1000); self.sim_speed_slider.setValue(10) # Default 1.0x, increased max range to 100x
        self.sim_speed_label = QLabel("1.0x"); self.sim_speed_slider.valueChanged.connect(self.update_simulation_speed)
        speed_layout = QHBoxLayout(); speed_layout.addWidget(self.sim_speed_slider); speed_layout.addWidget(self.sim_speed_label)
        controls_form_layout.addRow("Simulation Speed:", speed_layout)
        # Save/Load Buttons
        self.save_button = QPushButton("Save State"); self.load_button = QPushButton("Load State")
        self.save_button.clicked.connect(self.save_state); self.load_button.clicked.connect(self.load_state)
        save_load_layout = QHBoxLayout(); save_load_layout.addWidget(self.save_button); save_load_layout.addWidget(self.load_button)
        controls_form_layout.addRow(save_load_layout)
        controls_group.setLayout(controls_form_layout)
        left_controls_layout.addWidget(controls_group)

        # --- Status Panel (System Status & Hashrate) ---
        status_group = QGroupBox("System Status")
        status_layout = QFormLayout()
        self.soc_label = QLabel("--.%")
        self.battery_health_label = QLabel("--.% | V: -- V")
        self.battery_cycles_label = QLabel("--- cycles")
        # --- Battery Power Flow Change ---
        self.battery_flow_label = QLabel("--- kW") # Add new label
        self.net_power_label = QLabel("-- kW")
        self.load_breakdown_label = QLabel("Load: M=--- B=--- kW")
        self.mine_uptime_label = QLabel("--.%")
        self.total_hashrate_label = QLabel("--- PH/s") # <-- Changed default unit
        self.avg_hashrate_label = QLabel("--- PH/s (1h avg)") # <-- Changed default unit
        self.time_label = QLabel("0.00 h")
        # Add rows to layout
        status_layout.addRow("Battery SoC:", self.soc_label)
        status_layout.addRow("Battery Health/Voltage:", self.battery_health_label)
        status_layout.addRow("Battery Cycles:", self.battery_cycles_label)
        status_layout.addRow("Battery Flow (Charge+):", self.battery_flow_label) # <-- Add label to layout
        status_layout.addRow("Net Power (Solar-Load):", self.net_power_label)
        status_layout.addRow("System Load (Miner+Base):", self.load_breakdown_label)
        status_layout.addRow("Mine Uptime:", self.mine_uptime_label)
        status_layout.addRow("Total Hashrate:", self.total_hashrate_label)
        status_layout.addRow("Avg Hashrate (1h):", self.avg_hashrate_label)
        status_layout.addRow("Sim Time:", self.time_label)
        status_group.setLayout(status_layout)
        left_controls_layout.addWidget(status_group)
        left_controls_layout.addStretch(1)

        # --- Right Top: Miner Status (Scrollable) ---
        miner_area_group = QGroupBox("Miner Status")
        miner_area_layout = QVBoxLayout()
        self.miner_scroll_area = QScrollArea(); self.miner_scroll_area.setWidgetResizable(True); self.miner_scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff); self.miner_scroll_area.setMinimumWidth(300)
        self.miner_status_container = QWidget()
        self.miner_status_layout = QVBoxLayout(self.miner_status_container); self.miner_status_layout.setSpacing(2); self.miner_status_layout.addStretch(1)
        self.miner_scroll_area.setWidget(self.miner_status_container)
        miner_area_layout.addWidget(self.miner_scroll_area)
        miner_area_group.setLayout(miner_area_layout)
        self.miner_widgets: List[MinerStatusWidget] = []

        top_section_layout.addLayout(left_controls_layout, 1)
        top_section_layout.addWidget(miner_area_group, 2)

        # --- Bottom Section: Plotly Chart ---
        plot_group = QGroupBox("Real-Time Data")
        plot_layout = QVBoxLayout()
        self.plot_view = QWebEngineView()
        self.plot_page = QWebEnginePage(self.plot_view)
        self.plot_view.setPage(self.plot_page)
        self._init_plotly_chart()
        plot_layout.addWidget(self.plot_view)
        plot_group.setLayout(plot_layout)

        # --- Graph Height Change ---
        main_layout.addLayout(top_section_layout, 1) # Top section stretch factor 1
        main_layout.addWidget(plot_group, 7) # Plot section stretch factor 7 (increased from 3)
        self.setLayout(main_layout)
        # self._initializing = False # Moved to end of __init__

    def _init_plotly_chart(self):
        """Creates the initial Plotly figure and loads it into the QWebEngineView."""
        self.plotly_fig = go.Figure()

        self.plotly_fig.add_trace(go.Scatter(x=[], y=[], mode='lines', name='Solar (kW)', line=dict(color='rgb(255, 200, 0)', width=2)))
        self.plotly_fig.add_trace(go.Scatter(x=[], y=[], mode='lines', name='Miner Load (kW)', line=dict(color='red', width=2)))
        self.plotly_fig.add_trace(go.Scatter(x=[], y=[], mode='lines', name='Base Load (kW)', line=dict(color='purple', width=2, dash='dash')))
        self.plotly_fig.add_trace(go.Scatter(x=[], y=[], mode='lines', name='SoC (%)', yaxis='y2', line=dict(color='green', width=2)))
        self.plotly_fig.add_trace(go.Scatter(x=[], y=[], mode='lines', name='Voltage (V)', yaxis='y2', line=dict(color='cyan', width=2, dash='dot')))
        self.plotly_fig.add_trace(go.Scatter(x=[], y=[], mode='lines', name='Mine Uptime (%)', yaxis='y2', line=dict(color='blue', width=2, dash='dashdot')))

        self.plotly_fig.update_layout(
            title="System Metrics Over Time",
            xaxis_title="Time (seconds)",
            yaxis=dict(title="Power (kW)", range=[0, self.sim.state.max_solar_kw * 1.1]),
            yaxis2=dict(title="SoC(%) / Voltage(V) / Uptime(%)", overlaying="y", side="right", range=[0, 110], showgrid=False),
            legend=dict(yanchor="top", y=0.99, xanchor="left", x=0.01, bgcolor='rgba(255,255,255,0.7)'),
            template="plotly_white",
            margin=dict(l=50, r=50, t=50, b=50),
            uirevision='constant'
        )

        plotly_json = json.dumps(self.plotly_fig, cls=PlotlyJSONEncoder)

        html_content = f"""
        <!DOCTYPE html><html><head>
            <meta charset="utf-8" />
            <script src="https://cdn.plot.ly/plotly-latest.min.js"></script>
            <style>body {{ margin: 0; padding: 0; overflow: hidden; }} #plotlyChart {{ width: 100vw; height: 100vh; }}</style>
        </head><body><div id="plotlyChart"></div><script>
                var chartDiv = document.getElementById('plotlyChart'); var figure = {plotly_json};
                Plotly.newPlot(chartDiv, figure.data, figure.layout, {{responsive: true}});
                function updateData(update) {{ Plotly.extendTraces(chartDiv, {{ x: update.x, y: update.y }}, update.indices);
                    var maxPoints = {PLOT_DATA_POINTS}; var currentTraces = chartDiv.data;
                    for (var i = 0; i < currentTraces.length; i++) {{ if (currentTraces[i].x.length > maxPoints) {{
                        var traceUpdate = {{ x: [currentTraces[i].x.slice(currentTraces[i].x.length - maxPoints)], y: [currentTraces[i].y.slice(currentTraces[i].y.length - maxPoints)] }};
                        Plotly.restyle(chartDiv, traceUpdate, [i]); }} }} }}
                function updateShapes(shapes) {{ Plotly.relayout(chartDiv, {{ shapes: shapes }}); }}
                function clearPlot() {{ var numTraces = chartDiv.data.length; var update = {{ x: [], y: [] }};
                    for(var i=0; i<numTraces; i++) {{ update.x.push([]); update.y.push([]); }}
                    Plotly.restyle(chartDiv, update, [...Array(numTraces).keys()]); Plotly.relayout(chartDiv, {{ shapes: [] }}); }}
        </script></body></html>
        """
        self.plot_view.setHtml(html_content, QUrl("qrc:/"))

    # --- Simulation Control Slots ---
    @Slot()
    def start_simulation(self):
        """Starts the simulation timer if not already running."""
        if not self.sim.state.is_running:
             self.sim.state.is_running = True
             self.timer.start()
             print("Simulation Started.")
             self.update_simulation_run_status_label()

    @Slot()
    def stop_simulation(self):
        """Stops the simulation timer if running."""
        if self.sim.state.is_running:
             self.sim.state.is_running = False
             self.timer.stop()
             if self._plot_data_buffer:
                 self._update_plotly_chart(self._plot_data_buffer)
                 self._plot_data_buffer = []
                 self._plot_update_counter = 0
             print("Simulation Paused.")
             self.update_simulation_run_status_label()

    @Slot()
    def reset_simulation_action(self):
        """Resets the simulation state after confirmation."""
        reply = QMessageBox.question(self, 'Confirm Reset',
                                     "Reset simulation state to defaults? Input parameters will be preserved.",
                                     QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                     QMessageBox.StandardButton.No)
        if reply == QMessageBox.StandardButton.Yes:
            print("User confirmed reset.")
            self.stop_simulation()
            self.sim.reset_simulation()
            self.clear_plot_history()
            # --- Multi-Step Sim Loop Change ---
            # Re-apply GUI settings (which includes speed) to reset state
            self.update_gui_from_settings(self.get_gui_settings())
            # Update GUI components that depend on state size/values
            self._update_miner_widgets()
            self.update_status_labels(self.sim.state)
            self.update_simulation_run_status_label()
            print("Simulation reset to defaults.")
        else:
            print("Simulation reset cancelled.")

    @Slot()
    def update_simulation_run_status_label(self):
        """Updates the simulation status label and enables/disables controls."""
        is_running = self.sim.state.is_running
        is_reset = self.sim.state.time_seconds == 0 and not any(self.history[key] for key in self.history if key != 'time')

        if is_running:
            self.simulation_status_label.setText("Status: RUNNING")
            self.simulation_status_label.setStyleSheet("color: green; font-weight: bold;")
        elif is_reset:
            self.simulation_status_label.setText("Status: RESET")
            self.simulation_status_label.setStyleSheet("color: gray; font-weight: bold;")
        else: # Paused
            self.simulation_status_label.setText("Status: PAUSED")
            self.simulation_status_label.setStyleSheet("color: orange; font-weight: bold;")

        self.start_button.setEnabled(not is_running)
        self.stop_button.setEnabled(is_running)
        self.reset_button.setEnabled(not is_running and not is_reset)
        self._set_inputs_enabled(not is_running)

    def _set_inputs_enabled(self, enabled: bool):
        """Enable or disable simulation parameter input widgets."""
        # --- Live Parameter Updates Change ---
        self.solar_slider.setEnabled(True) # Always enabled
        self.solar_input.setEnabled(True) # Always enabled
        self.cloud_slider.setEnabled(True) # Always enabled

        # These are still disabled when running
        self.day_length_input.setEnabled(enabled)
        self.battery_capacity_input.setEnabled(enabled)
        self.num_miners_input.setEnabled(enabled)
        self.controller_combo.setEnabled(enabled)

        # Sim speed is always enabled
        self.sim_speed_slider.setEnabled(True)

        # Save/Load only enabled when not running (remains unchanged)
        self.save_button.setEnabled(enabled)
        self.load_button.setEnabled(enabled)

    # --- Parameter Update Slots ---
    @Slot(int)
    def _sync_solar_input_from_slider(self, value):
        """Update solar QLineEdit when slider changes."""
        kw_value = value / 10.0
        self.solar_input.blockSignals(True)
        self.solar_input.setText(f"{kw_value:.1f}")
        self.solar_input.blockSignals(False)
        # --- Live Parameter Updates Change ---
        # if not self.sim.state.is_running: # <-- Removed check
        self.sim.state.max_solar_kw = kw_value
        self._update_plotly_layout() # Update plot Y-axis range immediately

    @Slot()
    def _sync_solar_slider_from_input(self):
        """Update solar QSlider when line edit finishes editing."""
        try:
            kw_value = float(self.solar_input.text())
            kw_value = clamp(kw_value, 0.0, 1000.0)
            slider_value = int(kw_value * 10)

            self.solar_slider.blockSignals(True)
            self.solar_slider.setValue(slider_value)
            self.solar_slider.blockSignals(False)

            self.solar_input.blockSignals(True)
            self.solar_input.setText(f"{kw_value:.1f}")
            self.solar_input.blockSignals(False)

            # --- Live Parameter Updates Change ---
            # if not self.sim.state.is_running: # <-- Removed check
            self.sim.state.max_solar_kw = kw_value
            self._update_plotly_layout() # Update plot Y-axis range immediately

        except ValueError:
            current_slider_val = self.solar_slider.value() / 10.0
            self.solar_input.setText(f"{current_slider_val:.1f}")

    @Slot()
    def update_day_length(self):
        """Updates simulation day length from input field (only if paused/reset)."""
        try:
            val = float(self.day_length_input.text())
            val = max(1.0, val)
            if not self.sim.state.is_running: # Still check here, day length change affects time progression
                self.sim.state.day_length_seconds = val
            self.day_length_input.setText(f"{val:.1f}")
        except ValueError:
            self.day_length_input.setText(f"{self.sim.state.day_length_seconds:.1f}")

    @Slot()
    def update_cloud_cover(self):
        """Updates simulation cloud cover from slider (live update)."""
        value = self.cloud_slider.value() / 100.0
        value = clamp(value, 0.0, 1.0)
        # --- Live Parameter Updates Change ---
        # if not self.sim.state.is_running: # <-- Removed check (already updates directly)
        self.sim.state.cloud_cover = value
        self.cloud_slider_label.setText(f"{value*100:.0f}%")

    @Slot()
    def update_battery_capacity(self):
        """Updates battery base capacity (only if paused/reset)."""
        if self.sim.state.is_running:
            QMessageBox.warning(self, "Update Warning", "Please pause the simulation to change battery capacity.")
            self.battery_capacity_input.setText(f"{self.sim.state.battery_base_capacity_kwh:.1f}")
            return
        try:
            val = float(self.battery_capacity_input.text())
            val = max(1.0, val)
            current_soc = self.sim.state.get_soc()

            self.sim.state.battery_base_capacity_kwh = val
            self.sim.state.battery_capacity_kwh = val * self.sim.state.battery_health
            self.sim.state.battery_kwh = clamp(self.sim.state.battery_capacity_kwh * current_soc, 0, self.sim.state.battery_capacity_kwh)

            print(f"Battery base capacity set to: {val} kWh")
            self.update_status_labels(self.sim.state)
            self.battery_capacity_input.setText(f"{val:.1f}")
        except ValueError:
             self.battery_capacity_input.setText(f"{self.sim.state.battery_base_capacity_kwh:.1f}")
        except Exception as e:
             print(f"[ERROR] Unexpected error in update_battery_capacity: {e}")
             self.battery_capacity_input.setText(f"{self.sim.state.battery_base_capacity_kwh:.1f}")

    @Slot()
    def update_num_miners(self):
        """Updates the number of miners (only if paused/reset)."""
        if self._initializing: return
        if self.sim.state.is_running:
             QMessageBox.warning(self, "Update Warning", "Please pause the simulation to change the number of miners.")
             self.num_miners_input.setText(f"{len(self.sim.state.miners)}")
             return
        try:
             val = int(self.num_miners_input.text())
             val = max(0, val)
             current_num_miners = len(self.sim.state.miners)
             if val != current_num_miners:
                 self.sim.state.update_num_miners(val)
                 self._update_miner_widgets()
                 print(f"Number of miners set to: {val}")
             self.num_miners_input.setText(f"{val}")
        except ValueError:
            self.num_miners_input.setText(f"{len(self.sim.state.miners)}")
        except Exception as e:
            print(f"[ERROR] Unexpected error in update_num_miners: {e}")
            self.num_miners_input.setText(f"{len(self.sim.state.miners)}")

    @Slot(str)
    def update_controller_type(self, controller_name):
        """Updates the selected controller logic type (only if paused/reset)."""
        if not self.sim.state.is_running:
            if controller_name in CONTROLLER_MAP:
                self.sim.state.controller_type = controller_name
                print(f"Controller type set to: {controller_name}")
            else:
                print(f"Warning: Unknown controller type '{controller_name}'. Reverting.")
                self.controller_combo.blockSignals(True)
                self.controller_combo.setCurrentText(self.sim.state.controller_type)
                self.controller_combo.blockSignals(False)
        else:
            print("Cannot change controller while simulation is running.")
            self.controller_combo.blockSignals(True)
            self.controller_combo.setCurrentText(self.sim.state.controller_type)
            self.controller_combo.blockSignals(False)

    @Slot()
    def update_simulation_speed(self):
        """Updates the simulation speed multiplier stored locally."""
        # --- Multi-Step Sim Loop Change ---
        value = self.sim_speed_slider.value() / 10.0 # Slider range 1-1000 -> 0.1x to 100.0x
        self.current_sim_speed_multiplier = value
        # self.sim.set_simulation_speed(value) # <-- Removed direct setting on sim object
        self.sim_speed_label.setText(f"{value:.1f}x")

    def _update_miner_widgets(self):
        """Clears and rebuilds the miner status widgets based on current sim state."""
        layout = self.miner_status_layout
        while layout.count() > 1:
             item = layout.takeAt(0)
             if item:
                 widget = item.widget()
                 if widget: widget.deleteLater()
        self.miner_widgets.clear()

        num_miners = len(self.sim.state.miners)
        try:
             for i in range(num_miners):
                  if i < len(self.sim.state.miners):
                       miner_state_obj = self.sim.state.miners[i]
                       widget = MinerStatusWidget(miner_state_obj.id)
                       layout.insertWidget(layout.count() - 1, widget)
                       self.miner_widgets.append(widget)
                       widget.update_display(miner_state_obj.status,
                                            miner_state_obj.actual_power_limit_kw,
                                            miner_state_obj.requested_power_limit_kw,
                                            miner_state_obj.current_hashrate_mh_s,
                                            miner_state_obj.total_time_on_seconds,
                                            self.sim.state.time_seconds)
        except Exception as e:
             print(f"[ERROR] Failed during _update_miner_widgets: {e}")
             traceback.print_exc()

    # --- Simulation Tick ---
    @Slot()
    def tick(self):
        """Executes multiple internal simulation steps per GUI tick and updates the GUI once."""
        if not self.sim.state.is_running: return
        if not self.isVisible(): return

        try:
            # --- Multi-Step Sim Loop Change ---
            # 1. Calculate elapsed simulation time for this GUI tick
            simulated_time_this_tick = (TIMER_INTERVAL_MS / 1000.0) * self.current_sim_speed_multiplier

            # 2. Calculate number of internal steps needed
            # Ensure at least one step runs, even for very slow speeds or short intervals
            num_steps = max(1, math.ceil(simulated_time_this_tick / INTERNAL_SIM_STEP_SECONDS))

            # 3. Get controller decision ONCE based on state at start of GUI tick
            controller_decisions = get_controller_decision(self.sim.state)

            # 4. Run internal simulation steps
            final_state = self.sim.state # Start with current state
            for _ in range(num_steps):
                # Pass the SAME controller decision to each internal step
                final_state = self.sim.step(controller_decisions)
                # Note: We could potentially re-evaluate decisions more often,
                # but this matches the described plan (decision based on start of GUI tick).

            # 5. Update GUI elements using the state AFTER the last internal step
            self.update_status_labels(final_state)
            self.update_miner_indicators(final_state)

            # 6. Prepare plot data using the final state and update Plotly in batches
            self._prepare_plot_data(final_state) # Add only the *final* state to plot buffer
            self._plot_update_counter += 1
            if self._plot_update_counter >= PLOT_UPDATE_BATCH_SIZE:
                self._update_plotly_chart(self._plot_data_buffer)
                self._plot_data_buffer = []
                self._plot_update_counter = 0

        except Exception as e:
             print(f"[ERROR] Simulation tick failed: {e}")
             traceback.print_exc()
             self.stop_simulation()
             QMessageBox.critical(self, "Simulation Error", f"An error occurred: {e}\nSimulation paused.")


    # --- GUI Update Functions ---
    def _prepare_plot_data(self, state: SimulationState):
        """Appends the latest data point (from the end of a multi-step tick) to the history lists and buffer."""
        current_uptime_pct = (state.total_mine_on_time_seconds / state.time_seconds) * 100.0 if state.time_seconds > 0 else 0.0
        total_hash_mhs = sum(m.current_hashrate_mh_s for m in state.miners)
        total_hash_ths = total_hash_mhs / 1_000_000.0 # Use TH/s for internal history

        # Append data to history lists
        self.history['time'].append(state.time_seconds)
        self.history['solar'].append(state.current_solar_kw)
        self.history['miner_load'].append(state.total_miner_actual_limit_kw)
        self.history['base_load'].append(state.current_base_load_kw)
        self.history['soc'].append(state.get_soc() * 100.0)
        self.history['voltage'].append(state.battery_voltage)
        self.history['mine_uptime_pct'].append(current_uptime_pct)
        self.history['total_hashrate_ths'].append(total_hash_ths) # Store TH/s

        # Add data point to the buffer for batch Plotly update
        self._plot_data_buffer.append({
            'time': state.time_seconds, 'solar': state.current_solar_kw,
            'miner_load': state.total_miner_actual_limit_kw, 'base_load': state.current_base_load_kw,
            'soc': state.get_soc() * 100.0, 'voltage': state.battery_voltage,
            'mine_uptime_pct': current_uptime_pct,
        })

        # Update rolling hashrate history (using TH/s)
        self.rolling_hashrate_history.append((state.time_seconds, total_hash_ths))
        while self.rolling_hashrate_history and state.time_seconds - self.rolling_hashrate_history[0][0] > ROLLING_HASHRATE_WINDOW_SECONDS:
            self.rolling_hashrate_history.popleft()

    def _update_plotly_chart(self, data_batch):
        """Updates the Plotly chart with a batch of new data points using JavaScript."""
        if not data_batch: return

        update_package = {'indices': [0, 1, 2, 3, 4, 5], 'x': [[] for _ in range(6)], 'y': [[] for _ in range(6)]}
        for data_point in data_batch:
            t = data_point['time']
            update_package['x'][0].append(t); update_package['y'][0].append(data_point['solar'])
            update_package['x'][1].append(t); update_package['y'][1].append(data_point['miner_load'])
            update_package['x'][2].append(t); update_package['y'][2].append(data_point['base_load'])
            update_package['x'][3].append(t); update_package['y'][3].append(data_point['soc'])
            update_package['x'][4].append(t); update_package['y'][4].append(data_point['voltage'])
            update_package['x'][5].append(t); update_package['y'][5].append(data_point['mine_uptime_pct'])

        shapes = []
        if self.history['time']:
            day_len = self.sim.state.day_length_seconds
            if day_len > 0:
                start_time_on_plot = self.history['time'][0]
                end_time_on_plot = self.history['time'][-1]
                start_cycle = math.floor(start_time_on_plot / day_len)
                cycles_to_check = range(start_cycle - 1, start_cycle + int((end_time_on_plot - start_time_on_plot) / day_len) + 2)
                for cycle in cycles_to_check:
                    night_start = (cycle + 0.5) * day_len; night_end = (cycle + 1.0) * day_len
                    if max(start_time_on_plot, night_start) < min(end_time_on_plot, night_end):
                        shapes.append({'type': 'rect', 'xref': 'x', 'yref': 'paper', 'x0': night_start, 'y0': 0,
                                       'x1': night_end, 'y1': 1, 'fillcolor': 'rgba(200, 200, 255, 0.3)',
                                       'layer': 'below', 'line_width': 0})

        update_json = json.dumps(update_package); shapes_json = json.dumps(shapes)
        js_code = f"updateData({update_json}); updateShapes({shapes_json});"
        try:
            if self.plot_page: self.plot_page.runJavaScript(js_code)
        except Exception as e: print(f"Error executing JavaScript for plot update: {e}")

    def _update_plotly_layout(self):
         """Updates the layout of the Plotly chart, e.g., axis ranges."""
         max_y_power = max(self.sim.state.max_solar_kw * 1.1, 10.0)
         layout_update = {'yaxis.range': [0, max_y_power]}
         layout_update_json = json.dumps(layout_update)
         js_code = f"Plotly.relayout(document.getElementById('plotlyChart'), {layout_update_json});"
         try:
             if self.plot_page: self.plot_page.runJavaScript(js_code)
         except Exception as e: print(f"Error executing JavaScript for layout update: {e}")

    def update_status_labels(self, state: SimulationState):
        """Updates all status labels in the GUI based on the current simulation state."""
        soc_val = state.get_soc() * 100.0
        health_val = state.battery_health * 100.0
        self.soc_label.setText(f"{soc_val:.1f}% ({state.battery_kwh:.1f}/{state.battery_capacity_kwh:.1f} kWh)")
        self.battery_health_label.setText(f"{health_val:.1f}% | V: {state.battery_voltage:.2f}V")
        self.battery_cycles_label.setText(f"{state.battery_equivalent_cycles:.2f} cycles")

        # --- Battery Power Flow Change ---
        # Retrieve value added to SimulationState previously
        flow_kw = state.battery_power_flow_kw # Assumes this attribute exists now
        self.battery_flow_label.setText(f"{flow_kw:+.1f} kW") # Format with sign and 1 decimal place

        net_power = state.current_solar_kw - state.total_system_load_kw
        self.net_power_label.setText(f"{net_power:+.1f} kW")
        self.load_breakdown_label.setText(f"Load: M={state.total_miner_actual_limit_kw:.2f} B={state.current_base_load_kw:.2f} kW")

        sim_time_hours = state.time_seconds / 3600.0
        self.time_label.setText(f"{sim_time_hours:.2f} h")
        mine_uptime_pct_val = (state.total_mine_on_time_seconds / state.time_seconds) * 100.0 if state.time_seconds > 0 else 0.0
        self.mine_uptime_label.setText(f"{mine_uptime_pct_val:.1f}%")

        # --- Hashrate Unit Display Change ---
        total_hash_mhs = sum(m.current_hashrate_mh_s for m in state.miners)
        total_hash_ths = total_hash_mhs / 1_000_000.0 # Convert to TH/s first
        total_hash_phs = total_hash_ths / 1000.0 # Convert TH/s to PH/s
        self.total_hashrate_label.setText(f"{total_hash_phs:.3f} PH/s") # Display total in PH/s

        avg_hash_ths = 0.0 # Keep rolling average calculation in TH/s
        if self.rolling_hashrate_history:
            times = np.array([t for t, h in self.rolling_hashrate_history])
            hashes_ths = np.array([h for t, h in self.rolling_hashrate_history]) # Already in TH/s
            if len(times) > 1:
                 time_diffs = np.diff(times)
                 if (times[-1] - times[0]) > 0:
                     avg_hash_ths = np.sum(hashes_ths[:-1] * time_diffs) / (times[-1] - times[0])
                 else: # Avoid division by zero if time hasn't advanced much
                    avg_hash_ths = hashes_ths[-1]
            elif len(times) == 1:
                 avg_hash_ths = hashes_ths[0]

        avg_hash_phs = avg_hash_ths / 1000.0 # Convert average TH/s to PH/s for display
        self.avg_hashrate_label.setText(f"{avg_hash_phs:.3f} PH/s (1h avg)") # Display average in PH/s


    def update_miner_indicators(self, state: SimulationState):
        """Updates the individual miner status widgets."""
        num_to_update = min(len(state.miners), len(self.miner_widgets))
        total_sim_time = state.time_seconds
        for i in range(num_to_update):
             if i < len(state.miners) and i < len(self.miner_widgets):
                 miner_s: MinerState = state.miners[i]
                 widget = self.miner_widgets[i]
                 widget.update_display(miner_s.status,
                                    miner_s.actual_power_limit_kw,
                                    miner_s.requested_power_limit_kw,
                                    miner_s.current_hashrate_mh_s, # Pass MH/s to widget
                                    miner_s.total_time_on_seconds,
                                    total_sim_time)

    def get_gui_settings(self) -> dict:
        """Retrieves current values from GUI input widgets."""
        settings = {}
        try:
             settings = {
                 'max_solar_kw': float(self.solar_input.text()),
                 'day_length_seconds': float(self.day_length_input.text()),
                 'cloud_cover': float(self.cloud_slider.value() / 100.0),
                 'battery_base_capacity_kwh': float(self.battery_capacity_input.text()),
                 'num_miners': int(self.num_miners_input.text()),
                 'controller_type': self.controller_combo.currentText(),
                 # --- Multi-Step Sim Loop Change ---
                 'simulation_speed': self.current_sim_speed_multiplier # Read stored speed
             }
        except (ValueError, IndexError, KeyError, AttributeError) as e:
            print(f"Warning: Could not retrieve all GUI settings: {e}. Returning defaults.")
            return {
                 'max_solar_kw': DEFAULT_MAX_SOLAR_KW, 'day_length_seconds': DEFAULT_DAY_LENGTH_SECONDS,
                 'cloud_cover': 0.0, 'battery_base_capacity_kwh': DEFAULT_BATTERY_CAPACITY_KWH,
                 'num_miners': DEFAULT_NUM_MINERS, 'controller_type': DEFAULT_CONTROLLER_TYPE,
                 'simulation_speed': 1.0 # Default speed
            }
        return settings

    # --- Save/Load Functionality ---
    @Slot()
    def save_state(self):
        """Saves the current simulation state and GUI settings to a JSON file."""
        was_running = self.sim.state.is_running
        if was_running: self.stop_simulation()

        filename, _ = QFileDialog.getSaveFileName(self, "Save Simulation State", os.path.expanduser("~"), "JSON Files (*.json)")
        if filename:
            if not filename.lower().endswith(".json"): filename += ".json"
            self.sim.state.is_running = False
            try:
                sim_state_dict = self.sim.get_state_dict()
                gui_settings = self.get_gui_settings() # Includes current speed multiplier
                if not save_sim_state(filename, sim_state_dict, gui_settings):
                     QMessageBox.warning(self, "Save Error", f"Failed to save state to {filename}. Check console for details.")
                else:
                     print(f"State saved to {filename}")
            except Exception as e:
                 QMessageBox.critical(self, "Save Error", f"Error preparing state data for saving: {e}")
                 traceback.print_exc()
        self.update_simulation_run_status_label()

    @Slot()
    def load_state(self):
        """Loads simulation state and GUI settings from a JSON file."""
        was_running = self.sim.state.is_running
        if was_running: self.stop_simulation()

        filename, _ = QFileDialog.getOpenFileName(self, "Load Simulation State", os.path.expanduser("~"), "JSON Files (*.json)")
        if filename:
            loaded_data = load_sim_state(filename)
            if loaded_data:
                self.request_load_state.emit(loaded_data)
                return
            else:
                 QMessageBox.warning(self, "Load Error", f"Failed to load or parse state file: {filename}")
        self.update_simulation_run_status_label()

    @Slot(dict)
    def handle_state_load(self, loaded_data):
        """Applies the loaded simulation state and GUI settings."""
        self.stop_simulation()
        print("Applying loaded state...")
        try:
            sim_state_dict = loaded_data.get('simulation_state')
            gui_settings = loaded_data.get('gui_settings')

            if sim_state_dict:
                self.sim.load_state_from_dict(sim_state_dict)
                print("Simulation state loaded into simulator.")
                self.clear_plot_history()
                print("Plot history cleared.")

                if gui_settings:
                    print("Applying GUI settings...")
                    self.update_gui_from_settings(gui_settings) # Applies settings AND updates sim state
                    print("GUI settings applied.")
                else:
                    print("No GUI settings found, updating GUI from loaded sim state...")
                    self.update_gui_from_state(self.sim.state)
                    print("GUI updated from sim state.")

                self._update_miner_widgets()
                self.update_status_labels(self.sim.state)
                self._update_plotly_layout()
                self.update_simulation_run_status_label()
                QMessageBox.information(self,"Load Successful", "Simulation state loaded. Press Start to resume.")
            else:
                QMessageBox.warning(self, "Load Error", "Invalid state file format: 'simulation_state' data missing.")
                self.update_simulation_run_status_label()

        except ValueError as e:
            QMessageBox.critical(self, "Load Error", f"Error applying loaded state data: {e}")
            traceback.print_exc()
            self.update_simulation_run_status_label()
        except Exception as e:
             QMessageBox.critical(self, "Load Error", f"An unexpected error occurred applying loaded state: {e}")
             traceback.print_exc()
             self.update_simulation_run_status_label()

    def update_gui_from_state(self, state: SimulationState, resetting: bool = False):
        """Updates GUI input elements based on the SimulationState."""
        input_widgets = [
            self.solar_slider, self.solar_input, self.day_length_input, self.cloud_slider,
            self.battery_capacity_input, self.num_miners_input, self.controller_combo,
            self.sim_speed_slider, self.cloud_slider_label, self.sim_speed_label
        ]
        for widget in input_widgets: widget.blockSignals(True)

        try:
            solar_kw = state.max_solar_kw
            self.solar_slider.setValue(int(solar_kw * 10))
            self.solar_input.setText(f"{solar_kw:.1f}")
            self.day_length_input.setText(f"{state.day_length_seconds:.1f}")
            cloud_val = state.cloud_cover
            self.cloud_slider.setValue(int(cloud_val * 100))
            self.cloud_slider_label.setText(f"{cloud_val*100:.0f}%")
            self.battery_capacity_input.setText(f"{state.battery_base_capacity_kwh:.1f}")
            self.num_miners_input.setText(f"{len(state.miners)}")
            controller_name = state.controller_type
            if controller_name not in CONTROLLER_MAP: controller_name = DEFAULT_CONTROLLER_TYPE
            self.controller_combo.setCurrentText(controller_name)

            # --- Multi-Step Sim Loop Change ---
            # Update speed slider based on the stored multiplier
            speed_val = int(self.current_sim_speed_multiplier * 10)
            self.sim_speed_slider.setValue(speed_val)
            self.sim_speed_label.setText(f"{self.current_sim_speed_multiplier:.1f}x")

            self.update_status_labels(state)
            if not self._initializing:
                self._update_miner_widgets()
            self._update_plotly_layout()

        except Exception as e:
             print(f"[ERROR] Failed to update GUI controls from state: {e}")
             traceback.print_exc()
        finally:
            for widget in input_widgets: widget.blockSignals(False)

    def update_gui_from_settings(self, settings: dict):
        """Updates GUI input widgets AND simulator state from a loaded settings dictionary."""
        print("Updating GUI and Sim State from loaded settings...")
        input_widgets = [
             self.solar_slider, self.solar_input, self.day_length_input, self.cloud_slider,
             self.battery_capacity_input, self.num_miners_input, self.controller_combo,
             self.sim_speed_slider, self.cloud_slider_label, self.sim_speed_label
        ]
        for widget in input_widgets: widget.blockSignals(True)

        try:
            solar_kw = settings.get('max_solar_kw', DEFAULT_MAX_SOLAR_KW)
            self.solar_slider.setValue(int(solar_kw * 10)); self.solar_input.setText(f"{solar_kw:.1f}")
            day_len = settings.get('day_length_seconds', DEFAULT_DAY_LENGTH_SECONDS)
            self.day_length_input.setText(f"{day_len:.1f}")
            cloud = settings.get('cloud_cover', 0.0)
            self.cloud_slider.setValue(int(cloud * 100)); self.cloud_slider_label.setText(f"{cloud*100:.0f}%")
            bat_cap = settings.get('battery_base_capacity_kwh', DEFAULT_BATTERY_CAPACITY_KWH)
            self.battery_capacity_input.setText(f"{bat_cap:.1f}")
            num_m = settings.get('num_miners', DEFAULT_NUM_MINERS)
            self.num_miners_input.setText(f"{num_m}")
            ctrl_type = settings.get('controller_type', DEFAULT_CONTROLLER_TYPE)
            if ctrl_type not in CONTROLLER_MAP: ctrl_type = DEFAULT_CONTROLLER_TYPE
            self.controller_combo.setCurrentText(ctrl_type)

            # --- Multi-Step Sim Loop Change ---
            # Update stored speed multiplier AND slider from settings
            sim_speed = settings.get('simulation_speed', 1.0)
            self.current_sim_speed_multiplier = sim_speed # Store locally
            self.sim_speed_slider.setValue(int(sim_speed * 10))
            self.sim_speed_label.setText(f"{sim_speed:.1f}x")

            # --- Update Simulator State to Match GUI/Settings ---
            self.sim.state.max_solar_kw = solar_kw
            self.sim.state.day_length_seconds = day_len
            self.sim.state.cloud_cover = cloud

            base_cap_float = float(self.battery_capacity_input.text())
            if abs(base_cap_float - self.sim.state.battery_base_capacity_kwh) > 1e-6:
                 current_soc = self.sim.state.get_soc()
                 self.sim.state.battery_base_capacity_kwh = base_cap_float
                 self.sim.state.battery_capacity_kwh = self.sim.state.battery_base_capacity_kwh * self.sim.state.battery_health
                 self.sim.state.battery_kwh = clamp(self.sim.state.battery_capacity_kwh * current_soc, 0, self.sim.state.battery_capacity_kwh)

            num_miners_int = int(self.num_miners_input.text())
            if num_miners_int != len(self.sim.state.miners):
                self.sim.state.update_num_miners(num_miners_int)

            self.sim.state.controller_type = ctrl_type
            # Speed multiplier is now stored locally, not set on sim object directly here

            self.update_status_labels(self.sim.state) # Reflect updated state
            self._update_plotly_layout()
            print("Finished applying settings.")

        except Exception as e:
             print(f"[ERROR] Failed to update GUI/Sim from settings: {e}")
             traceback.print_exc()
        finally:
            for widget in input_widgets: widget.blockSignals(False)

    def clear_plot_history(self):
        """Clears plot data history and resets the Plotly chart."""
        print("Clearing plot history and chart.")
        for key in self.history: self.history[key].clear()
        self.rolling_hashrate_history.clear()
        self._plot_data_buffer = []
        self._plot_update_counter = 0

        js_code = "clearPlot();"
        try:
            if self.plot_page: self.plot_page.runJavaScript(js_code)
        except Exception as e: print(f"Minor error clearing Plotly chart via JS: {e}")

    def closeEvent(self, event):
        """Handles the application close event."""
        print("Closing application...")
        self.stop_simulation()
        event.accept()

# --- Entry Point ---
if __name__ == '__main__':
    try:
        QApplication.setAttribute(Qt.ApplicationAttribute.AA_EnableHighDpiScaling, True)
        QApplication.setAttribute(Qt.ApplicationAttribute.AA_UseHighDpiPixmaps, True)
    except AttributeError:
        try:
            QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
            QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
        except AttributeError: print("High DPI scaling attributes not found.")

    app = QApplication(sys.argv)
    window = SolarMiningApp()
    window.show()
    sys.exit(app.exec())