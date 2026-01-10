# models/allocation.py
"""
Common power allocation algorithm for controllers.

This module extracts the greedy efficiency-based allocation loop
that was duplicated across controllers.
"""

from typing import List, Tuple, Dict, Callable, Optional
from dataclasses import dataclass
import numpy as np


@dataclass
class AllocationConfig:
    """Configuration for power allocation."""
    min_power_kw: float = 2.568
    max_power_kw: float = 3.568
    off_power_kw: float = 0.01
    power_step_kw: float = 0.1
    power_change_cooldown_s: float = 30.0


@dataclass
class MinerAllocationState:
    """State needed for allocation decisions."""
    miner_id: int
    current_power_kw: float
    requested_power_kw: float
    last_power_change_time: float
    total_runtime_seconds: float
    efficiency_factor: float = 1.0  # Per-miner efficiency multiplier
    thermal_throttle: float = 1.0  # 1.0 = no throttle
    is_available: bool = True  # Can this miner be used


def get_marginal_efficiency(
    current_power_kw: float,
    step_kw: float,
    config: AllocationConfig,
    efficiency_factor: float = 1.0,
) -> Tuple[float, float]:
    """
    Calculate marginal efficiency for power increase/decrease.

    Returns:
        (increase_efficiency, decrease_efficiency)
        Higher values are better for both.
    """
    # Base hashrate curve (simplified)
    def hashrate_at_power(power_kw: float) -> float:
        if power_kw < config.min_power_kw:
            return 0.0
        power_kw = np.clip(power_kw, config.min_power_kw, config.max_power_kw)
        # Linear interpolation based on typical S19 curve
        points = [
            (config.min_power_kw, 95.0),
            ((config.min_power_kw + config.max_power_kw) / 2, 104.0),
            (config.max_power_kw, 118.0),
        ]
        powers = [p[0] for p in points]
        hashes = [p[1] for p in points]
        return float(np.interp(power_kw, powers, hashes)) * efficiency_factor

    current_hash = hashrate_at_power(current_power_kw)

    # Efficiency for increase
    eff_increase = -float('inf')
    if current_power_kw < config.max_power_kw - 1e-6:
        new_power = min(current_power_kw + step_kw, config.max_power_kw)
        if current_power_kw < config.min_power_kw:
            new_power = max(new_power, config.min_power_kw)
        new_hash = hashrate_at_power(new_power)
        actual_step = new_power - current_power_kw
        if actual_step > 1e-6:
            eff_increase = (new_hash - current_hash) / actual_step

    # Efficiency for decrease
    eff_decrease = -float('inf')
    if current_power_kw > config.off_power_kw + 1e-6:
        new_power = current_power_kw - step_kw
        if new_power < config.min_power_kw:
            new_power = config.off_power_kw
        new_hash = hashrate_at_power(new_power)
        actual_step = current_power_kw - new_power
        if actual_step > 1e-6:
            # For decrease, we want to minimize hashrate loss per power saved
            # So higher is better (less loss per kW removed)
            eff_decrease = -(new_hash - current_hash) / actual_step

    return eff_increase, eff_decrease


