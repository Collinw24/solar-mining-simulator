# simulation_v2.py
"""
Enhanced simulation engine integrating all physics models.

This version includes:
- Realistic LiFePO4 battery model
- Cloud event simulation with prediction
- Thermal modeling for miners and facility
- Inverter efficiency
- Per-miner variance and startup delays
"""

import numpy as np
from dataclasses import dataclass, field, asdict
from typing import List, Dict, Tuple, Deque, Optional
from collections import deque
import traceback

# Import new models
from models.battery import BatteryModel, BatteryState
from models.clouds import CloudSimulator, CloudState, WeatherPattern
from models.thermal import ThermalModel, ThermalState
from models.inverter import InverterModel
from models.miner import MinerModel, MinerState, MinerStatus, MinerProfile
from models.allocation import AllocationConfig, MinerAllocationState, allocate_power, calculate_target_power

# Import config system
from config import get_config

# Constants from config
cfg = get_config()
INTERNAL_SIM_STEP_SECONDS = cfg.get('simulation.internal_step_seconds', 1.0)


@dataclass
class EnhancedSimulationState:
    """Complete state of the enhanced simulation."""
    # Time
    time_seconds: float = 0.0
    delta_time: float = 1.0

    # Solar
    max_solar_kw: float = 60.0
    day_length_seconds: float = 180.0
    raw_solar_kw: float = 0.0  # Before clouds
    current_solar_kw: float = 0.0  # After clouds
    solar_after_inverter_kw: float = 0.0  # After inverter losses
    solar_history: Deque[Tuple[float, float]] = field(
        default_factory=lambda: deque(maxlen=120)
    )

    # Cloud state
    cloud_coverage: float = 0.0
    weather_pattern: str = "CLEAR"
    predicted_coverage_1min: float = 0.0
    predicted_coverage_5min: float = 0.0
    prediction_confidence: float = 0.0

    # Battery (summary - full state in battery model)
    battery_soc: float = 0.98
    battery_voltage: float = 51.2
    battery_power_kw: float = 0.0
    battery_health: float = 1.0
    battery_capacity_kwh: float = 20.0
    battery_energy_kwh: float = 19.6
    battery_cycles: float = 0.0
    battery_temp_c: float = 25.0

    # Inverter
    inverter_efficiency: float = 0.95
    inverter_temp_c: float = 35.0
    inverter_output_kw: float = 0.0

    # Thermal
    ambient_temp_c: float = 25.0
    container_temp_c: float = 30.0
    max_chip_temp_c: float = 40.0
    cooling_power_w: float = 0.0

    # Miners (summary)
    num_miners: int = 20
    miners_on: int = 0
    miners_starting: int = 0
    miners_throttled: int = 0
    total_requested_power_kw: float = 0.0
    total_actual_power_kw: float = 0.0
    total_hashrate_ths: float = 0.0
    average_efficiency_jth: float = 0.0

    # System
    base_load_kw: float = 0.4
    total_load_kw: float = 0.4
    net_power_kw: float = 0.0

    # Uptime tracking
    total_mine_uptime_seconds: float = 0.0

    # Controller
    controller_type: str = "Advanced"
    last_controller_run_time: float = -5.0

    # Running state
    is_running: bool = False


