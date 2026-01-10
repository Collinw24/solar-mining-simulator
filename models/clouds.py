# models/clouds.py
"""
Cloud and weather simulation for realistic solar variability.

Features:
- Discrete cloud events with realistic timing and coverage
- Weather patterns (clear, partly cloudy, overcast)
- Cloud movement simulation with vectors/velocity
- Prediction simulation for testing predictive controllers
"""

import numpy as np
from dataclasses import dataclass, field
from typing import List, Optional, Tuple
from enum import Enum
import math


class WeatherPattern(Enum):
    """Weather pattern types affecting cloud behavior."""
    CLEAR = "clear"
    PARTLY_CLOUDY = "partly_cloudy"
    OVERCAST = "overcast"
    STORMY = "stormy"


@dataclass
class CloudEvent:
    """A single cloud event affecting solar output."""
    start_time: float  # Simulation time when cloud starts approaching
    peak_time: float  # Time of maximum coverage
    end_time: float  # Time when cloud clears
    max_coverage: float  # Peak reduction (0.0 = no effect, 1.0 = complete block)
    ramp_up_time: float  # Seconds to reach peak
    ramp_down_time: float  # Seconds to clear

    # Movement properties (for prediction)
    direction_degrees: float = 0.0  # Direction cloud is moving (0 = North)
    velocity_mps: float = 5.0  # Speed in meters per second

    def get_coverage_at_time(self, current_time: float) -> float:
        """Get the coverage factor at a specific time."""
        if current_time < self.start_time or current_time > self.end_time:
            return 0.0

        if current_time <= self.peak_time:
            # Ramping up
            elapsed = current_time - self.start_time
            if self.ramp_up_time > 0:
                progress = min(1.0, elapsed / self.ramp_up_time)
            else:
                progress = 1.0
            return self.max_coverage * progress
        else:
            # Ramping down
            elapsed = current_time - self.peak_time
            total_down = self.end_time - self.peak_time
            if total_down > 0:
                progress = max(0.0, 1.0 - elapsed / total_down)
            else:
                progress = 0.0
            return self.max_coverage * progress


@dataclass
class CloudState:
    """Current state of the cloud simulation."""
    current_coverage: float = 0.0  # Current total coverage factor
    weather_pattern: WeatherPattern = WeatherPattern.CLEAR
    active_events: List[CloudEvent] = field(default_factory=list)
    upcoming_events: List[CloudEvent] = field(default_factory=list)

    # Prediction data (what the "sky camera" sees)
    predicted_coverage_1min: float = 0.0
    predicted_coverage_5min: float = 0.0
    prediction_confidence: float = 0.0