def allocate_power(
    miners: List[MinerAllocationState],
    target_total_power_kw: float,
    current_time: float,
    config: AllocationConfig,
    max_iterations: Optional[int] = None,
) -> Dict[int, float]:
    """
    Greedy efficiency-based power allocation.

    Distributes target power across miners, prioritizing:
    1. Efficiency (more hashrate per watt)
    2. Runtime balance (prefer less-used miners)

    Args:
        miners: List of miner states for allocation
        target_total_power_kw: Target total power to allocate
        current_time: Current simulation time
        config: Allocation configuration
        max_iterations: Maximum iterations (defaults to 1.5x theoretical max)

    Returns:
        Dict mapping miner_id to allocated power
    """
    if not miners:
        return {}

    # Initialize allocations from current power
    allocations: Dict[int, float] = {m.miner_id: m.current_power_kw for m in miners}
    current_total = sum(allocations.values())

    # Calculate max iterations
    if max_iterations is None:
        power_range = max(1.0, config.max_power_kw - config.off_power_kw)
        steps_per_miner = power_range / config.power_step_kw
        max_iterations = int(len(miners) * steps_per_miner * 1.5) + 100

    iterations = 0
    tolerance = config.power_step_kw / 2

    while abs(current_total - target_total_power_kw) > tolerance and iterations < max_iterations:
        iterations += 1

        best_miner_id = -1
        best_score = (-float('inf'), -float('inf'))
        operation = None

        if current_total < target_total_power_kw:
            # Need to increase power
            operation = 'increase'
            for miner in miners:
                if not miner.is_available:
                    continue

                current_power = allocations[miner.miner_id]

                # Check cooldown
                time_since_change = current_time - miner.last_power_change_time
                can_change = (
                    time_since_change >= config.power_change_cooldown_s or
                    abs(current_power - miner.current_power_kw) < 1e-6
                )

                if can_change and current_power < config.max_power_kw:
                    eff_inc, _ = get_marginal_efficiency(
                        current_power,
                        config.power_step_kw,
                        config,
                        miner.efficiency_factor * miner.thermal_throttle,
                    )
                    # Score: (efficiency, -runtime) to prefer efficient and underused
                    score = (eff_inc, -miner.total_runtime_seconds)
                    if score > best_score:
                        best_score = score
                        best_miner_id = miner.miner_id

        elif current_total > target_total_power_kw:
            # Need to decrease power
            operation = 'decrease'
            for miner in miners:
                if not miner.is_available:
                    continue

                current_power = allocations[miner.miner_id]

                # Check cooldown
                time_since_change = current_time - miner.last_power_change_time
                can_change = (
                    time_since_change >= config.power_change_cooldown_s or
                    abs(current_power - miner.current_power_kw) < 1e-6
                )

                if can_change and current_power > config.off_power_kw:
                    _, eff_dec = get_marginal_efficiency(
                        current_power,
                        config.power_step_kw,
                        config,
                        miner.efficiency_factor * miner.thermal_throttle,
                    )
                    # Score: (efficiency, runtime) to prefer shutting down overused miners
                    score = (eff_dec, miner.total_runtime_seconds)
                    if score > best_score:
                        best_score = score
                        best_miner_id = miner.miner_id

        # Apply the best change found
        if best_miner_id != -1:
            current_power = allocations[best_miner_id]

            if operation == 'increase':
                power_needed = target_total_power_kw - current_total
                step = min(config.power_step_kw, power_needed)
                new_power = current_power + step
                new_power = min(new_power, config.max_power_kw)

                # Handle turning on
                if current_power < config.min_power_kw:
                    new_power = max(new_power, config.min_power_kw)

            else:  # decrease
                power_excess = current_total - target_total_power_kw
                step = min(config.power_step_kw, power_excess)
                new_power = current_power - step

                # Handle turning off
                if new_power < config.min_power_kw:
                    new_power = config.off_power_kw

            actual_change = new_power - current_power
            allocations[best_miner_id] = new_power
            current_total += actual_change
        else:
            # No valid changes possible
            break

    return allocations


def calculate_target_power(
    available_solar_kw: float,
    soc: float,
    is_night: bool,
    voltage_ok: bool,
    solar_trend_kw_per_min: float,
    base_load_kw: float,
    config: AllocationConfig,
    # Thresholds
    min_soc: float = 0.20,
    low_soc: float = 0.90,
    power_buffer_kw: float = 0.5,
) -> Tuple[float, str]:
    """
    Calculate target total miner power based on system state.

    Returns:
        (target_power_kw, reason_string)
    """
    if not voltage_ok:
        return 0.0, "Low Voltage"

    if is_night:
        return 0.0, "Nighttime"

    if soc < min_soc + 0.02:
        return 0.0, f"Critical SoC ({soc*100:.0f}%)"

    # Calculate available power for miners
    dynamic_buffer = power_buffer_kw
    if solar_trend_kw_per_min < -0.5:
        dynamic_buffer += abs(solar_trend_kw_per_min) * 0.5

    available_for_miners = max(0, available_solar_kw - dynamic_buffer - base_load_kw)

    if soc < low_soc:
        # Low SoC - reduce power to allow charging
        available_for_miners *= 0.5
        return available_for_miners, f"Low SoC Charging ({soc*100:.0f}%)"

    return available_for_miners, "Solar Matching"