class EnhancedSimulator:
    """
    Enhanced simulation engine with full physics models.
    """

    def __init__(
        self,
        num_miners: int = 20,
        battery_capacity_kwh: float = 20.0,
        max_solar_kw: float = 60.0,
        day_length_seconds: float = 180.0,
        enable_clouds: bool = True,
        enable_thermal: bool = True,
        enable_inverter_losses: bool = True,
        seed: Optional[int] = None,
    ):
        self.cfg = get_config()
        self.rng = np.random.default_rng(seed)

        # Initialize state
        self.state = EnhancedSimulationState(
            max_solar_kw=max_solar_kw,
            day_length_seconds=day_length_seconds,
            num_miners=num_miners,
            battery_capacity_kwh=battery_capacity_kwh,
        )

        # Initialize battery model
        self.battery = BatteryModel(
            cells_in_series=self.cfg.get('battery.cells_in_series', 16),
            base_capacity_kwh=battery_capacity_kwh,
            initial_soc=self.cfg.get('controller.soc_target_high', 0.98),
            simulate_cells=False,  # Can enable for detailed simulation
        )

        # Initialize cloud simulator
        self.clouds = CloudSimulator(
            enabled=enable_clouds,
            seed=seed,
            min_event_interval=self.cfg.get('clouds.min_event_interval_seconds', 30.0),
            max_event_interval=self.cfg.get('clouds.max_event_interval_seconds', 300.0),
            prediction_enabled=self.cfg.get('prediction.enabled', True),
            prediction_accuracy=self.cfg.get('prediction.sky_camera_accuracy', 0.85),
        )
        self.enable_clouds = enable_clouds

        # Initialize thermal model
        self.thermal = ThermalModel(
            ambient_temp_c=self.cfg.get('cooling.ambient_temp_c', 25.0),
            container_thermal_mass_j_per_c=self.cfg.get('cooling.container_thermal_mass_j_per_c', 50000.0),
            max_cooling_power_w=self.cfg.get('cooling.max_cooling_power_w', 5000.0),
        )
        self.enable_thermal = enable_thermal

        # Initialize inverter model
        self.inverter = InverterModel(
            rated_capacity_kw=max_solar_kw,
        )
        self.enable_inverter_losses = enable_inverter_losses

        # Initialize miners with individual models
        self.miners: List[MinerModel] = []
        self._initialize_miners(num_miners)

        # Allocation config
        self.alloc_config = AllocationConfig(
            min_power_kw=self.cfg.get('miners.min_power_kw', 2.568),
            max_power_kw=self.cfg.get('miners.max_power_kw', 3.568),
            off_power_kw=self.cfg.get('miners.off_power_kw', 0.01),
            power_step_kw=self.cfg.get('controller.power_step_kw', 0.1),
            power_change_cooldown_s=self.cfg.get('miners.power_change_cooldown_seconds', 30.0),
        )

        # Sync initial state
        self._sync_state_from_models()

    def _initialize_miners(self, num_miners: int):
        """Initialize miner models with variance."""
        self.miners = []
        for i in range(num_miners):
            miner = MinerModel(
                miner_id=i,
                nominal_power_kw=self.cfg.get('miners.nominal_power_kw', 3.068),
                min_power_kw=self.cfg.get('miners.min_power_kw', 2.568),
                max_power_kw=self.cfg.get('miners.max_power_kw', 3.568),
                startup_time_seconds=self.cfg.get('miners.startup_time_seconds', 180.0),
                efficiency_variance_pct=self.cfg.get('miners.efficiency_variance_pct', 0.08),
                seed=i * 12345,
            )
            self.miners.append(miner)

    def update_num_miners(self, num_miners: int):
        """Add or remove miners."""
        current = len(self.miners)
        if num_miners > current:
            for i in range(current, num_miners):
                miner = MinerModel(
                    miner_id=i,
                    nominal_power_kw=self.cfg.get('miners.nominal_power_kw', 3.068),
                    min_power_kw=self.cfg.get('miners.min_power_kw', 2.568),
                    max_power_kw=self.cfg.get('miners.max_power_kw', 3.568),
                    startup_time_seconds=self.cfg.get('miners.startup_time_seconds', 180.0),
                    seed=i * 12345,
                )
                self.miners.append(miner)
        elif num_miners < current:
            self.miners = self.miners[:num_miners]
        self.state.num_miners = len(self.miners)

    def update_solar(self) -> float:
        """Calculate current solar power including cloud effects."""
        if self.state.day_length_seconds <= 0:
            self.state.raw_solar_kw = 0.0
            self.state.current_solar_kw = 0.0
            return 0.0

        # Base solar from day cycle
        angle = (2 * np.pi * (self.state.time_seconds % self.state.day_length_seconds)) / self.state.day_length_seconds
        base_solar = self.state.max_solar_kw * max(0, np.sin(angle))

        # Add realistic noise
        noise_factor = self.cfg.get('solar.noise_std_dev_factor', 0.02)
        current_output_factor = max(0, np.sin(angle))
        noise_std = self.state.max_solar_kw * noise_factor * current_output_factor
        noise = self.rng.normal(0, noise_std) if noise_std > 0 else 0

        self.state.raw_solar_kw = max(0, base_solar + noise)

        # Apply cloud effects
        if self.enable_clouds:
            cloud_coverage = self.clouds.update(
                self.state.time_seconds,
                self.state.day_length_seconds,
            )
            self.state.cloud_coverage = cloud_coverage
            self.state.weather_pattern = self.clouds.state.weather_pattern.value
            self.state.predicted_coverage_1min = self.clouds.state.predicted_coverage_1min
            self.state.predicted_coverage_5min = self.clouds.state.predicted_coverage_5min
            self.state.prediction_confidence = self.clouds.state.prediction_confidence

            self.state.current_solar_kw = self.state.raw_solar_kw * (1.0 - cloud_coverage)
        else:
            self.state.current_solar_kw = self.state.raw_solar_kw

        # Record history
        self.state.solar_history.append((self.state.time_seconds, self.state.current_solar_kw))

        return self.state.current_solar_kw

    def get_solar_trend_kw_per_minute(self) -> float:
        """Calculate solar trend from history."""
        if len(self.state.solar_history) < 2:
            return 0.0
        try:
            times = np.array([t for t, p in self.state.solar_history])
            powers = np.array([p for t, p in self.state.solar_history])
            time_diff = times[-1] - times[0]
            if time_diff < 1.0:
                return 0.0
            coeffs = np.polyfit(times, powers, 1)
            return coeffs[0] * 60.0
        except:
            return 0.0

    def is_night(self) -> bool:
        """Check if it's nighttime."""
        if self.state.day_length_seconds <= 0:
            return True
        time_in_cycle = self.state.time_seconds % self.state.day_length_seconds
        sunset_time = self.state.day_length_seconds / 2.0
        return time_in_cycle >= sunset_time

    def step(self, controller_decisions: List[Tuple[int, float]]) -> EnhancedSimulationState:
        """
        Execute one simulation step.

        Args:
            controller_decisions: List of (miner_id, requested_power_kw) tuples

        Returns:
            Updated simulation state
        """
        dt = INTERNAL_SIM_STEP_SECONDS
        self.state.delta_time = dt

        # 1. Update solar (including clouds)
        solar_dc = self.update_solar()

        # 2. Process through inverter
        if self.enable_inverter_losses and solar_dc > 0:
            solar_ac, inverter_loss = self.inverter.process_power(
                solar_dc, dt, self.state.ambient_temp_c
            )
            self.state.solar_after_inverter_kw = solar_ac
            self.state.inverter_efficiency = self.inverter.state.efficiency
            self.state.inverter_temp_c = self.inverter.state.temperature_c
            self.state.inverter_output_kw = solar_ac
        else:
            self.state.solar_after_inverter_kw = solar_dc
            self.state.inverter_efficiency = 1.0
            self.state.inverter_output_kw = solar_dc

        # 3. Calculate base load
        num_active = sum(1 for m in self.miners if m.state.status not in [MinerStatus.OFF, MinerStatus.STOPPING])
        fan_load = num_active * self.cfg.get('base_loads.fan_per_miner_kw', 0.015)
        self.state.base_load_kw = self.cfg.get('base_loads.inverter_network_kw', 0.4) + fan_load

        # 4. Update miners with controller decisions
        decisions_dict = dict(controller_decisions)
        voltage_ok = self.battery.state.pack_voltage >= self.cfg.get('battery.low_voltage_shutdown', 48.0)

        miner_powers = {}
        total_requested = 0.0
        total_actual = 0.0
        total_hashrate = 0.0
        miners_on = 0
        miners_starting = 0
        miners_throttled = 0

        for miner in self.miners:
            requested_power = decisions_dict.get(miner.miner_id, 0.0)
            total_requested += requested_power

            # Update miner
            miner.update(
                dt_seconds=dt,
                requested_power_kw=requested_power,
                current_time=self.state.time_seconds,
                voltage_ok=voltage_ok,
                ambient_temp_c=self.state.container_temp_c if self.enable_thermal else 25.0,
            )

            miner_powers[miner.miner_id] = miner.state.actual_power_kw
            total_actual += miner.state.actual_power_kw
            total_hashrate += miner.state.hashrate_ths

            if miner.state.status == MinerStatus.STARTING:
                miners_starting += 1
            elif miner.state.status not in [MinerStatus.OFF, MinerStatus.STOPPING]:
                miners_on += 1
            if miner.state.status == MinerStatus.THERMAL_LIMITED:
                miners_throttled += 1

        self.state.total_requested_power_kw = total_requested
        self.state.total_actual_power_kw = total_actual
        self.state.total_hashrate_ths = total_hashrate
        self.state.miners_on = miners_on
        self.state.miners_starting = miners_starting
        self.state.miners_throttled = miners_throttled

        if total_actual > 0 and total_hashrate > 0:
            self.state.average_efficiency_jth = (total_actual * 1000) / total_hashrate
        else:
            self.state.average_efficiency_jth = 0.0

        # 5. Update thermal model
        if self.enable_thermal:
            self.thermal.update(
                dt_seconds=dt,
                miner_powers_kw=miner_powers,
                ambient_temp_c=self.state.ambient_temp_c,
            )
            self.state.container_temp_c = self.thermal.state.facility.container_temp_c
            self.state.cooling_power_w = self.thermal.state.facility.cooling_power_w
            self.state.max_chip_temp_c = self.thermal.get_max_chip_temp()

        # 6. Calculate total load and net power
        self.state.total_load_kw = total_actual + self.state.base_load_kw
        self.state.net_power_kw = self.state.solar_after_inverter_kw - self.state.total_load_kw

        # 7. Update battery
        actual_power, energy_change = self.battery.update(
            dt_seconds=dt,
            power_request_kw=self.state.net_power_kw,
            ambient_temp_c=self.state.ambient_temp_c,
            min_soc=self.cfg.get('controller.min_batt_discharge_soc', 0.20),
        )

        # Sync battery state
        self.state.battery_soc = self.battery.state.soc
        self.state.battery_voltage = self.battery.state.pack_voltage
        self.state.battery_power_kw = actual_power
        self.state.battery_health = self.battery.state.health
        self.state.battery_capacity_kwh = self.battery.state.capacity_kwh
        self.state.battery_energy_kwh = self.battery.state.energy_kwh
        self.state.battery_cycles = self.battery.state.equivalent_cycles
        self.state.battery_temp_c = self.battery.state.temperature_c

        # 8. Update uptime tracking
        if miners_on > 0 or miners_starting > 0:
            self.state.total_mine_uptime_seconds += dt

        # 9. Advance time
        self.state.time_seconds += dt

        return self.state

    def _sync_state_from_models(self):
        """Sync state dataclass from model states."""
        self.state.battery_soc = self.battery.state.soc
        self.state.battery_voltage = self.battery.state.pack_voltage
        self.state.battery_health = self.battery.state.health
        self.state.battery_capacity_kwh = self.battery.state.capacity_kwh
        self.state.battery_energy_kwh = self.battery.state.energy_kwh
        self.state.container_temp_c = self.thermal.state.facility.container_temp_c
        self.state.ambient_temp_c = self.thermal.state.facility.ambient_temp_c

    def get_miner_states(self) -> List[MinerState]:
        """Get list of all miner states."""
        return [m.state for m in self.miners]

    def get_miner_allocation_states(self) -> List[MinerAllocationState]:
        """Get miner states formatted for allocation algorithm."""
        return [
            MinerAllocationState(
                miner_id=m.miner_id,
                current_power_kw=m.state.actual_power_kw,
                requested_power_kw=m.state.requested_power_kw,
                last_power_change_time=m.state.last_power_change_time,
                total_runtime_seconds=m.state.total_runtime_seconds,
                efficiency_factor=m.profile.efficiency_factor,
                thermal_throttle=1.0 if m.state.status != MinerStatus.THERMAL_LIMITED else 0.8,
                is_available=m.state.status != MinerStatus.ERROR,
            )
            for m in self.miners
        ]

    def get_cloud_prediction(self, horizon_seconds: float = 60.0) -> Tuple[float, float]:
        """Get cloud coverage prediction."""
        return self.clouds.get_prediction(horizon_seconds)

    def set_ambient_temp(self, temp_c: float):
        """Set ambient temperature."""
        self.state.ambient_temp_c = temp_c
        self.thermal.set_ambient_temp(temp_c)

    def set_weather(self, pattern: WeatherPattern):
        """Manually set weather pattern."""
        self.clouds.set_weather(pattern)

    def reset(self):
        """Reset simulation to initial state."""
        self.state = EnhancedSimulationState(
            max_solar_kw=self.state.max_solar_kw,
            day_length_seconds=self.state.day_length_seconds,
            num_miners=len(self.miners),
            battery_capacity_kwh=self.battery.state.base_capacity_kwh,
        )

        self.battery.reset()
        self.clouds.reset()
        self.thermal.reset()
        self.inverter.reset()

        for miner in self.miners:
            miner.reset()

        self._sync_state_from_models()

    def get_state_dict(self) -> Dict:
        """Get serializable state dictionary."""
        state_dict = asdict(self.state)
        state_dict['solar_history'] = list(self.state.solar_history)

        # Add miner details
        state_dict['miner_details'] = [
            {
                'id': m.miner_id,
                'status': m.state.status.value,
                'power_kw': m.state.actual_power_kw,
                'hashrate_ths': m.state.hashrate_ths,
                'efficiency_jth': m.state.efficiency_jth,
                'chip_temp_c': m.state.chip_temp_c,
                'health': m.state.health,
                'uptime_s': m.state.uptime_seconds,
                'startup_progress': m.state.startup_progress,
            }
            for m in self.miners
        ]

        return state_dict
