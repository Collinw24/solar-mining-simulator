# models/miner.py
"""
Enhanced miner modeling with realistic behavior.

Features:
- Per-miner efficiency variance (manufacturing differences)
- Startup delay simulation
- Degradation over time
- Chip-level stability profiling
- Power response dynamics
"""

import numpy as np
from dataclasses import dataclass, field
from typing import List, Optional, Dict, Tuple
from enum import Enum


class MinerStatus(Enum):
    """Miner operational status."""
    OFF = "OFF"
    STARTING = "STARTING"
    RUNNING = "RUNNING"
    STOPPING = "STOPPING"
    VOLT_LIMITED = "VOLT_LIMITED"
    PWR_LIMITED = "PWR_LIMITED"
    THERMAL_LIMITED = "THERMAL_LIMITED"
    ERROR = "ERROR"


@dataclass
class HashboardState:
    """State of a single hashboard."""
    board_id: int = 0
    temperature_c: float = 40.0
    hashrate_ths: float = 0.0
    frequency_mhz: float = 545.0
    voltage_mv: float = 1250.0
    efficiency_factor: float = 1.0  # Variance from nominal
    error_count: int = 0
    is_healthy: bool = True


@dataclass
class MinerProfile:
    """
    Per-miner hardware profile representing manufacturing variance.
    Generated once per miner and persists.
    """
    miner_id: int = 0

    # Efficiency variance (-8% to +8% typical)
    efficiency_factor: float = 1.0  # Multiplier on base efficiency

    # Optimal operating point (each miner has slightly different sweet spot)
    optimal_power_offset_kw: float = 0.0  # Offset from nominal

    # Thermal characteristics
    thermal_resistance: float = 1.0  # Higher = runs hotter
    thermal_mass_factor: float = 1.0  # Higher = slower temp changes

    # Stability at high power
    max_stable_power_factor: float = 1.0  # Some units can't hit max power stably

    # Degradation rate
    degradation_rate_factor: float = 1.0  # Higher = degrades faster

    # Hashboard profiles
    hashboard_efficiencies: List[float] = field(default_factory=lambda: [1.0, 1.0, 1.0])


@dataclass
class MinerState:
    """Complete state of a single miner."""
    id: int = 0
    profile: MinerProfile = field(default_factory=MinerProfile)

    # Power
    requested_power_kw: float = 0.0
    actual_power_kw: float = 0.0
    target_power_kw: float = 0.0  # What we're ramping toward

    # Performance
    hashrate_ths: float = 0.0
    efficiency_jth: float = 0.0  # Joules per terahash (lower is better)
    hashes_per_joule: float = 0.0

    # Status
    status: MinerStatus = MinerStatus.OFF
    startup_progress: float = 0.0  # 0.0 to 1.0 during startup
    uptime_seconds: float = 0.0
    total_runtime_seconds: float = 0.0

    # Thermal
    chip_temp_c: float = 40.0
    intake_temp_c: float = 25.0
    fan_speed_pct: float = 0.0

    # Health/Degradation
    health: float = 1.0  # 1.0 = new, degrades over time
    error_count: int = 0
    last_error_time: float = -1.0

    # Hashboards
    hashboards: List[HashboardState] = field(default_factory=list)

    # Timing
    last_power_change_time: float = -1.0
    last_state_change_time: float = -1.0


