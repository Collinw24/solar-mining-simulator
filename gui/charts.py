# gui/charts.py
"""Real-time charting system for the dashboard."""

import json
from typing import List, Dict, Optional
from collections import deque
import math

from PySide6.QtWidgets import QWidget, QVBoxLayout, QTabWidget
from PySide6.QtCore import QUrl
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWebEngineCore import QWebEnginePage

from .theme import DarkTheme

# Maximum data points to display
MAX_DATA_POINTS = 600
UPDATE_BATCH_SIZE = 5


class ChartConfig:
    """Configuration for a chart trace."""

    def __init__(
        self,
        name: str,
        color: str,
        yaxis: str = "y",
        dash: str = None,
        width: int = 2,
    ):
        self.name = name
        self.color = color
        self.yaxis = yaxis
        self.dash = dash
        self.width = width

    def to_plotly(self) -> dict:
        line_config = {"color": self.color, "width": self.width}
        if self.dash:
            line_config["dash"] = self.dash
        return {
            "name": self.name,
            "line": line_config,
            "yaxis": self.yaxis,
        }


class RealtimeChart(QWidget):
    """A single real-time chart with multiple traces."""

    def __init__(
        self,
        title: str,
        traces: List[ChartConfig],
        y1_title: str = "",
        y2_title: str = "",
        y1_range: List[float] = None,
        y2_range: List[float] = None,
        parent=None
    ):
        super().__init__(parent)
        self.title = title
        self.traces = traces
        self.y1_title = y1_title
        self.y2_title = y2_title
        self.y1_range = y1_range
        self.y2_range = y2_range

        # Data storage
        self.data_buffer = []
        self.update_counter = 0
        self._page_ready = False
        self._pending_updates = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self.web_view = QWebEngineView()
        self.page = QWebEnginePage(self.web_view)
        self.page.loadFinished.connect(self._on_page_loaded)
        self.web_view.setPage(self.page)

        layout.addWidget(self.web_view)

        self._init_chart()

    def _on_page_loaded(self, ok: bool):
        """Handle page load completion."""
        if ok:
            self._page_ready = True
            # Process any pending updates
            for js in self._pending_updates:
                self.page.runJavaScript(js)
            self._pending_updates.clear()

    def _run_js(self, js: str):
        """Run JavaScript, queueing if page not ready."""
        if self._page_ready:
            self.page.runJavaScript(js)
        else:
            self._pending_updates.append(js)

    def _init_chart(self):
        """Initialize the Plotly chart."""
        traces_json = []
        for trace in self.traces:
            trace_data = {
                "x": [],
                "y": [],
                "mode": "lines",
                "name": trace.name,
                "line": {"color": trace.color, "width": trace.width},
            }
            if trace.dash:
                trace_data["line"]["dash"] = trace.dash
            if trace.yaxis != "y":
                trace_data["yaxis"] = trace.yaxis
            traces_json.append(trace_data)

        layout_config = {
            "title": {"text": self.title, "font": {"color": DarkTheme.TEXT_PRIMARY, "size": 14}},
            "paper_bgcolor": DarkTheme.BG_DARK,
            "plot_bgcolor": DarkTheme.BG_DARK,
            "font": {"color": DarkTheme.TEXT_SECONDARY},
            "margin": {"l": 50, "r": 50, "t": 40, "b": 40},
            "legend": {
                "orientation": "h",
                "yanchor": "bottom",
                "y": 1.02,
                "xanchor": "right",
                "x": 1,
                "bgcolor": "rgba(0,0,0,0)",
            },
            "xaxis": {
                "title": "Time (s)",
                "gridcolor": DarkTheme.BG_LIGHT,
                "zerolinecolor": DarkTheme.BG_LIGHT,
            },
            "yaxis": {
                "title": self.y1_title,
                "gridcolor": DarkTheme.BG_LIGHT,
                "zerolinecolor": DarkTheme.BG_LIGHT,
            },
            "uirevision": "constant",
        }

        if self.y1_range:
            layout_config["yaxis"]["range"] = self.y1_range

        if self.y2_title:
            layout_config["yaxis2"] = {
                "title": self.y2_title,
                "overlaying": "y",
                "side": "right",
                "gridcolor": DarkTheme.BG_LIGHT,
                "showgrid": False,
            }
            if self.y2_range:
                layout_config["yaxis2"]["range"] = self.y2_range

        figure_json = json.dumps({"data": traces_json, "layout": layout_config})

        html = f"""
        <!DOCTYPE html>
        <html>
        <head>
            <meta charset="utf-8">
            <script src="https://cdn.plot.ly/plotly-2.27.0.min.js"></script>
            <style>
                body {{ margin: 0; padding: 0; overflow: hidden; background: {DarkTheme.BG_DARK}; }}
                #chart {{ width: 100vw; height: 100vh; }}
            </style>
        </head>
        <body>
            <div id="chart"></div>
            <script>
                var chartDiv = document.getElementById('chart');
                var figure = {figure_json};
                Plotly.newPlot(chartDiv, figure.data, figure.layout, {{responsive: true, displayModeBar: false}});

                function updateData(update) {{
                    var indices = update.indices;
                    var traceUpdate = {{x: update.x, y: update.y}};
                    Plotly.extendTraces(chartDiv, traceUpdate, indices);
                    var maxPoints = {MAX_DATA_POINTS};
                    var traces = chartDiv.data;
                    for (var i = 0; i < traces.length; i++) {{
                        if (traces[i].x.length > maxPoints) {{
                            var excess = traces[i].x.length - maxPoints;
                            Plotly.restyle(chartDiv, {{
                                x: [traces[i].x.slice(excess)],
                                y: [traces[i].y.slice(excess)]
                            }}, [i]);
                        }}
                    }}
                }}

                function updateLayout(layoutUpdate) {{
                    Plotly.relayout(chartDiv, layoutUpdate);
                }}

                function clearChart() {{
                    var update = {{}};
                    for (var i = 0; i < chartDiv.data.length; i++) {{
                        update['x'] = update['x'] || [];
                        update['y'] = update['y'] || [];
                        update['x'].push([]);
                        update['y'].push([]);
                    }}
                    Plotly.restyle(chartDiv, update, [...Array(chartDiv.data.length).keys()]);
                }}

                function addShapes(shapes) {{
                    Plotly.relayout(chartDiv, {{shapes: shapes}});
                }}
            </script>
        </body>
        </html>
        """

        self.web_view.setHtml(html, QUrl("qrc:/"))

    def add_data(self, time: float, values: List[float]):
        """Add a data point to the buffer."""
        self.data_buffer.append({"time": time, "values": values})
        self.update_counter += 1

        if self.update_counter >= UPDATE_BATCH_SIZE:
            self._flush_buffer()

    def _flush_buffer(self):
        """Send buffered data to the chart."""
        if not self.data_buffer:
            return

        update = {"indices": list(range(len(self.traces))), "x": [], "y": []}
        for i in range(len(self.traces)):
            update["x"].append([])
            update["y"].append([])

        for point in self.data_buffer:
            for i, val in enumerate(point["values"]):
                if i < len(self.traces):
                    update["x"][i].append(point["time"])
                    update["y"][i].append(val)

        js = f"updateData({json.dumps(update)});"
        self._run_js(js)

        self.data_buffer.clear()
        self.update_counter = 0

    def clear(self):
        """Clear all data from the chart."""
        self.data_buffer.clear()
        self.update_counter = 0
        self._run_js("clearChart();")

    def update_y_range(self, axis: str, range_vals: List[float]):
        """Update the Y-axis range."""
        key = "yaxis.range" if axis == "y" else "yaxis2.range"
        js = f"updateLayout({{'{key}': {json.dumps(range_vals)}}});"
        self._run_js(js)

    def force_update(self):
        """Force flush the buffer."""
        if self.data_buffer:
            self._flush_buffer()


