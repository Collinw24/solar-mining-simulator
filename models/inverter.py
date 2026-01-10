# models/inverter.py
"""
Inverter efficiency modeling.

Features:
- Non-linear efficiency curve based on load percentage
- Temperature derating
- Multiple inverter support
- Overload protection simulation
"""

import numpy as np
from dataclasses import dataclass, field
from typing import List, Optional, Tuple, Dict


@dataclass
class InverterState:
    """State of a single inverter."""
    id: int = 0
    rated_capacity_kw: float = 12.0
    current_load_kw: float = 0.0
    output_power_kw: float = 0.0
    efficiency: float = 0.95
    temperature_c: float = 35.0

    # Status
    is_overloaded: bool = False
    is_overtemp: bool = False
    overload_pct: float = 0.0


class InverterModel:
    """
    Models inverter efficiency and behavior.

    Inverters have non-linear efficiency curves:
    - Very low efficiency at light loads (<10%)
    - Peak efficiency around 50-75% load
    - Slight efficiency drop at high loads
    - Significant efficiency drop and thermal issues at overload
    """

    # Default efficiency curve (load_pct -> efficiency)
    DEFAULT_EFFICIENCY_CURVE = {
        0.00: 0.00,
        0.05: 0.80,
        0.10: 0.88,
        0.20: 0.92,
        0.30: 0.94,
        0.50: 0.955,
        0.75: 0.96,  # Peak efficiency
        1.00: 0.95,
        1.10: 0.93,
        1.20: 0.90,  # Overload
        1.50: 0.80,  # Severe overload
    }

    def __init__(
        self,
        rated_capacity_kw: float = 60.0,
        efficiency_curve: Optional[Dict[float, float]] = None,
        max_overload_pct: float = 1.2,  # 120% max before shutdown
        overload_time_limit_s: float = 30.0,  # Seconds allowed at overload
        temp_derating_start_c: float = 45.0,
        temp_derating_full_c: float = 60.0,
        thermal_mass_j_per_c: float = 10000.0,
    ):
        self.rated_capacity_kw = rated_capacity_kw
        self.efficiency_curve = efficiency_curve or self.DEFAULT_EFFICIENCY_CURVE
        self.max_overload_pct = max_overload_pct
        self.overload_time_limit = overload_time_limit_s
        self.temp_derating_start = temp_derating_start_c
        self.temp_derating_full = temp_derating_full_c
        self.thermal_mass = thermal_mass_j_per_c

        # Build interpolation arrays
        self._load_points = np.array(sorted(self.efficiency_curve.keys()))
        self._eff_points = np.array([self.efficiency_curve[k] for k in self._load_points])

        # State
        self.state = InverterState(rated_capacity_kw=rated_capacity_kw)
        self._overload_time_accumulated = 0.0

    def get_efficiency(self, load_pct: float) -> float:
        """Get efficiency at a given load percentage."""
        load_pct = np.clip(load_pct, 0.0, 2.0)  # Allow up to 200% for calculation
        return float(np.interp(load_pct, self._load_points, self._eff_points))

    def get_temp_derating(self, temp_c: float) -> float:
        """Get capacity derating factor due to temperature."""
        if temp_c <= self.temp_derating_start:
            return 1.0
        elif temp_c >= self.temp_derating_full:
            return 0.5  # 50% capacity at max temp
        else:
            progress = (temp_c - self.temp_derating_start) / (
                self.temp_derating_full - self.temp_derating_start
            )
            return 1.0 - 0.5 * progress

    def process_power(
        self,
        input_power_kw: float,
        dt_seconds: float,
        ambient_temp_c: float = 35.0,
    ) -> Tuple[float, float]:
        """
        Process power through the inverter.

        Args:
            input_power_kw: DC power input (from solar/battery)
            dt_seconds: Time step in seconds
            ambient_temp_c: Ambient temperature

        Returns:
            Tuple of (output_power_kw, power_loss_kw)
        """
        if dt_seconds <= 0 or input_power_kw <= 0:
            self.state.current_load_kw = 0.0
            self.state.output_power_kw = 0.0
            self.state.efficiency = 0.0
            self.state.is_overloaded = False
            self._overload_time_accumulated = 0.0
            return 0.0, 0.0

        # Calculate load percentage
        load_pct = input_power_kw / self.rated_capacity_kw
        self.state.current_load_kw = input_power_kw

        # Check for overload
        temp_derating = self.get_temp_derating(self.state.temperature_c)
        effective_capacity = self.rated_capacity_kw * temp_derating
        effective_load_pct = input_power_kw / effective_capacity

        self.state.overload_pct = max(0, effective_load_pct - 1.0) * 100
        self.state.is_overloaded = effective_load_pct > 1.0

        if self.state.is_overloaded:
            self._overload_time_accumulated += dt_seconds
        else:
            self._overload_time_accumulated = max(0, self._overload_time_accumulated - dt_seconds * 2)

        # Get efficiency
        efficiency = self.get_efficiency(load_pct)

        # Apply temperature penalty to efficiency
        if self.state.temperature_c > self.temp_derating_start:
            temp_penalty = (self.state.temperature_c - self.temp_derating_start) * 0.005
            efficiency = max(0.5, efficiency - temp_penalty)

        self.state.efficiency = efficiency

        # Calculate output power
        if effective_load_pct > self.max_overload_pct:
            # Severe overload - trip/shutdown
            output_power = 0.0
            self.state.is_overtemp = True
        elif self._overload_time_accumulated > self.overload_time_limit:
            # Overload time exceeded - reduce output
            reduction = min(1.0, (self._overload_time_accumulated - self.overload_time_limit) / 10.0)
            output_power = input_power_kw * efficiency * (1.0 - reduction * 0.5)
        else:
            output_power = input_power_kw * efficiency

        self.state.output_power_kw = output_power

        # Calculate power loss (becomes heat)
        power_loss = input_power_kw - output_power

        # Update temperature
        self._update_temperature(power_loss, dt_seconds, ambient_temp_c)

        return output_power, power_loss

    def _update_temperature(
        self,
        power_loss_w: float,
        dt_seconds: float,
        ambient_temp_c: float,
    ):
        """Update inverter temperature based on losses and cooling."""
        power_loss_watts = power_loss_w * 1000

        # Simple thermal model
        # Heat generation from losses
        heat_in = power_loss_watts * dt_seconds

        # Cooling (proportional to temp difference from ambient)
        temp_diff = self.state.temperature_c - ambient_temp_c
        cooling_power = 100 + temp_diff * 20  # W of cooling
        heat_out = cooling_power * dt_seconds

        # Net heat
        net_heat = heat_in - heat_out

        # Temperature change
        temp_change = net_heat / self.thermal_mass
        self.state.temperature_c += temp_change

        # Clamp
        self.state.temperature_c = np.clip(
            self.state.temperature_c,
            ambient_temp_c,
            ambient_temp_c + 50
        )

        # Check for overtemp
        self.state.is_overtemp = self.state.temperature_c >= self.temp_derating_full

    def get_max_output_at_current_temp(self) -> float:
        """Get maximum output power at current temperature."""
        derating = self.get_temp_derating(self.state.temperature_c)
        peak_efficiency = max(self._eff_points)
        return self.rated_capacity_kw * derating * peak_efficiency

    def reset(self, ambient_temp_c: float = 35.0):
        """Reset inverter state."""
        self.state = InverterState(rated_capacity_kw=self.rated_capacity_kw)
        self.state.temperature_c = ambient_temp_c
        self._overload_time_accumulated = 0.0