class CloudSimulator:
    """
    Simulates cloud cover and weather patterns.

    Features:
    - Random cloud event generation based on weather pattern
    - Realistic ramp-up/ramp-down behavior
    - Prediction simulation for testing predictive controllers
    - Multiple overlapping cloud events
    """

    def __init__(
        self,
        enabled: bool = True,
        seed: Optional[int] = None,
        # Event generation parameters
        min_event_interval: float = 30.0,  # Minimum seconds between events
        max_event_interval: float = 300.0,  # Maximum seconds between events
        min_duration: float = 10.0,
        max_duration: float = 120.0,
        min_coverage: float = 0.1,
        max_coverage: float = 0.9,
        ramp_up_seconds: float = 5.0,
        ramp_down_seconds: float = 8.0,
        # Weather probabilities
        clear_probability: float = 0.3,
        partly_cloudy_probability: float = 0.5,
        overcast_probability: float = 0.2,
        # Prediction simulation
        prediction_enabled: bool = True,
        prediction_accuracy: float = 0.85,
        prediction_horizon: float = 60.0,
    ):
        self.enabled = enabled
        self.rng = np.random.default_rng(seed)

        self.min_event_interval = min_event_interval
        self.max_event_interval = max_event_interval
        self.min_duration = min_duration
        self.max_duration = max_duration
        self.min_coverage = min_coverage
        self.max_coverage = max_coverage
        self.ramp_up_seconds = ramp_up_seconds
        self.ramp_down_seconds = ramp_down_seconds

        # Normalize probabilities
        total_prob = clear_probability + partly_cloudy_probability + overcast_probability
        self.weather_probabilities = {
            WeatherPattern.CLEAR: clear_probability / total_prob,
            WeatherPattern.PARTLY_CLOUDY: partly_cloudy_probability / total_prob,
            WeatherPattern.OVERCAST: overcast_probability / total_prob,
        }

        self.prediction_enabled = prediction_enabled
        self.prediction_accuracy = prediction_accuracy
        self.prediction_horizon = prediction_horizon

        # State
        self.state = CloudState()
        self._next_event_time = 0.0
        self._day_weather: Optional[WeatherPattern] = None

    def _select_weather_pattern(self) -> WeatherPattern:
        """Select a weather pattern for the current day."""
        rand = self.rng.random()
        cumulative = 0.0
        for pattern, prob in self.weather_probabilities.items():
            cumulative += prob
            if rand <= cumulative:
                return pattern
        return WeatherPattern.PARTLY_CLOUDY

    def _generate_cloud_event(self, current_time: float) -> CloudEvent:
        """Generate a new cloud event based on current weather pattern."""
        pattern = self.state.weather_pattern

        # Adjust parameters based on weather
        if pattern == WeatherPattern.CLEAR:
            # Rare, small clouds
            max_cov = min(self.max_coverage, 0.3)
            duration_factor = 0.5
        elif pattern == WeatherPattern.OVERCAST:
            # Frequent, heavy clouds
            max_cov = max(self.min_coverage, 0.6)
            duration_factor = 2.0
        else:  # PARTLY_CLOUDY
            max_cov = self.max_coverage
            duration_factor = 1.0

        # Generate event parameters
        coverage = self.rng.uniform(self.min_coverage, max_cov)
        duration = self.rng.uniform(self.min_duration, self.max_duration) * duration_factor

        # Cloud movement
        direction = self.rng.uniform(0, 360)
        velocity = self.rng.uniform(2, 15)  # m/s

        # Timing
        ramp_up = self.ramp_up_seconds * (0.5 + self.rng.random())
        ramp_down = self.ramp_down_seconds * (0.5 + self.rng.random())

        return CloudEvent(
            start_time=current_time,
            peak_time=current_time + ramp_up,
            end_time=current_time + ramp_up + duration + ramp_down,
            max_coverage=coverage,
            ramp_up_time=ramp_up,
            ramp_down_time=ramp_down,
            direction_degrees=direction,
            velocity_mps=velocity,
        )

    def _schedule_next_event(self, current_time: float):
        """Schedule the next cloud event."""
        pattern = self.state.weather_pattern

        # Adjust interval based on weather
        if pattern == WeatherPattern.CLEAR:
            interval_factor = 3.0  # Less frequent
        elif pattern == WeatherPattern.OVERCAST:
            interval_factor = 0.3  # Very frequent
        else:
            interval_factor = 1.0

        base_interval = self.rng.uniform(self.min_event_interval, self.max_event_interval)
        self._next_event_time = current_time + base_interval * interval_factor

    def update(self, current_time: float, day_length_seconds: float = 180.0) -> float:
        """
        Update cloud simulation and return current coverage factor.

        Args:
            current_time: Current simulation time in seconds
            day_length_seconds: Length of one simulation day

        Returns:
            Coverage factor (0.0 = clear, 1.0 = completely blocked)
        """
        if not self.enabled:
            self.state.current_coverage = 0.0
            return 0.0

        # Check if it's a new day - select new weather pattern
        if day_length_seconds > 0:
            current_day = int(current_time / day_length_seconds)
            # Use day number as seed for consistent weather per day
            if self._day_weather is None or (current_time % day_length_seconds) < 1.0:
                self.rng = np.random.default_rng(current_day * 12345)
                self._day_weather = self._select_weather_pattern()
                self.state.weather_pattern = self._day_weather
                self._schedule_next_event(current_time)

        # Check if we should generate a new event
        if current_time >= self._next_event_time:
            new_event = self._generate_cloud_event(current_time)
            self.state.active_events.append(new_event)
            self._schedule_next_event(current_time)

        # Update active events and calculate total coverage
        still_active = []
        total_coverage = 0.0

        for event in self.state.active_events:
            coverage = event.get_coverage_at_time(current_time)
            if coverage > 0 or current_time < event.end_time:
                still_active.append(event)
                # Combine coverage (not quite additive - diminishing returns)
                total_coverage = 1.0 - (1.0 - total_coverage) * (1.0 - coverage)

        self.state.active_events = still_active
        self.state.current_coverage = min(1.0, total_coverage)

        # Update predictions
        if self.prediction_enabled:
            self._update_predictions(current_time)

        return self.state.current_coverage

    def _update_predictions(self, current_time: float):
        """Update simulated predictions (what a sky camera would see)."""
        # Calculate actual future coverage
        future_1min = self._calculate_future_coverage(current_time, 60.0)
        future_5min = self._calculate_future_coverage(current_time, 300.0)

        # Add prediction error
        error_1min = self.rng.normal(0, 0.1 * (1 - self.prediction_accuracy))
        error_5min = self.rng.normal(0, 0.2 * (1 - self.prediction_accuracy))

        self.state.predicted_coverage_1min = np.clip(future_1min + error_1min, 0, 1)
        self.state.predicted_coverage_5min = np.clip(future_5min + error_5min, 0, 1)

        # Confidence decreases with horizon and increases with stability
        coverage_change = abs(future_1min - self.state.current_coverage)
        self.state.prediction_confidence = self.prediction_accuracy * (1 - coverage_change * 0.5)

    def _calculate_future_coverage(self, current_time: float, horizon: float) -> float:
        """Calculate expected coverage at a future time."""
        future_time = current_time + horizon
        total_coverage = 0.0

        for event in self.state.active_events:
            coverage = event.get_coverage_at_time(future_time)
            total_coverage = 1.0 - (1.0 - total_coverage) * (1.0 - coverage)

        return min(1.0, total_coverage)

    def get_prediction(self, horizon_seconds: float) -> Tuple[float, float]:
        """
        Get predicted coverage for a given horizon.

        Returns:
            Tuple of (predicted_coverage, confidence)
        """
        if not self.prediction_enabled:
            return self.state.current_coverage, 0.5

        if horizon_seconds <= 60:
            return self.state.predicted_coverage_1min, self.state.prediction_confidence
        elif horizon_seconds <= 300:
            # Interpolate
            factor = (horizon_seconds - 60) / 240
            coverage = (
                self.state.predicted_coverage_1min * (1 - factor) +
                self.state.predicted_coverage_5min * factor
            )
            confidence = self.state.prediction_confidence * (1 - factor * 0.3)
            return coverage, confidence
        else:
            return self.state.predicted_coverage_5min, self.state.prediction_confidence * 0.5

    def set_weather(self, pattern: WeatherPattern):
        """Manually set the weather pattern."""
        self.state.weather_pattern = pattern
        self._day_weather = pattern

    def set_coverage(self, coverage: float):
        """Manually set coverage (disables automatic generation temporarily)."""
        self.state.current_coverage = coverage

    def reset(self):
        """Reset cloud simulation state."""
        self.state = CloudState()
        self._next_event_time = 0.0
        self._day_weather = None
