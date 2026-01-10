# tests/test_clouds.py
"""Tests for the cloud simulation model."""

import pytest
import numpy as np
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from models.clouds import CloudSimulator, CloudEvent, WeatherPattern


class TestCloudEvent:
    """Test individual cloud events."""

    def test_cloud_event_ramp_up(self):
        """Cloud coverage should ramp up smoothly."""
        event = CloudEvent(
            start_time=0.0,
            peak_time=10.0,
            end_time=30.0,
            max_coverage=0.8,
            ramp_up_time=10.0,
            ramp_down_time=20.0,
        )

        # At start
        assert event.get_coverage_at_time(0.0) == 0.0

        # Halfway through ramp
        coverage_mid = event.get_coverage_at_time(5.0)
        assert 0.3 < coverage_mid < 0.5

        # At peak
        assert event.get_coverage_at_time(10.0) == 0.8

    def test_cloud_event_ramp_down(self):
        """Cloud coverage should ramp down smoothly."""
        event = CloudEvent(
            start_time=0.0,
            peak_time=10.0,
            end_time=30.0,
            max_coverage=0.8,
            ramp_up_time=10.0,
            ramp_down_time=20.0,
        )

        # At peak
        assert event.get_coverage_at_time(10.0) == 0.8

        # Halfway through clear
        coverage_mid = event.get_coverage_at_time(20.0)
        assert 0.3 < coverage_mid < 0.5

        # After clear
        assert event.get_coverage_at_time(30.0) == 0.0

    def test_coverage_outside_event(self):
        """Coverage should be zero outside event window."""
        event = CloudEvent(
            start_time=10.0,
            peak_time=20.0,
            end_time=30.0,
            max_coverage=0.8,
            ramp_up_time=10.0,
            ramp_down_time=10.0,
        )

        assert event.get_coverage_at_time(5.0) == 0.0
        assert event.get_coverage_at_time(35.0) == 0.0


class TestCloudSimulator:
    """Test the cloud simulator."""

    def test_disabled_returns_zero(self):
        """Disabled simulator should return zero coverage."""
        sim = CloudSimulator(enabled=False)

        for t in range(0, 100, 10):
            coverage = sim.update(float(t), day_length_seconds=180.0)
            assert coverage == 0.0

    def test_clear_weather_low_coverage(self):
        """Clear weather should have low average coverage."""
        sim = CloudSimulator(
            enabled=True,
            seed=42,
            clear_probability=1.0,
            partly_cloudy_probability=0.0,
            overcast_probability=0.0,
        )
        sim.set_weather(WeatherPattern.CLEAR)

        coverages = []
        for t in range(0, 1000, 10):
            coverage = sim.update(float(t), day_length_seconds=180.0)
            coverages.append(coverage)

        avg_coverage = np.mean(coverages)
        assert avg_coverage < 0.3, f"Clear weather too cloudy: {avg_coverage:.1%}"

    def test_overcast_weather_high_coverage(self):
        """Overcast weather should have high average coverage."""
        sim = CloudSimulator(
            enabled=True,
            seed=42,
            clear_probability=0.0,
            partly_cloudy_probability=0.0,
            overcast_probability=1.0,
        )
        sim.set_weather(WeatherPattern.OVERCAST)

        # Let it run to generate events
        coverages = []
        for t in range(0, 2000, 10):
            coverage = sim.update(float(t), day_length_seconds=180.0)
            coverages.append(coverage)

        avg_coverage = np.mean(coverages[50:])  # Skip initial period
        assert avg_coverage > 0.3, f"Overcast weather too clear: {avg_coverage:.1%}"

    def test_prediction_available(self):
        """Predictions should be available when enabled."""
        sim = CloudSimulator(
            enabled=True,
            prediction_enabled=True,
            seed=42,
        )

        # Run for a bit
        for t in range(0, 100, 10):
            sim.update(float(t), day_length_seconds=180.0)

        coverage, confidence = sim.get_prediction(60.0)
        assert 0.0 <= coverage <= 1.0
        assert 0.0 <= confidence <= 1.0

    def test_coverage_bounded(self):
        """Coverage should always be between 0 and 1."""
        sim = CloudSimulator(enabled=True, seed=123)

        for t in range(0, 5000, 5):
            coverage = sim.update(float(t), day_length_seconds=180.0)
            assert 0.0 <= coverage <= 1.0, f"Coverage out of bounds at t={t}: {coverage}"


class TestWeatherPatterns:
    """Test weather pattern selection."""

    def test_weather_pattern_changes_with_day(self):
        """Weather pattern should be consistent within a day but can change between days."""
        sim = CloudSimulator(enabled=True, seed=42)

        # Get weather for day 0
        sim.update(0.0, day_length_seconds=180.0)
        day0_pattern = sim.state.weather_pattern

        # Check it's consistent within day
        for t in range(10, 180, 10):
            sim.update(float(t), day_length_seconds=180.0)
            assert sim.state.weather_pattern == day0_pattern


if __name__ == '__main__':
    pytest.main([__file__, '-v'])