class MinerModel:
    """
    Realistic ASIC miner simulation.

    Features:
    - Manufacturing variance (each miner is slightly different)
    - Startup delay (3-5 minutes to reach full hashrate)
    - Power ramp rate limiting
    - Thermal effects on performance
    - Degradation over time
    - Per-hashboard simulation
    """

    # Base efficiency curve (power_kw -> hashrate_ths)
    BASE_POWER_HASHRATE_CURVE = [
        (2.568, 95.0),   # Minimum power
        (3.068, 104.0),  # Nominal
        (3.568, 118.0),  # Maximum
    ]

    def __init__(
        self,
        miner_id: int = 0,
        # Power parameters
        nominal_power_kw: float = 3.068,
        min_power_kw: float = 2.568,
        max_power_kw: float = 3.568,
        off_power_kw: float = 0.01,
        # Startup
        startup_time_seconds: float = 180.0,
        startup_power_factor: float = 0.7,
        # Power dynamics
        power_ramp_rate_kw_per_s: float = 0.1,  # Max power change rate
        power_change_cooldown_s: float = 30.0,
        # Variance
        efficiency_variance_pct: float = 0.08,
        degradation_variance_pct: float = 0.20,
        # Profile (or generate random)
        profile: Optional[MinerProfile] = None,
        seed: Optional[int] = None,
    ):
        self.miner_id = miner_id
        self.nominal_power_kw = nominal_power_kw
        self.min_power_kw = min_power_kw
        self.max_power_kw = max_power_kw
        self.off_power_kw = off_power_kw
        self.startup_time = startup_time_seconds
        self.startup_power_factor = startup_power_factor
        self.power_ramp_rate = power_ramp_rate_kw_per_s
        self.power_change_cooldown = power_change_cooldown_s

        # Initialize RNG
        self.rng = np.random.default_rng(seed if seed is not None else miner_id * 12345)

        # Generate or use profile
        if profile is not None:
            self.profile = profile
        else:
            self.profile = self._generate_profile(efficiency_variance_pct, degradation_variance_pct)

        # Build interpolation for hashrate curve
        self._power_points = np.array([p[0] for p in self.BASE_POWER_HASHRATE_CURVE])
        self._hash_points = np.array([p[1] for p in self.BASE_POWER_HASHRATE_CURVE])

        # Initialize state
        self.state = MinerState(
            id=miner_id,
            profile=self.profile,
        )
        self._initialize_hashboards()

    def _generate_profile(
        self,
        efficiency_variance: float,
        degradation_variance: float,
    ) -> MinerProfile:
        """Generate a random but consistent profile for this miner."""
        # Efficiency factor (some units are better/worse)
        efficiency_factor = 1.0 + self.rng.uniform(-efficiency_variance, efficiency_variance)

        # Optimal power offset (sweet spot varies by unit)
        optimal_offset = self.rng.uniform(-0.1, 0.1)

        # Thermal characteristics
        thermal_resistance = 1.0 + self.rng.uniform(-0.15, 0.25)
        thermal_mass = 1.0 + self.rng.uniform(-0.1, 0.1)

        # Max stable power (some units can't hit full power)
        max_stable = 1.0 - self.rng.uniform(0, 0.05)  # Up to 5% reduction

        # Degradation rate
        degradation_factor = 1.0 + self.rng.uniform(-degradation_variance, degradation_variance)

        # Hashboard efficiencies (3 boards with variance)
        board_efficiencies = [
            1.0 + self.rng.uniform(-0.05, 0.05) for _ in range(3)
        ]

        return MinerProfile(
            miner_id=self.miner_id,
            efficiency_factor=efficiency_factor,
            optimal_power_offset_kw=optimal_offset,
            thermal_resistance=thermal_resistance,
            thermal_mass_factor=thermal_mass,
            max_stable_power_factor=max_stable,
            degradation_rate_factor=degradation_factor,
            hashboard_efficiencies=board_efficiencies,
        )

    def _initialize_hashboards(self):
        """Initialize hashboard states."""
        self.state.hashboards = []
        for i in range(3):
            board = HashboardState(
                board_id=i,
                efficiency_factor=self.profile.hashboard_efficiencies[i],
            )
            self.state.hashboards.append(board)

    def _base_hashrate_at_power(self, power_kw: float) -> float:
        """Get base hashrate (before profile adjustments) at given power."""
        if power_kw < self.min_power_kw:
            return 0.0
        power_kw = np.clip(power_kw, self.min_power_kw, self.max_power_kw)
        return float(np.interp(power_kw, self._power_points, self._hash_points))

    def _effective_hashrate(
        self,
        power_kw: float,
        startup_progress: float,
        thermal_factor: float,
    ) -> float:
        """Calculate effective hashrate considering all factors."""
        base_hashrate = self._base_hashrate_at_power(power_kw)

        if base_hashrate <= 0:
            return 0.0

        # Apply profile efficiency factor
        hashrate = base_hashrate * self.profile.efficiency_factor

        # Apply health degradation
        hashrate *= self.state.health

        # Apply startup progress
        hashrate *= startup_progress

        # Apply thermal effects (reduced hashrate when hot)
        hashrate *= thermal_factor

        return max(0.0, hashrate)

    def update(
        self,
        dt_seconds: float,
        requested_power_kw: float,
        current_time: float,
        available_power_kw: Optional[float] = None,
        voltage_ok: bool = True,
        ambient_temp_c: float = 25.0,
    ) -> MinerState:
        """
        Update miner state for one time step.

        Args:
            dt_seconds: Time step in seconds
            requested_power_kw: Requested power level
            current_time: Current simulation time
            available_power_kw: Power limit from system (None = unlimited)
            voltage_ok: Whether battery voltage is acceptable
            ambient_temp_c: Ambient temperature for thermal calculations

        Returns:
            Updated miner state
        """
        if dt_seconds <= 0:
            return self.state

        self.state.requested_power_kw = requested_power_kw
        self.state.intake_temp_c = ambient_temp_c

        # Determine target power
        if not voltage_ok:
            target_power = self.off_power_kw
            new_status = MinerStatus.VOLT_LIMITED
        elif requested_power_kw < self.min_power_kw:
            target_power = self.off_power_kw
            new_status = MinerStatus.OFF
        else:
            # Clamp to max stable power for this unit
            max_stable = self.max_power_kw * self.profile.max_stable_power_factor
            target_power = np.clip(requested_power_kw, self.min_power_kw, max_stable)

            # Apply system power limit
            if available_power_kw is not None and target_power > available_power_kw:
                target_power = max(self.off_power_kw, available_power_kw)
                if target_power >= self.min_power_kw:
                    new_status = MinerStatus.PWR_LIMITED
                else:
                    target_power = self.off_power_kw
                    new_status = MinerStatus.OFF
            else:
                new_status = MinerStatus.RUNNING

        self.state.target_power_kw = target_power

        # Handle state transitions
        prev_status = self.state.status
        is_turning_on = (
            prev_status in [MinerStatus.OFF, MinerStatus.STOPPING] and
            new_status not in [MinerStatus.OFF, MinerStatus.VOLT_LIMITED]
        )
        is_turning_off = (
            prev_status not in [MinerStatus.OFF, MinerStatus.STOPPING] and
            new_status == MinerStatus.OFF
        )

        if is_turning_on:
            self.state.status = MinerStatus.STARTING
            self.state.startup_progress = 0.0
            self.state.last_state_change_time = current_time
        elif is_turning_off:
            self.state.status = MinerStatus.STOPPING
            self.state.last_state_change_time = current_time
        elif self.state.status == MinerStatus.STARTING:
            # Progress through startup
            self.state.startup_progress += dt_seconds / self.startup_time
            if self.state.startup_progress >= 1.0:
                self.state.startup_progress = 1.0
                self.state.status = new_status
        elif self.state.status == MinerStatus.STOPPING:
            # Quick shutdown (faster than startup)
            self.state.startup_progress -= dt_seconds / (self.startup_time * 0.2)
            if self.state.startup_progress <= 0:
                self.state.startup_progress = 0.0
                self.state.status = MinerStatus.OFF
        else:
            self.state.status = new_status

        # Ramp power toward target
        power_diff = target_power - self.state.actual_power_kw
        max_change = self.power_ramp_rate * dt_seconds

        if abs(power_diff) <= max_change:
            self.state.actual_power_kw = target_power
        else:
            self.state.actual_power_kw += np.sign(power_diff) * max_change

        # Handle startup power draw
        if self.state.status == MinerStatus.STARTING:
            # During startup, power draw is different
            self.state.actual_power_kw = target_power * (
                self.startup_power_factor +
                (1 - self.startup_power_factor) * self.state.startup_progress
            )

        # Update thermal (simplified - full thermal model is in thermal.py)
        self._update_thermal_simple(dt_seconds, ambient_temp_c)

        # Calculate thermal throttle factor
        thermal_factor = self._get_thermal_factor()
        if thermal_factor < 1.0 and self.state.status == MinerStatus.RUNNING:
            self.state.status = MinerStatus.THERMAL_LIMITED

        # Calculate hashrate
        self.state.hashrate_ths = self._effective_hashrate(
            self.state.actual_power_kw,
            self.state.startup_progress if self.state.status != MinerStatus.OFF else 0.0,
            thermal_factor,
        )

        # Calculate efficiency
        if self.state.hashrate_ths > 0 and self.state.actual_power_kw > 0:
            # J/TH = (kW * 1000) / TH/s = W / TH/s
            self.state.efficiency_jth = (self.state.actual_power_kw * 1000) / self.state.hashrate_ths
            # TH/J = TH/s / W
            self.state.hashes_per_joule = self.state.hashrate_ths / (self.state.actual_power_kw * 1000)
        else:
            self.state.efficiency_jth = 0.0
            self.state.hashes_per_joule = 0.0

        # Update runtime tracking
        if self.state.status not in [MinerStatus.OFF, MinerStatus.STOPPING]:
            self.state.uptime_seconds += dt_seconds
            self.state.total_runtime_seconds += dt_seconds

        # Apply degradation
        self._apply_degradation(dt_seconds)

        # Update hashboards
        self._update_hashboards()

        return self.state

    def _update_thermal_simple(self, dt_seconds: float, ambient_temp_c: float):
        """Simple thermal update (for when not using full thermal model)."""
        if self.state.actual_power_kw <= self.off_power_kw:
            # Cooling down
            temp_diff = self.state.chip_temp_c - ambient_temp_c
            self.state.chip_temp_c -= temp_diff * 0.05 * dt_seconds
        else:
            # Heating up
            power_factor = self.state.actual_power_kw / self.nominal_power_kw
            target_temp = ambient_temp_c + 40 * power_factor * self.profile.thermal_resistance
            temp_diff = target_temp - self.state.chip_temp_c
            thermal_response = 0.02 / self.profile.thermal_mass_factor
            self.state.chip_temp_c += temp_diff * thermal_response * dt_seconds

        # Update fan speed
        if self.state.chip_temp_c < 50:
            self.state.fan_speed_pct = 30.0
        elif self.state.chip_temp_c < 70:
            self.state.fan_speed_pct = 30 + (self.state.chip_temp_c - 50) * 3
        else:
            self.state.fan_speed_pct = min(100, 90 + (self.state.chip_temp_c - 70) * 2)

    def _get_thermal_factor(self) -> float:
        """Get performance factor based on temperature."""
        if self.state.chip_temp_c <= 80:
            return 1.0
        elif self.state.chip_temp_c <= 90:
            return 1.0 - (self.state.chip_temp_c - 80) * 0.03
        elif self.state.chip_temp_c <= 100:
            return 0.7 - (self.state.chip_temp_c - 90) * 0.05
        else:
            return 0.2  # Severely throttled

    def _apply_degradation(self, dt_seconds: float):
        """Apply runtime-based degradation."""
        if self.state.status in [MinerStatus.OFF, MinerStatus.STOPPING]:
            return

        # Base degradation rate: ~5% per 10,000 hours
        base_rate = 0.05 / (10000 * 3600)  # Per second

        # Adjust for this unit's degradation factor
        rate = base_rate * self.profile.degradation_rate_factor

        # High temperature accelerates degradation
        if self.state.chip_temp_c > 80:
            temp_factor = 1 + (self.state.chip_temp_c - 80) * 0.1
            rate *= temp_factor

        # High power accelerates degradation
        if self.state.actual_power_kw > self.nominal_power_kw:
            power_factor = 1 + (self.state.actual_power_kw - self.nominal_power_kw) * 0.5
            rate *= power_factor

        self.state.health = max(0.5, self.state.health - rate * dt_seconds)

    def _update_hashboards(self):
        """Update individual hashboard states."""
        for i, board in enumerate(self.state.hashboards):
            if self.state.hashrate_ths > 0:
                # Distribute hashrate across boards with variance
                board.hashrate_ths = (
                    self.state.hashrate_ths / 3 * board.efficiency_factor
                )
                board.temperature_c = self.state.chip_temp_c + self.rng.uniform(-3, 5)
            else:
                board.hashrate_ths = 0.0
                board.temperature_c = self.state.intake_temp_c

    def get_optimal_power(self) -> float:
        """Get this miner's optimal power point for efficiency."""
        return self.nominal_power_kw + self.profile.optimal_power_offset_kw

    def reset(self):
        """Reset miner to initial state (but keep profile)."""
        profile = self.profile
        self.state = MinerState(
            id=self.miner_id,
            profile=profile,
        )
        self._initialize_hashboards()