class InverterBank:
    """
    Manages multiple inverters with load balancing.
    """

    def __init__(
        self,
        inverter_configs: Optional[List[Dict]] = None,
        total_capacity_kw: float = 60.0,
        num_inverters: int = 1,
    ):
        if inverter_configs:
            self.inverters = [
                InverterModel(**config) for config in inverter_configs
            ]
        else:
            # Create identical inverters
            per_inverter_capacity = total_capacity_kw / num_inverters
            self.inverters = [
                InverterModel(rated_capacity_kw=per_inverter_capacity)
                for _ in range(num_inverters)
            ]

        self.total_capacity_kw = sum(inv.rated_capacity_kw for inv in self.inverters)

    def process_power(
        self,
        total_input_kw: float,
        dt_seconds: float,
        ambient_temp_c: float = 35.0,
    ) -> Tuple[float, float]:
        """
        Process power through the inverter bank with load balancing.

        Returns:
            Tuple of (total_output_kw, total_loss_kw)
        """
        if not self.inverters:
            return 0.0, 0.0

        # Simple equal distribution (could be smarter based on temp/efficiency)
        per_inverter = total_input_kw / len(self.inverters)

        total_output = 0.0
        total_loss = 0.0

        for inverter in self.inverters:
            output, loss = inverter.process_power(per_inverter, dt_seconds, ambient_temp_c)
            total_output += output
            total_loss += loss

        return total_output, total_loss

    def get_combined_efficiency(self) -> float:
        """Get the average efficiency across all inverters."""
        if not self.inverters:
            return 0.0
        return sum(inv.state.efficiency for inv in self.inverters) / len(self.inverters)

    def get_max_output(self) -> float:
        """Get maximum combined output at current temperatures."""
        return sum(inv.get_max_output_at_current_temp() for inv in self.inverters)

    def reset(self, ambient_temp_c: float = 35.0):
        """Reset all inverters."""
        for inv in self.inverters:
            inv.reset(ambient_temp_c)
