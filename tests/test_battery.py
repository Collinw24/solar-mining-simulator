# tests/test_battery.py
"""Tests for the battery model."""

import pytest
import numpy as np
import sys
from pathlib import Path

# Add parent directory to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from models.battery import BatteryModel, BatteryState


class TestBatteryVoltage:
    """Test the LiFePO4 voltage curve."""

    def test_voltage_at_full_charge(self):
        """Voltage should be ~58.4V at 100% SoC (16S pack)."""
        battery = BatteryModel()
        voltage = battery.get_voltage(1.0)
        assert 57.0 < voltage < 60.0, f"Full charge voltage {voltage} out of range"

    def test_voltage_at_empty(self):
        """Voltage should be ~40V at 0% SoC (16S pack)."""
        battery = BatteryModel()
        voltage = battery.get_voltage(0.0)
        assert 38.0 < voltage < 42.0, f"Empty voltage {voltage} out of range"

    def test_voltage_plateau(self):
        """Voltage should be relatively flat in the 20-80% SoC range (LiFePO4 characteristic)."""
        battery = BatteryModel()
        v_20 = battery.get_voltage(0.20)
        v_50 = battery.get_voltage(0.50)
        v_80 = battery.get_voltage(0.80)

        # Voltage change across plateau should be small
        plateau_range = abs(v_80 - v_20)
        assert plateau_range < 5.0, f"Plateau too steep: {plateau_range}V over 60% SoC"

    def test_voltage_monotonic(self):
        """Voltage should increase monotonically with SoC."""
        battery = BatteryModel()
        prev_voltage = 0.0
        for soc in np.arange(0.0, 1.01, 0.05):
            voltage = battery.get_voltage(soc)
            assert voltage >= prev_voltage, f"Voltage decreased at SoC {soc}"
            prev_voltage = voltage


class TestBatteryCharging:
    """Test battery charging behavior."""

    def test_charge_increases_soc(self):
        """Charging should increase SoC."""
        battery = BatteryModel(initial_soc=0.5)
        initial_soc = battery.state.soc

        battery.update(dt_seconds=3600, power_request_kw=5.0)  # 1 hour at 5kW

        assert battery.state.soc > initial_soc

    def test_charge_limit_at_full(self):
        """Cannot charge above 100% SoC."""
        battery = BatteryModel(initial_soc=0.99)

        battery.update(dt_seconds=3600, power_request_kw=50.0)

        assert battery.state.soc <= 1.0

    def test_no_charge_below_zero_c(self):
        """LiFePO4 should not charge below 0C."""
        battery = BatteryModel(initial_soc=0.5)
        battery.state.temperature_c = -5.0
        initial_soc = battery.state.soc

        # Try to charge
        actual_power, _ = battery.update(
            dt_seconds=3600,
            power_request_kw=10.0,
            ambient_temp_c=-5.0,
        )

        assert actual_power == 0.0, "Should not charge below 0C"
        assert battery.state.soc == initial_soc


class TestBatteryDischarging:
    """Test battery discharging behavior."""

    def test_discharge_decreases_soc(self):
        """Discharging should decrease SoC."""
        battery = BatteryModel(initial_soc=0.8)
        initial_soc = battery.state.soc

        battery.update(dt_seconds=3600, power_request_kw=-5.0)

        assert battery.state.soc < initial_soc

    def test_discharge_respects_min_soc(self):
        """Cannot discharge below minimum SoC."""
        battery = BatteryModel(initial_soc=0.25)

        battery.update(dt_seconds=3600, power_request_kw=-50.0, min_soc=0.20)

        assert battery.state.soc >= 0.20


class TestBatteryDegradation:
    """Test battery degradation modeling."""

    def test_cycling_degrades_health(self):
        """Cycling should reduce battery health."""
        battery = BatteryModel(initial_soc=0.5)
        initial_health = battery.state.health

        # Simulate many cycles
        for _ in range(100):
            battery.update(dt_seconds=3600, power_request_kw=10.0)  # Charge
            battery.update(dt_seconds=3600, power_request_kw=-10.0)  # Discharge

        assert battery.state.health < initial_health

    def test_calendar_aging(self):
        """Battery should degrade even without use."""
        battery = BatteryModel(initial_soc=0.5)
        initial_health = battery.state.health

        # Simulate 1000 hours with no use
        for _ in range(1000):
            battery.update(dt_seconds=3600, power_request_kw=0.0)

        assert battery.state.health < initial_health


if __name__ == '__main__':
    pytest.main([__file__, '-v'])
