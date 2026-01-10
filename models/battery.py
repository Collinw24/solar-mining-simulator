# models/battery.py
"""
Realistic LiFePO4 battery model with:
- Non-linear voltage curve matching real discharge behavior
- Temperature effects on capacity and charging
- Cell-level simulation (optional)
- Degradation modeling
"""

import numpy as np
from dataclasses import dataclass, field
from typing import List, Optional, Tuple
import math


@dataclass
class CellState:
    """State of an individual battery cell."""
    voltage: float = 3.2
    soc: float = 0.98
    temperature_c: float = 25.0
    health: float = 1.0
    resistance_mohm: float = 1.0  # Internal resistance


@dataclass
class BatteryState:
    """Complete battery pack state."""
    # Pack-level
    pack_voltage: float = 51.2
    pack_current_a: float = 0.0
    soc: float = 0.98
    energy_kwh: float = 19.6  # Current stored energy
    capacity_kwh: float = 20.0  # Current max capacity (degraded)
    base_capacity_kwh: float = 20.0  # Original capacity
    health: float = 1.0
    temperature_c: float = 25.0

    # Power flow
    power_flow_kw: float = 0.0  # Positive = charging
    charge_power_limit_kw: float = 50.0
    discharge_power_limit_kw: float = 50.0

    # Tracking
    cumulative_charge_kwh: float = 0.0
    cumulative_discharge_kwh: float = 0.0
    equivalent_cycles: float = 0.0

    # Cell-level (optional, for detailed simulation)
    cells: List[CellState] = field(default_factory=list)
    cells_in_series: int = 16

    # Alarms/Protection
    over_voltage_alarm: bool = False
    under_voltage_alarm: bool = False
    over_temp_alarm: bool = False
    under_temp_alarm: bool = False
    balance_active: bool = False


