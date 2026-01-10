# controller_v2.py
"""
Enhanced controllers using the new model infrastructure.

These controllers leverage:
- Cloud prediction from sky camera simulation
- Per-miner efficiency profiles
- Thermal awareness
- Common allocation algorithm
"""

from typing import List, Tuple, Dict, Optional
import numpy as np

from simulation_v2 import EnhancedSimulator, EnhancedSimulationState
from models.allocation import (
    AllocationConfig, MinerAllocationState,
    allocate_power, calculate_target_power, get_marginal_efficiency
)
from models.miner import MinerStatus
from config import get_config


cfg = get_config()


def get_time_until_sunset(state: EnhancedSimulationState) -> float:
    """Calculate seconds until sunset."""
    if state.day_length_seconds <= 0:
        return float('inf')
    time_in_cycle = state.time_seconds % state.day_length_seconds
    sunset_time = state.day_length_seconds / 2.0
    if time_in_cycle >= sunset_time:
        return 0.0
    return sunset_time - time_in_cycle


def is_night(state: EnhancedSimulationState) -> bool:
    """Check if it's night."""
    return get_time_until_sunset(state) == 0.0


class PredictiveController:
    """
    Controller that uses cloud predictions for pre-emptive power adjustment.

    Key features:
    - Uses 1-minute and 5-minute cloud predictions
    - Pre-emptively reduces power before cloud events
    - Ramps up power when clearing is predicted
    - Considers prediction confidence
    """

    def __init__(self):
        self.cfg = get_config()
        self.alloc_config = AllocationConfig(
            min_power_kw=self.cfg.get('miners.min_power_kw', 2.568),
            max_power_kw=self.cfg.get('miners.max_power_kw', 3.568),
            off_power_kw=self.cfg.get('miners.off_power_kw', 0.01),
            power_step_kw=self.cfg.get('controller.power_step_kw', 0.1),
            power_change_cooldown_s=self.cfg.get('miners.power_change_cooldown_seconds', 30.0),
        )
        self.tick_rate = self.cfg.get('controller.tick_rate_seconds', 5)
        self.last_run_time = -self.tick_rate

    def get_decisions(
        self,
        simulator: EnhancedSimulator,
    ) -> List[Tuple[int, float]]:
        """
        Get power decisions for all miners.

        Args:
            simulator: The enhanced simulator instance

        Returns:
            List of (miner_id, power_kw) tuples
        """
        state = simulator.state

        # Check tick rate
        if state.time_seconds - self.last_run_time < self.tick_rate:
            # Return current power levels
            return [(m.miner_id, m.state.requested_power_kw) for m in simulator.miners]

        self.last_run_time = state.time_seconds

        # Get predictions
        coverage_1min, confidence = simulator.get_cloud_prediction(60.0)
        coverage_5min, _ = simulator.get_cloud_prediction(300.0)

        # Get current state
        current_coverage = state.cloud_coverage
        solar_kw = state.solar_after_inverter_kw
        soc = state.battery_soc
        voltage_ok = state.battery_voltage >= self.cfg.get('battery.low_voltage_shutdown', 48.0)

        # Calculate predicted solar
        if state.max_solar_kw > 0 and not is_night(state):
            # Estimate raw solar (before clouds)
            raw_solar_estimate = solar_kw / (1 - current_coverage) if current_coverage < 0.99 else state.max_solar_kw * 0.5
            predicted_solar_1min = raw_solar_estimate * (1 - coverage_1min)
            predicted_solar_5min = raw_solar_estimate * (1 - coverage_5min)
        else:
            predicted_solar_1min = 0.0
            predicted_solar_5min = 0.0

        # Determine if we should be cautious
        cloud_approaching = coverage_1min > current_coverage + 0.1
        cloud_clearing = coverage_1min < current_coverage - 0.1

        # Calculate target power
        base_buffer = self.cfg.get('controller.power_buffer_kw', 0.5)

        if not voltage_ok:
            target_power = 0.0
            reason = "Low Voltage"
        elif is_night(state):
            target_power = 0.0
            reason = "Night"
        elif soc < self.cfg.get('controller.min_batt_discharge_soc', 0.20) + 0.02:
            target_power = 0.0
            reason = "Critical SoC"
        else:
            # Dynamic buffer based on predictions
            if cloud_approaching and confidence > 0.6:
                # Cloud coming - use predicted solar and larger buffer
                effective_solar = predicted_solar_1min * confidence + solar_kw * (1 - confidence)
                buffer = base_buffer * 2.0
                reason = f"Cloud Approaching (conf={confidence:.0%})"
            elif cloud_clearing and confidence > 0.6:
                # Cloud clearing - can be more aggressive
                effective_solar = max(solar_kw, predicted_solar_1min * 0.5)
                buffer = base_buffer * 0.5
                reason = "Cloud Clearing"
            else:
                effective_solar = solar_kw
                buffer = base_buffer
                reason = "Normal"

            # SoC adjustments
            if soc < self.cfg.get('controller.solar_matching_min_soc', 0.90):
                buffer *= 2.0
                reason += " (Low SoC)"

            target_power = max(0, effective_solar - buffer - state.base_load_kw)

        # Get allocation states
        alloc_states = simulator.get_miner_allocation_states()

        # Allocate power
        allocations = allocate_power(
            miners=alloc_states,
            target_total_power_kw=target_power,
            current_time=state.time_seconds,
            config=self.alloc_config,
        )

        return list(allocations.items())


