# tests/test_miner.py
"""Tests for the miner model."""

import pytest
import numpy as np
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from models.miner import MinerModel, MinerState, MinerStatus, MinerProfile


class TestMinerStartup:
    """Test miner startup behavior."""

    def test_startup_takes_time(self):
        """Miner should take time to reach full hashrate."""
        miner = MinerModel(miner_id=0, startup_time_seconds=180.0)

        # Turn on
        miner.update(
            dt_seconds=1.0,
            requested_power_kw=3.0,
            current_time=0.0,
        )

        # Should be starting
        assert miner.state.status == MinerStatus.STARTING
        assert miner.state.startup_progress < 1.0

    def test_startup_completes(self):
        """Miner should reach full hashrate after startup time."""
        miner = MinerModel(miner_id=0, startup_time_seconds=10.0)

        # Run through startup
        for t in range(0, 15):
            miner.update(
                dt_seconds=1.0,
                requested_power_kw=3.0,
                current_time=float(t),
            )

        assert miner.state.status == MinerStatus.RUNNING
        assert miner.state.startup_progress == 1.0
        assert miner.state.hashrate_ths > 0

    def test_hashrate_ramps_during_startup(self):
        """Hashrate should gradually increase during startup."""
        miner = MinerModel(miner_id=0, startup_time_seconds=100.0)

        hashrates = []
        for t in range(0, 120):
            miner.update(
                dt_seconds=1.0,
                requested_power_kw=3.0,
                current_time=float(t),
            )
            hashrates.append(miner.state.hashrate_ths)

        # Hashrate should generally increase
        assert hashrates[-1] > hashrates[10]


class TestMinerEfficiency:
    """Test miner efficiency calculations."""

    def test_efficiency_varies_with_power(self):
        """Efficiency should be better at lower power."""
        miner = MinerModel(miner_id=0, startup_time_seconds=1.0)

        # Run at min power
        for t in range(0, 10):
            miner.update(
                dt_seconds=1.0,
                requested_power_kw=2.568,  # Min power
                current_time=float(t),
            )
        eff_min = miner.state.efficiency_jth

        # Reset and run at max power
        miner.reset()
        for t in range(0, 10):
            miner.update(
                dt_seconds=1.0,
                requested_power_kw=3.568,  # Max power
                current_time=float(t),
            )
        eff_max = miner.state.efficiency_jth

        # Lower J/TH is better, min power should be more efficient
        assert eff_min < eff_max, "Min power should be more efficient"

    def test_hashrate_increases_with_power(self):
        """Higher power should produce more hashrate."""
        miner = MinerModel(miner_id=0, startup_time_seconds=1.0)

        # Run at min power
        for t in range(0, 10):
            miner.update(
                dt_seconds=1.0,
                requested_power_kw=2.568,
                current_time=float(t),
            )
        hash_min = miner.state.hashrate_ths

        # Reset and run at max
        miner.reset()
        for t in range(0, 10):
            miner.update(
                dt_seconds=1.0,
                requested_power_kw=3.568,
                current_time=float(t),
            )
        hash_max = miner.state.hashrate_ths

        assert hash_max > hash_min


class TestMinerVariance:
    """Test per-miner variance."""

    def test_miners_have_different_efficiency(self):
        """Different miners should have different efficiency factors."""
        miners = [MinerModel(miner_id=i, seed=i*12345) for i in range(10)]

        efficiency_factors = [m.profile.efficiency_factor for m in miners]

        # Not all should be exactly 1.0
        assert not all(ef == 1.0 for ef in efficiency_factors)

        # Should have some variance
        assert max(efficiency_factors) - min(efficiency_factors) > 0.01

    def test_profile_is_consistent(self):
        """Same seed should produce same profile."""
        miner1 = MinerModel(miner_id=0, seed=12345)
        miner2 = MinerModel(miner_id=0, seed=12345)

        assert miner1.profile.efficiency_factor == miner2.profile.efficiency_factor
        assert miner1.profile.thermal_resistance == miner2.profile.thermal_resistance


class TestMinerThermal:
    """Test miner thermal behavior."""

    def test_running_heats_up(self):
        """Running miner should heat up."""
        miner = MinerModel(miner_id=0, startup_time_seconds=1.0)
        initial_temp = miner.state.chip_temp_c

        for t in range(0, 100):
            miner.update(
                dt_seconds=1.0,
                requested_power_kw=3.5,
                current_time=float(t),
                ambient_temp_c=25.0,
            )

        assert miner.state.chip_temp_c > initial_temp

    def test_off_miner_cools_down(self):
        """Off miner should cool toward ambient."""
        miner = MinerModel(miner_id=0, startup_time_seconds=1.0)
        miner.state.chip_temp_c = 80.0  # Start hot

        for t in range(0, 100):
            miner.update(
                dt_seconds=1.0,
                requested_power_kw=0.0,  # Off
                current_time=float(t),
                ambient_temp_c=25.0,
            )

        assert miner.state.chip_temp_c < 80.0


class TestMinerDegradation:
    """Test miner degradation over time."""

    def test_running_degrades_health(self):
        """Running should gradually degrade health."""
        miner = MinerModel(miner_id=0, startup_time_seconds=1.0)
        initial_health = miner.state.health

        # Run for a long time
        for t in range(0, 10000):
            miner.update(
                dt_seconds=1.0,
                requested_power_kw=3.5,
                current_time=float(t),
            )

        assert miner.state.health < initial_health


class TestMinerVoltageShutdown:
    """Test voltage-based shutdown."""

    def test_low_voltage_shuts_down(self):
        """Miner should shut down on low voltage."""
        miner = MinerModel(miner_id=0, startup_time_seconds=1.0)

        # Run normally first
        for t in range(0, 10):
            miner.update(
                dt_seconds=1.0,
                requested_power_kw=3.0,
                current_time=float(t),
                voltage_ok=True,
            )

        assert miner.state.status == MinerStatus.RUNNING

        # Now low voltage
        miner.update(
            dt_seconds=1.0,
            requested_power_kw=3.0,
            current_time=10.0,
            voltage_ok=False,
        )

        assert miner.state.status == MinerStatus.VOLT_LIMITED


if __name__ == '__main__':
    pytest.main([__file__, '-v'])