class ChartPanel(QWidget):
    """Panel containing multiple charts in tabs."""

    def __init__(self, parent=None):
        super().__init__(parent)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self.tab_widget = QTabWidget()
        layout.addWidget(self.tab_widget)

        # Create charts
        self._create_power_chart()
        self._create_battery_chart()
        self._create_thermal_chart()
        self._create_hashrate_chart()

    def _create_power_chart(self):
        """Create the power overview chart."""
        traces = [
            ChartConfig("Solar (Raw)", DarkTheme.CHART_SOLAR, dash="dot"),
            ChartConfig("Solar (After Clouds)", DarkTheme.CHART_SOLAR),
            ChartConfig("Miner Load", DarkTheme.CHART_LOAD),
            ChartConfig("Base Load", DarkTheme.TEXT_MUTED, dash="dash"),
            ChartConfig("Net Power", DarkTheme.ACCENT_BLUE),
        ]
        self.power_chart = RealtimeChart(
            title="Power Flow",
            traces=traces,
            y1_title="Power (kW)",
            y1_range=[0, 70],
        )
        self.tab_widget.addTab(self.power_chart, "Power")

    def _create_battery_chart(self):
        """Create the battery status chart."""
        traces = [
            ChartConfig("SoC", DarkTheme.CHART_BATTERY, yaxis="y"),
            ChartConfig("Voltage", DarkTheme.ACCENT_BLUE, yaxis="y2"),
            ChartConfig("Power Flow", DarkTheme.ACCENT_PURPLE, yaxis="y", dash="dash"),
        ]
        self.battery_chart = RealtimeChart(
            title="Battery Status",
            traces=traces,
            y1_title="SoC (%) / Power (kW)",
            y2_title="Voltage (V)",
            y1_range=[0, 110],
            y2_range=[40, 60],
        )
        self.tab_widget.addTab(self.battery_chart, "Battery")

    def _create_thermal_chart(self):
        """Create the thermal monitoring chart."""
        traces = [
            ChartConfig("Max Chip Temp", DarkTheme.ACCENT_RED),
            ChartConfig("Container Temp", DarkTheme.ACCENT_ORANGE),
            ChartConfig("Ambient Temp", DarkTheme.TEXT_MUTED, dash="dash"),
            ChartConfig("Battery Temp", DarkTheme.ACCENT_BLUE),
        ]
        self.thermal_chart = RealtimeChart(
            title="Thermal Status",
            traces=traces,
            y1_title="Temperature (°C)",
            y1_range=[0, 100],
        )
        self.tab_widget.addTab(self.thermal_chart, "Thermal")

    def _create_hashrate_chart(self):
        """Create the hashrate and efficiency chart."""
        traces = [
            ChartConfig("Hashrate (TH/s)", DarkTheme.CHART_HASH, yaxis="y"),
            ChartConfig("Efficiency (J/TH)", DarkTheme.CHART_EFFICIENCY, yaxis="y2"),
            ChartConfig("Active Miners", DarkTheme.ACCENT_GREEN, yaxis="y2", dash="dot"),
        ]
        self.hashrate_chart = RealtimeChart(
            title="Mining Performance",
            traces=traces,
            y1_title="Hashrate (TH/s)",
            y2_title="Efficiency (J/TH) / Miners",
            y1_range=[0, 500],
            y2_range=[0, 50],
        )
        self.tab_widget.addTab(self.hashrate_chart, "Mining")

    def update_power(self, time: float, raw_solar: float, solar: float, miner_load: float, base_load: float, net: float):
        """Update power chart."""
        self.power_chart.add_data(time, [raw_solar, solar, miner_load, base_load, net])

    def update_battery(self, time: float, soc: float, voltage: float, power_flow: float):
        """Update battery chart."""
        self.battery_chart.add_data(time, [soc, voltage, power_flow])

    def update_thermal(self, time: float, max_chip: float, container: float, ambient: float, battery: float):
        """Update thermal chart."""
        self.thermal_chart.add_data(time, [max_chip, container, ambient, battery])

    def update_hashrate(self, time: float, hashrate: float, efficiency: float, active_miners: int):
        """Update hashrate chart."""
        self.hashrate_chart.add_data(time, [hashrate, efficiency, float(active_miners)])

    def clear_all(self):
        """Clear all charts."""
        self.power_chart.clear()
        self.battery_chart.clear()
        self.thermal_chart.clear()
        self.hashrate_chart.clear()

    def force_update_all(self):
        """Force update all charts."""
        self.power_chart.force_update()
        self.battery_chart.force_update()
        self.thermal_chart.force_update()
        self.hashrate_chart.force_update()