class ThermalAwareController:
    """
    Controller that considers thermal state in power decisions.

    Key features:
    - Reduces power to hot miners
    - Balances load for thermal distribution
    - Preemptive throttling before thermal limits
    """

    def __init__(self):
        self.cfg = get_config()
        self.alloc_config = AllocationConfig(
            min_power_kw=self.cfg.get('miners.min_power_kw', 2.568),
            max_power_kw=self.cfg.get('miners.max_power_kw', 3.568),
            off_power_kw=self.cfg.get('miners.off_power_kw', 0.01),
            power_step_kw=self.cfg.get('controller.power_step_kw', 0.1),
            power_change_cooldown_s=self.cfg.get('miners.power_change_cooldown_seconds', 30.0),
        )
        self.tick_rate = self.cfg.get('controller.tick_rate_seconds', 5)
        self.last_run_time = -self.tick_rate

        # Thermal thresholds
        self.throttle_start_temp = self.cfg.get('miners.thermal_throttle_temp_c', 85.0)
        self.target_temp = 75.0  # Target chip temp for efficiency

    def get_decisions(
        self,
        simulator: EnhancedSimulator,
    ) -> List[Tuple[int, float]]:
        """Get power decisions with thermal awareness."""
        state = simulator.state

        if state.time_seconds - self.last_run_time < self.tick_rate:
            return [(m.miner_id, m.state.requested_power_kw) for m in simulator.miners]

        self.last_run_time = state.time_seconds

        # Base target power
        voltage_ok = state.battery_voltage >= self.cfg.get('battery.low_voltage_shutdown', 48.0)

        if not voltage_ok or is_night(state):
            return [(m.miner_id, 0.0) for m in simulator.miners]

        if state.battery_soc < self.cfg.get('controller.min_batt_discharge_soc', 0.20) + 0.02:
            return [(m.miner_id, 0.0) for m in simulator.miners]

        # Calculate base available power
        buffer = self.cfg.get('controller.power_buffer_kw', 0.5)
        available_power = max(0, state.solar_after_inverter_kw - buffer - state.base_load_kw)

        # Adjust for facility temperature
        if state.container_temp_c > 40:
            # Reduce power if container is hot
            temp_factor = max(0.5, 1.0 - (state.container_temp_c - 40) * 0.02)
            available_power *= temp_factor

        # Get allocation states with thermal factors
        alloc_states = []
        for miner in simulator.miners:
            chip_temp = miner.state.chip_temp_c

            # Calculate thermal factor for this miner
            if chip_temp < self.target_temp:
                thermal_factor = 1.0
            elif chip_temp < self.throttle_start_temp:
                thermal_factor = 1.0 - (chip_temp - self.target_temp) * 0.02
            else:
                thermal_factor = 0.5 - (chip_temp - self.throttle_start_temp) * 0.03

            thermal_factor = max(0.1, thermal_factor)

            alloc_states.append(MinerAllocationState(
                miner_id=miner.miner_id,
                current_power_kw=miner.state.actual_power_kw,
                requested_power_kw=miner.state.requested_power_kw,
                last_power_change_time=miner.state.last_power_change_time,
                total_runtime_seconds=miner.state.total_runtime_seconds,
                efficiency_factor=miner.profile.efficiency_factor,
                thermal_throttle=thermal_factor,
                is_available=miner.state.status != MinerStatus.ERROR,
            ))

        # Allocate
        allocations = allocate_power(
            miners=alloc_states,
            target_total_power_kw=available_power,
            current_time=state.time_seconds,
            config=self.alloc_config,
        )

        return list(allocations.items())