class BatteryModel:
    """
    Realistic LiFePO4 battery simulation.

    Key features:
    - Non-linear voltage curve (flat plateau with steep drop-offs)
    - Temperature-dependent capacity and charge rates
    - Internal resistance modeling
    - Cell-level variance (optional)
    - Degradation from cycling and calendar aging
    """

    # LiFePO4 voltage curve coefficients (normalized 0-1 SoC)
    # These create the characteristic flat plateau with steep ends
    VOLTAGE_CURVE_COEFFICIENTS = [
        # Polynomial coefficients for voltage vs SoC
        # Produces: steep rise 0-10%, flat plateau 10-90%, steep drop 90-100%
        (0.00, 2.50),   # 0% SoC
        (0.05, 2.80),   # 5% SoC - steep rise
        (0.10, 3.10),   # 10% SoC
        (0.15, 3.20),   # 15% SoC - entering plateau
        (0.20, 3.22),
        (0.30, 3.24),
        (0.40, 3.26),
        (0.50, 3.28),   # 50% SoC - middle of plateau
        (0.60, 3.30),
        (0.70, 3.32),
        (0.80, 3.34),
        (0.85, 3.36),
        (0.90, 3.40),   # 90% SoC - leaving plateau
        (0.95, 3.50),   # 95% SoC - steep rise
        (1.00, 3.65),   # 100% SoC - fully charged
    ]

    def __init__(
        self,
        cells_in_series: int = 16,
        base_capacity_kwh: float = 20.0,
        initial_soc: float = 0.98,
        initial_health: float = 1.0,
        simulate_cells: bool = False,
        cell_variance: float = 0.02,  # 2% variance between cells
    ):
        self.cells_in_series = cells_in_series
        self.base_capacity_kwh = base_capacity_kwh
        self.simulate_cells = simulate_cells
        self.cell_variance = cell_variance

        # Build interpolation arrays for voltage curve
        self._soc_points = np.array([p[0] for p in self.VOLTAGE_CURVE_COEFFICIENTS])
        self._voltage_points = np.array([p[1] for p in self.VOLTAGE_CURVE_COEFFICIENTS])

        # Initialize state
        self.state = BatteryState(
            soc=initial_soc,
            health=initial_health,
            base_capacity_kwh=base_capacity_kwh,
            capacity_kwh=base_capacity_kwh * initial_health,
            energy_kwh=base_capacity_kwh * initial_health * initial_soc,
            cells_in_series=cells_in_series,
        )
        self._update_voltage()

        if simulate_cells:
            self._initialize_cells()

    def _initialize_cells(self):
        """Initialize individual cell states with variance."""
        self.state.cells = []
        for i in range(self.cells_in_series):
            # Add variance to each cell
            health_variance = 1.0 + np.random.uniform(-self.cell_variance, self.cell_variance)
            resistance_variance = 1.0 + np.random.uniform(-self.cell_variance * 2, self.cell_variance * 2)

            cell = CellState(
                voltage=self._cell_voltage_from_soc(self.state.soc),
                soc=self.state.soc,
                temperature_c=self.state.temperature_c,
                health=min(1.0, self.state.health * health_variance),
                resistance_mohm=1.0 * resistance_variance,
            )
            self.state.cells.append(cell)

    def _cell_voltage_from_soc(self, soc: float) -> float:
        """
        Get cell voltage from SoC using interpolated LiFePO4 curve.
        This creates the realistic flat plateau characteristic.
        """
        soc = np.clip(soc, 0.0, 1.0)
        return float(np.interp(soc, self._soc_points, self._voltage_points))

    def _soc_from_cell_voltage(self, voltage: float) -> float:
        """
        Estimate SoC from cell voltage (inverse lookup).
        Note: Due to flat plateau, this is imprecise in the 20-80% range.
        """
        voltage = np.clip(voltage, 2.5, 3.65)
        return float(np.interp(voltage, self._voltage_points, self._soc_points))

    def _update_voltage(self):
        """Update pack voltage based on current SoC."""
        cell_voltage = self._cell_voltage_from_soc(self.state.soc)
        self.state.pack_voltage = cell_voltage * self.cells_in_series

        if self.simulate_cells and self.state.cells:
            # Update individual cell voltages with slight variance
            for cell in self.state.cells:
                cell.voltage = self._cell_voltage_from_soc(cell.soc)

    def get_voltage(self, soc: Optional[float] = None) -> float:
        """Get pack voltage for given SoC (or current SoC if not specified)."""
        if soc is None:
            return self.state.pack_voltage
        return self._cell_voltage_from_soc(soc) * self.cells_in_series

    def get_capacity_factor(self, temperature_c: float) -> float:
        """
        Get capacity derating factor based on temperature.
        LiFePO4 loses capacity at low temperatures.
        """
        if temperature_c >= 25:
            return 1.0
        elif temperature_c >= 0:
            # Linear derating from 100% at 25C to 80% at 0C
            return 0.8 + 0.2 * (temperature_c / 25.0)
        elif temperature_c >= -20:
            # Steeper derating below 0C
            return 0.5 + 0.3 * ((temperature_c + 20) / 20.0)
        else:
            return 0.3  # Severely limited below -20C

    def get_charge_rate_limit(self, temperature_c: float) -> float:
        """
        Get maximum charge rate factor based on temperature.
        LiFePO4 cannot be charged below 0C without damage.
        """
        if temperature_c < 0:
            return 0.0  # No charging below freezing
        elif temperature_c < 10:
            return 0.2  # Very limited 0-10C
        elif temperature_c < 25:
            return 0.5 + 0.5 * ((temperature_c - 10) / 15.0)
        elif temperature_c <= 45:
            return 1.0  # Full rate 25-45C
        else:
            # Reduce charging at high temps
            return max(0.0, 1.0 - (temperature_c - 45) / 10.0)

    def update(
        self,
        dt_seconds: float,
        power_request_kw: float,
        ambient_temp_c: float = 25.0,
        min_soc: float = 0.20,
        efficiency_charge: float = 0.97,
        efficiency_discharge: float = 0.97,
    ) -> Tuple[float, float]:
        """
        Update battery state for one time step.

        Args:
            dt_seconds: Time step in seconds
            power_request_kw: Requested power flow (positive=charge, negative=discharge)
            ambient_temp_c: Ambient temperature
            min_soc: Minimum SoC to allow discharge
            efficiency_charge: Charging efficiency
            efficiency_discharge: Discharging efficiency

        Returns:
            Tuple of (actual_power_kw, energy_change_kwh)
        """
        if dt_seconds <= 0:
            self.state.power_flow_kw = 0.0
            return 0.0, 0.0

        dt_hours = dt_seconds / 3600.0

        # Update temperature (simple model - trends toward ambient)
        temp_diff = ambient_temp_c - self.state.temperature_c
        self.state.temperature_c += temp_diff * 0.01 * dt_seconds  # Slow thermal response

        # Get temperature-adjusted capacity
        temp_factor = self.get_capacity_factor(self.state.temperature_c)
        effective_capacity = self.state.capacity_kwh * temp_factor

        actual_power = 0.0
        energy_change = 0.0

        if power_request_kw > 0:  # Charging
            # Check charge rate limit
            charge_rate_factor = self.get_charge_rate_limit(self.state.temperature_c)
            max_charge_power = self.state.charge_power_limit_kw * charge_rate_factor

            # Limit by power
            charge_power = min(power_request_kw, max_charge_power)

            # Limit by available capacity
            available_capacity = effective_capacity - self.state.energy_kwh
            max_charge_energy = available_capacity / efficiency_charge
            max_charge_power_from_capacity = max_charge_energy / dt_hours if dt_hours > 0 else 0

            charge_power = min(charge_power, max_charge_power_from_capacity)

            if charge_power > 0:
                energy_in = charge_power * dt_hours
                energy_stored = energy_in * efficiency_charge
                self.state.energy_kwh += energy_stored
                self.state.cumulative_charge_kwh += energy_stored
                actual_power = charge_power
                energy_change = energy_stored

        elif power_request_kw < 0:  # Discharging
            discharge_power = min(abs(power_request_kw), self.state.discharge_power_limit_kw)

            # Check minimum SoC
            min_energy = self.state.capacity_kwh * min_soc
            available_energy = max(0, self.state.energy_kwh - min_energy)
            max_discharge_energy = available_energy * efficiency_discharge
            max_discharge_power = max_discharge_energy / dt_hours if dt_hours > 0 else 0

            discharge_power = min(discharge_power, max_discharge_power)

            if discharge_power > 0:
                energy_out = discharge_power * dt_hours
                energy_removed = energy_out / efficiency_discharge
                self.state.energy_kwh -= energy_removed
                self.state.cumulative_discharge_kwh += energy_removed
                actual_power = -discharge_power
                energy_change = -energy_removed

        # Update SoC
        self.state.energy_kwh = np.clip(self.state.energy_kwh, 0, self.state.capacity_kwh)
        self.state.soc = self.state.energy_kwh / self.state.capacity_kwh if self.state.capacity_kwh > 0 else 0

        # Update voltage
        self._update_voltage()

        # Update current
        if abs(actual_power) > 0 and self.state.pack_voltage > 0:
            self.state.pack_current_a = (actual_power * 1000) / self.state.pack_voltage
        else:
            self.state.pack_current_a = 0.0

        self.state.power_flow_kw = actual_power

        # Update tracking
        cycle_energy = abs(energy_change)
        self.state.equivalent_cycles += cycle_energy / (2 * self.state.base_capacity_kwh)

        # Apply degradation
        self._apply_degradation(dt_hours, cycle_energy)

        # Update alarms
        self._update_alarms()

        return actual_power, energy_change

    def _apply_degradation(
        self,
        dt_hours: float,
        cycle_energy_kwh: float,
        wear_per_cycle: float = 0.0001,
        wear_per_hour: float = 0.00001,
    ):
        """Apply capacity degradation from cycling and calendar aging."""
        # Cycle-based degradation
        if self.state.base_capacity_kwh > 0:
            equivalent_cycles = cycle_energy_kwh / (2 * self.state.base_capacity_kwh)
            cycle_wear = equivalent_cycles * wear_per_cycle
        else:
            cycle_wear = 0

        # Calendar aging
        time_wear = dt_hours * wear_per_hour

        # Temperature-accelerated aging
        if self.state.temperature_c > 35:
            temp_factor = 1.0 + (self.state.temperature_c - 35) * 0.05
            time_wear *= temp_factor

        # Apply wear
        total_wear = cycle_wear + time_wear
        self.state.health = max(0, self.state.health - total_wear)
        self.state.capacity_kwh = self.state.base_capacity_kwh * self.state.health

        # Clamp energy to new capacity
        self.state.energy_kwh = min(self.state.energy_kwh, self.state.capacity_kwh)

    def _update_alarms(self):
        """Update protection/alarm states."""
        cell_voltage = self.state.pack_voltage / self.cells_in_series

        self.state.over_voltage_alarm = cell_voltage > 3.65
        self.state.under_voltage_alarm = cell_voltage < 2.8
        self.state.over_temp_alarm = self.state.temperature_c > 55
        self.state.under_temp_alarm = self.state.temperature_c < -10

        # Check cell balance (if simulating cells)
        if self.simulate_cells and self.state.cells:
            voltages = [c.voltage for c in self.state.cells]
            voltage_spread = max(voltages) - min(voltages)
            self.state.balance_active = voltage_spread > 0.05  # >50mV imbalance

    def get_cell_voltages(self) -> List[float]:
        """Get individual cell voltages (if simulating cells)."""
        if self.simulate_cells and self.state.cells:
            return [c.voltage for c in self.state.cells]
        else:
            # Return uniform voltages
            cell_v = self.state.pack_voltage / self.cells_in_series
            return [cell_v] * self.cells_in_series

    def reset(self, soc: float = 0.98, health: float = 1.0):
        """Reset battery to initial state."""
        self.state.soc = soc
        self.state.health = health
        self.state.capacity_kwh = self.state.base_capacity_kwh * health
        self.state.energy_kwh = self.state.capacity_kwh * soc
        self.state.cumulative_charge_kwh = 0.0
        self.state.cumulative_discharge_kwh = 0.0
        self.state.equivalent_cycles = 0.0
        self.state.power_flow_kw = 0.0
        self.state.pack_current_a = 0.0
        self._update_voltage()

        if self.simulate_cells:
            self._initialize_cells()