class EfficiencyOptimizedController:
    """
    Controller that maximizes fleet efficiency.

    Key features:
    - Learns per-miner efficiency profiles
    - Prefers running more miners at lower power
    - Avoids overclocking unless necessary
    """

    def __init__(self):
        self.cfg = get_config()
        self.alloc_config = AllocationConfig(
            min_power_kw=self.cfg.get('miners.min_power_kw', 2.568),
            max_power_kw=self.cfg.get('miners.max_power_kw', 3.568),
            off_power_kw=self.cfg.get('miners.off_power_kw', 0.01),
            power_step_kw=self.cfg.get('controller.power_step_kw', 0.1),
            power_change_cooldown_s=self.cfg.get('miners.power_change_cooldown_seconds', 30.0),
        )
        self.tick_rate = self.cfg.get('controller.tick_rate_seconds', 5)
        self.last_run_time = -self.tick_rate

        # Efficiency target - prefer underclocking
        self.efficiency_power_target = self.cfg.get('miners.min_power_kw', 2.568) + 0.2

    def get_decisions(
        self,
        simulator: EnhancedSimulator,
    ) -> List[Tuple[int, float]]:
        """Get efficiency-optimized power decisions."""
        state = simulator.state

        if state.time_seconds - self.last_run_time < self.tick_rate:
            return [(m.miner_id, m.state.requested_power_kw) for m in simulator.miners]

        self.last_run_time = state.time_seconds

        voltage_ok = state.battery_voltage >= self.cfg.get('battery.low_voltage_shutdown', 48.0)

        if not voltage_ok or is_night(state):
            return [(m.miner_id, 0.0) for m in simulator.miners]

        soc = state.battery_soc
        if soc < self.cfg.get('controller.min_batt_discharge_soc', 0.20) + 0.02:
            return [(m.miner_id, 0.0) for m in simulator.miners]

        # Calculate available power
        buffer = self.cfg.get('controller.power_buffer_kw', 0.5)
        if soc < self.cfg.get('controller.solar_matching_min_soc', 0.90):
            buffer *= 2.0

        available_power = max(0, state.solar_after_inverter_kw - buffer - state.base_load_kw)

        # Strategy: Run as many miners as possible at efficient power levels
        num_miners = len(simulator.miners)
        min_power = self.cfg.get('miners.min_power_kw', 2.568)

        # How many miners can we run at minimum power?
        max_miners_at_min = int(available_power / min_power) if min_power > 0 else 0

        # Use per-miner efficiency data for allocation
        alloc_states = []
        for miner in simulator.miners:
            # Boost efficiency factor for more efficient miners
            eff_factor = miner.profile.efficiency_factor

            alloc_states.append(MinerAllocationState(
                miner_id=miner.miner_id,
                current_power_kw=miner.state.actual_power_kw,
                requested_power_kw=miner.state.requested_power_kw,
                last_power_change_time=miner.state.last_power_change_time,
                total_runtime_seconds=miner.state.total_runtime_seconds,
                efficiency_factor=eff_factor,
                thermal_throttle=1.0,
                is_available=miner.state.status != MinerStatus.ERROR,
            ))

        allocations = allocate_power(
            miners=alloc_states,
            target_total_power_kw=available_power,
            current_time=state.time_seconds,
            config=self.alloc_config,
        )

        return list(allocations.items())


# Controller registry
CONTROLLER_MAP_V2 = {
    "Predictive": PredictiveController,
    "ThermalAware": ThermalAwareController,
    "EfficiencyOptimized": EfficiencyOptimizedController,
}


def get_controller_v2(controller_type: str):
    """Get an instance of the specified controller."""
    controller_class = CONTROLLER_MAP_V2.get(controller_type)
    if controller_class:
        return controller_class()
    # Fallback to Predictive
    return PredictiveController()
