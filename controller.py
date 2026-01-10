# minesimulator/controller.py
from typing import List, Tuple, Dict
import time
import traceback
import math
import numpy as np

# Import SimulationState and MinerState definitions
from simulation import SimulationState, MinerState

# Import necessary constants and states from utils
from utils import (
    MINER_STATUS_OFF, MINER_STATUS_RUNNING,
    DEFAULT_CONTROLLER_TYPE,
    ADVANCED_CONTROLLER_TICK_RATE_SECONDS, ADVANCED_SOC_TARGET_HIGH,
    ADVANCED_SOC_TARGET_LOW, ADVANCED_MIN_BATT_DISCHARGE_SOC,
    ADVANCED_POWER_BUFFER_KW, ADVANCED_SOLAR_TREND_WINDOW_SECONDS,
    SOLAR_MATCHING_MIN_SOC_THRESHOLD,
    MINER_NOMINAL_POWER_KW, MINER_MIN_POWER_KW, MINER_MAX_POWER_KW, MINER_OFF_POWER_KW,
    get_hashes_per_joule, MINER_POWER_CHANGE_COOLDOWN_SECONDS,
    LOW_VOLTAGE_SHUTDOWN_V,
    clamp,
    get_marginal_efficiency_delta, # Import the marginal efficiency helper
    CONTROLLER_POWER_STEP_KW, # Import step size
    BASE_LOAD_INVERTER_NETWORK_KW, # Import base load for calculations
    BASE_LOAD_FAN_KW_PER_MINER
)

# --- Helper Functions ---
def get_time_until_sunset(state: SimulationState) -> float:
    """Calculates simulated seconds until sunset (start of night). Returns infinity if day length is invalid."""
    if state.day_length_seconds <= 0:
        return float('inf')
    time_in_cycle = state.time_seconds % state.day_length_seconds
    sunset_time = state.day_length_seconds / 2.0
    if time_in_cycle >= sunset_time:
        return 0.0 # It's already night
    else:
        return sunset_time - time_in_cycle

def is_night(state: SimulationState) -> bool:
    """Determines if it's simulated nighttime."""
    return get_time_until_sunset(state) == 0.0

# --- ADVANCED CONTROLLER (Modified for better shutdown logic & more iterations) ---
def advanced_controller(state: SimulationState) -> List[Tuple[int, float]]:
    """
    Advanced controller: Sets individual miner power limits (kW) based on operational priorities.
    Uses predictive elements, refined battery buffering, and a greedy, efficiency/runtime-based
    allocation to match target power. PRIORITIZES SHUTDOWN CONDITIONS.
    """
    num_miners = len(state.miners)
    if num_miners == 0: return []

    # --- Get current state variables ---
    soc = state.get_soc()
    solar_kw = state.current_solar_kw
    previous_total_load_kw = state.total_system_load_kw
    net_power_previous_step = state.current_solar_kw - previous_total_load_kw
    voltage = state.battery_voltage
    current_time = state.time_seconds

    # --- Predictive Elements ---
    solar_trend_kw_per_min = state.get_solar_trend_kw_per_minute()
    time_to_sunset_sec = get_time_until_sunset(state)
    is_late_afternoon = time_to_sunset_sec < (state.day_length_seconds * 0.1)

    # --- Adjust Power Buffer Dynamically ---
    dynamic_power_buffer_kw = ADVANCED_POWER_BUFFER_KW
    if solar_trend_kw_per_min < -0.5:
        dynamic_power_buffer_kw += abs(solar_trend_kw_per_min) * 0.5
    if is_late_afternoon:
        dynamic_power_buffer_kw = max(dynamic_power_buffer_kw, ADVANCED_POWER_BUFFER_KW * 2.0)

    # --- Determine Target Total Miner Power (Start with Zero) ---
    target_total_miner_power = 0.0
    power_reason = "Default Zero"

    # --- Apply Rules based on System State (Prioritize Shutdown Conditions) ---
    if voltage < LOW_VOLTAGE_SHUTDOWN_V:
        target_total_miner_power = 0.0
        power_reason = f"Low Voltage ({voltage:.2f}V)"
    elif is_night(state):
        target_total_miner_power = 0.0
        power_reason = "Nighttime"
    else:
        # --- Calculate Available Power (Only if not already forced OFF) ---
        num_active_miners_now = sum(1 for m in state.miners if m.actual_power_limit_kw > MINER_OFF_POWER_KW)
        estimated_next_base_load_kw = BASE_LOAD_INVERTER_NETWORK_KW + (num_active_miners_now * BASE_LOAD_FAN_KW_PER_MINER)
        available_power_for_miners = max(0, solar_kw - dynamic_power_buffer_kw - estimated_next_base_load_kw)

        # --- Apply SoC-based Rules (if not Night/Low Voltage) ---
        if soc < ADVANCED_MIN_BATT_DISCHARGE_SOC + 0.02: # Critically low SoC buffer
             target_total_miner_power = 0.0
             power_reason = f"Critically Low SoC ({soc*100:.1f}%)"
        elif soc < SOLAR_MATCHING_MIN_SOC_THRESHOLD:
            target_total_miner_power = max(0, solar_kw - (dynamic_power_buffer_kw * 2.5) - estimated_next_base_load_kw)
            target_total_miner_power = min(target_total_miner_power, MINER_MIN_POWER_KW * num_miners * 0.10)
            power_reason = f"Low SoC Charge Focus ({soc*100:.1f}%)"
        elif net_power_previous_step < -0.1 and soc < ADVANCED_SOC_TARGET_LOW:
            soc_range = ADVANCED_SOC_TARGET_LOW - ADVANCED_MIN_BATT_DISCHARGE_SOC
            soc_progress_in_range = (soc - ADVANCED_MIN_BATT_DISCHARGE_SOC) / soc_range if soc_range > 0 else 0
            soc_undershoot_factor = clamp(soc_progress_in_range, 0, 1)
            previous_miner_load = state.total_miner_actual_limit_kw
            target_total_miner_power = previous_miner_load * (soc_undershoot_factor ** 2) # Aggressive reduction
            target_total_miner_power = max(0, target_total_miner_power)
            target_total_miner_power = min(target_total_miner_power, available_power_for_miners)
            power_reason = f"Discharging/SoC Low ({soc*100:.1f}%)"
        else:
            # Normal operation
            target_total_miner_power = available_power_for_miners
            power_reason = "Solar Matching"

    # --- Greedy Efficiency/Runtime-Based Allocation ---
    temp_power_allocations: Dict[int, float] = {m.id: m.actual_power_limit_kw for m in state.miners}
    current_allocated_power = sum(temp_power_allocations.values())

    # *** INCREASED MAX ITERATIONS ***
    # Calculate total steps needed for full range sweep * multiplier + buffer
    total_power_range_kw = max(1.0, MINER_MAX_POWER_KW - MINER_OFF_POWER_KW) # Ensure non-zero range
    steps_per_miner = total_power_range_kw / CONTROLLER_POWER_STEP_KW if CONTROLLER_POWER_STEP_KW > 0 else 1
    max_iterations = int(num_miners * steps_per_miner * 1.5) + 100 # Allow 1.5x theoretical steps + buffer
    iterations = 0

    # --- Allocation Loop ---
    while abs(current_allocated_power - target_total_miner_power) > CONTROLLER_POWER_STEP_KW / 2 and iterations < max_iterations:
        iterations += 1
        best_miner_to_increase = -1
        best_increase_score = (-float('inf'), -float('inf'))
        best_miner_to_decrease = -1
        best_decrease_score = (-float('inf'), -float('inf'))
        operation_type = None

        # Check if we need to INCREASE overall power
        if current_allocated_power < target_total_miner_power:
            operation_type = 'increase'
            for miner in state.miners:
                miner_id = miner.id
                current_power = temp_power_allocations[miner_id]
                time_since_last_change = current_time - miner.last_power_limit_change_time
                can_change_power = (time_since_last_change >= MINER_POWER_CHANGE_COOLDOWN_SECONDS) or (abs(current_power - miner.actual_power_limit_kw) < 1e-6)
                if can_change_power and current_power < MINER_MAX_POWER_KW:
                    eff_inc, _ = get_marginal_efficiency_delta(current_power, CONTROLLER_POWER_STEP_KW)
                    score = (eff_inc, -miner.total_time_on_seconds)
                    if score > best_increase_score:
                        best_increase_score = score
                        best_miner_to_increase = miner_id
        # Check if we need to DECREASE overall power
        elif current_allocated_power > target_total_miner_power:
            operation_type = 'decrease'
            for miner in state.miners:
                miner_id = miner.id
                current_power = temp_power_allocations[miner_id]
                time_since_last_change = current_time - miner.last_power_limit_change_time
                can_change_power = (time_since_last_change >= MINER_POWER_CHANGE_COOLDOWN_SECONDS) or (abs(current_power - miner.actual_power_limit_kw) < 1e-6)
                if can_change_power and current_power > MINER_OFF_POWER_KW: # Allow decrease from MIN to OFF
                    _, eff_dec = get_marginal_efficiency_delta(current_power, CONTROLLER_POWER_STEP_KW)
                    score = (eff_dec, miner.total_time_on_seconds)
                    if score > best_decrease_score:
                        best_decrease_score = score
                        best_miner_to_decrease = miner_id

        # --- Apply the best found operation ---
        miner_to_change = -1
        if operation_type == 'increase': miner_to_change = best_miner_to_increase
        elif operation_type == 'decrease': miner_to_change = best_miner_to_decrease

        if miner_to_change != -1:
            step = CONTROLLER_POWER_STEP_KW
            current_miner_power = temp_power_allocations[miner_to_change]
            actual_change = 0.0
            if operation_type == 'increase':
                power_needed = target_total_miner_power - current_allocated_power
                step = min(step, power_needed)
                new_power = current_miner_power + step
                new_power = min(new_power, MINER_MAX_POWER_KW)
                if current_miner_power < MINER_MIN_POWER_KW: new_power = max(MINER_MIN_POWER_KW, new_power)
                actual_change = new_power - current_miner_power
                temp_power_allocations[miner_to_change] = new_power
            elif operation_type == 'decrease':
                power_over = current_allocated_power - target_total_miner_power
                step = min(step, power_over)
                new_power = current_miner_power - step
                if new_power < MINER_MIN_POWER_KW: new_power = MINER_OFF_POWER_KW
                actual_change = new_power - current_miner_power
                temp_power_allocations[miner_to_change] = new_power
            current_allocated_power += actual_change
        else:
            break # Exit loop

    if iterations >= max_iterations:
         print(f"[AdvCtrl WARNING] Max allocation iterations ({max_iterations}) reached. Target: {target_total_miner_power:.2f}, Achieved: {current_allocated_power:.2f}")

    final_decisions = list(temp_power_allocations.items())
    return final_decisions

# --- SOLAR PREDICTIVE CONTROLLER (Modified for more iterations) ---
def solar_predictive_controller(state: SimulationState) -> List[Tuple[int, float]]:
    """
    Controller focused on matching solar production predictively.
    Uses battery primarily as a buffer/safety, not a primary power source for miners.
    """
    num_miners = len(state.miners)
    if num_miners == 0: return []

    # --- Get State Variables ---
    soc = state.get_soc()
    solar_kw = state.current_solar_kw
    voltage = state.battery_voltage
    current_time = state.time_seconds
    previous_total_load_kw = state.total_system_load_kw
    net_power_previous_step = state.current_solar_kw - previous_total_load_kw

    # --- Predictive Elements ---
    solar_trend_kw_per_min = state.get_solar_trend_kw_per_minute()
    time_to_sunset_sec = get_time_until_sunset(state)
    is_late_afternoon = time_to_sunset_sec < (state.day_length_seconds * 0.1)

    # --- Base Load Estimation ---
    num_active_miners_now = sum(1 for m in state.miners if m.actual_power_limit_kw > MINER_OFF_POWER_KW)
    estimated_next_base_load_kw = BASE_LOAD_INVERTER_NETWORK_KW + (num_active_miners_now * BASE_LOAD_FAN_KW_PER_MINER)

    # --- Calculate Dynamic Buffer ---
    dynamic_power_buffer_kw = ADVANCED_POWER_BUFFER_KW * 0.8
    if solar_trend_kw_per_min < -0.3:
        dynamic_power_buffer_kw += abs(solar_trend_kw_per_min) * 0.6
    if is_late_afternoon:
        dynamic_power_buffer_kw = max(dynamic_power_buffer_kw, ADVANCED_POWER_BUFFER_KW * 2.5)

    # --- Estimate Next Step's Solar ---
    predicted_solar_kw_change = (solar_trend_kw_per_min / 60.0) * state.delta_time
    predicted_solar_kw = max(0, solar_kw + predicted_solar_kw_change)

    # --- Determine Target Miner Power based *Primarily* on Predicted Solar ---
    target_total_miner_power = 0.0
    power_reason = "Default Zero"

    # --- Apply Hard Limits First ---
    if voltage < LOW_VOLTAGE_SHUTDOWN_V:
        target_total_miner_power = 0.0
        power_reason = f"Low Voltage ({voltage:.2f}V)"
    elif is_night(state):
        target_total_miner_power = 0.0
        power_reason = "Nighttime"
    elif soc < ADVANCED_MIN_BATT_DISCHARGE_SOC + 0.02: # Critically low SoC
        target_total_miner_power = 0.0
        power_reason = f"Critically Low SoC ({soc*100:.1f}%)"
    else:
        # --- Calculate Power Available from Predicted Solar ---
        solar_available_for_miners = max(0, predicted_solar_kw - dynamic_power_buffer_kw - estimated_next_base_load_kw)
        target_total_miner_power = solar_available_for_miners
        power_reason = f"Matching Predicted Solar ({predicted_solar_kw:.2f}kW)"
        # --- Adjust Target based on SoC (as LIMITER) ---
        if soc < SOLAR_MATCHING_MIN_SOC_THRESHOLD:
            if net_power_previous_step < -0.1:
                 target_total_miner_power *= 0.5
                 power_reason += " (Low SoC/Discharging Limit)"
            else:
                 power_reason += " (Low SoC Limit)"
        # Clamp final target
        target_total_miner_power = max(0, target_total_miner_power)

    # --- Allocation ---
    temp_power_allocations: Dict[int, float] = {m.id: m.actual_power_limit_kw for m in state.miners}
    current_allocated_power = sum(temp_power_allocations.values())

    # *** INCREASED MAX ITERATIONS ***
    total_power_range_kw = max(1.0, MINER_MAX_POWER_KW - MINER_OFF_POWER_KW)
    steps_per_miner = total_power_range_kw / CONTROLLER_POWER_STEP_KW if CONTROLLER_POWER_STEP_KW > 0 else 1
    max_iterations = int(num_miners * steps_per_miner * 1.5) + 100 # Allow 1.5x theoretical steps + buffer
    iterations = 0

    # --- Allocation Loop (Identical logic to advanced_controller version) ---
    while abs(current_allocated_power - target_total_miner_power) > CONTROLLER_POWER_STEP_KW / 2 and iterations < max_iterations:
        iterations += 1
        best_miner_to_increase = -1
        best_increase_score = (-float('inf'), -float('inf'))
        best_miner_to_decrease = -1
        best_decrease_score = (-float('inf'), -float('inf'))
        operation_type = None

        if current_allocated_power < target_total_miner_power:
            operation_type = 'increase'
            for miner in state.miners:
                miner_id = miner.id; current_power = temp_power_allocations[miner_id]
                time_since_last_change = current_time - miner.last_power_limit_change_time
                can_change_power = (time_since_last_change >= MINER_POWER_CHANGE_COOLDOWN_SECONDS) or (abs(current_power - miner.actual_power_limit_kw) < 1e-6)
                if can_change_power and current_power < MINER_MAX_POWER_KW:
                    eff_inc, _ = get_marginal_efficiency_delta(current_power, CONTROLLER_POWER_STEP_KW)
                    score = (eff_inc, -miner.total_time_on_seconds)
                    if score > best_increase_score: best_increase_score = score; best_miner_to_increase = miner_id
        elif current_allocated_power > target_total_miner_power:
            operation_type = 'decrease'
            for miner in state.miners:
                miner_id = miner.id; current_power = temp_power_allocations[miner_id]
                time_since_last_change = current_time - miner.last_power_limit_change_time
                can_change_power = (time_since_last_change >= MINER_POWER_CHANGE_COOLDOWN_SECONDS) or (abs(current_power - miner.actual_power_limit_kw) < 1e-6)
                if can_change_power and current_power > MINER_OFF_POWER_KW:
                    _, eff_dec = get_marginal_efficiency_delta(current_power, CONTROLLER_POWER_STEP_KW)
                    score = (eff_dec, miner.total_time_on_seconds)
                    if score > best_decrease_score: best_decrease_score = score; best_miner_to_decrease = miner_id

        miner_to_change = -1
        if operation_type == 'increase': miner_to_change = best_miner_to_increase
        elif operation_type == 'decrease': miner_to_change = best_miner_to_decrease

        if miner_to_change != -1:
            step = CONTROLLER_POWER_STEP_KW
            current_miner_power = temp_power_allocations[miner_to_change]
            actual_change = 0.0
            if operation_type == 'increase':
                power_needed = target_total_miner_power - current_allocated_power; step = min(step, power_needed)
                new_power = min(current_miner_power + step, MINER_MAX_POWER_KW)
                if current_miner_power < MINER_MIN_POWER_KW: new_power = max(MINER_MIN_POWER_KW, new_power)
                actual_change = new_power - current_miner_power
                temp_power_allocations[miner_to_change] = new_power
            elif operation_type == 'decrease':
                power_over = current_allocated_power - target_total_miner_power; step = min(step, power_over)
                new_power = current_miner_power - step
                if new_power < MINER_MIN_POWER_KW: new_power = MINER_OFF_POWER_KW
                actual_change = new_power - current_miner_power
                temp_power_allocations[miner_to_change] = new_power
            current_allocated_power += actual_change
        else:
            break # Exit loop

    if iterations >= max_iterations:
         print(f"[SolarPredCtrl WARNING] Max allocation iterations ({max_iterations}) reached. Target: {target_total_miner_power:.2f}, Achieved: {current_allocated_power:.2f}")

    final_decisions = list(temp_power_allocations.items())
    return final_decisions

# --- Rule Based Controller (Unchanged) ---
def rule_based_controller(state: SimulationState) -> List[Tuple[int, float]]:
    """ Simple rule-based controller setting power limits based on SoC. """
    decisions: Dict[int, float] = {}
    soc = state.get_soc(); num_miners = len(state.miners)
    if num_miners == 0: return []
    target_power_level_kw = MINER_OFF_POWER_KW
    soc_low_thresh = ADVANCED_MIN_BATT_DISCHARGE_SOC + 0.1; soc_mid_thresh = 0.60; soc_high_thresh = 0.85
    if soc <= ADVANCED_MIN_BATT_DISCHARGE_SOC: target_power_level_kw = MINER_OFF_POWER_KW
    elif soc <= soc_low_thresh: target_power_level_kw = MINER_MIN_POWER_KW
    elif soc <= soc_mid_thresh: target_power_level_kw = clamp((MINER_MIN_POWER_KW + MINER_NOMINAL_POWER_KW) / 2, MINER_MIN_POWER_KW, MINER_MAX_POWER_KW)
    elif soc <= soc_high_thresh: target_power_level_kw = clamp(MINER_NOMINAL_POWER_KW, MINER_MIN_POWER_KW, MINER_MAX_POWER_KW)
    else: target_power_level_kw = MINER_MAX_POWER_KW
    target_power_level_kw = clamp(target_power_level_kw, MINER_OFF_POWER_KW, MINER_MAX_POWER_KW)
    if target_power_level_kw > MINER_OFF_POWER_KW and target_power_level_kw < MINER_MIN_POWER_KW: target_power_level_kw = MINER_MIN_POWER_KW
    for miner in state.miners: decisions[miner.id] = target_power_level_kw
    return list(decisions.items())

# --- Placeholder controllers (Unchanged Fallbacks) ---
def pid_controller(state: SimulationState) -> List[Tuple[int, float]]:
    """Placeholder for PID controller logic."""
    print("PID Controller not implemented yet. Using SolarPredictive fallback.")
    return solar_predictive_controller(state) # Changed fallback

def ml_controller(state: SimulationState) -> List[Tuple[int, float]]:
    """Placeholder for Machine Learning based controller logic."""
    print("ML Controller not implemented yet. Using SolarPredictive fallback.")
    return solar_predictive_controller(state) # Changed fallback

# --- Controller Dispatcher (Updated Map) ---
CONTROLLER_MAP = {
    "SolarPredictive": solar_predictive_controller,
    "Advanced": advanced_controller,
    "RuleBased": rule_based_controller,
    "PID": pid_controller,
    "ML": ml_controller,
}

# --- Get Controller Decision Function (Unchanged) ---
def get_controller_decision(state: SimulationState) -> List[Tuple[int, float]]:
    """Gets decisions from the selected controller."""
    run_controller_now = True
    controller_name = state.controller_type
    default_controller = "SolarPredictive" # Changed default

    if controller_name not in CONTROLLER_MAP:
        print(f"[Warning] Unknown controller type '{controller_name}'. Defaulting to '{default_controller}'.")
        controller_name = default_controller
        state.controller_type = controller_name

    needs_tick_rate_check = controller_name in ["Advanced", "SolarPredictive"]
    if needs_tick_rate_check:
         time_since_last_run = state.time_seconds - state.last_controller_run_time
         if time_since_last_run < ADVANCED_CONTROLLER_TICK_RATE_SECONDS and state.last_controller_run_time >= 0:
             run_controller_now = False

    if not run_controller_now and needs_tick_rate_check:
         return [(miner.id, miner.requested_power_limit_kw) for miner in state.miners]

    if needs_tick_rate_check and run_controller_now:
         state.last_controller_run_time = state.time_seconds

    controller_func = CONTROLLER_MAP.get(controller_name, solar_predictive_controller)
    try:
        decisions = controller_func(state)
        # Validation Logic
        if not isinstance(decisions, list): raise TypeError(f"{controller_name} output must be a list")
        valid_miners = {m.id for m in state.miners}; validated_decisions = []; present_ids = set()
        for item in decisions:
            if not isinstance(item, tuple) or len(item) != 2: raise TypeError(f"{controller_name} output items must be (id, power) tuples")
            miner_id, power_kw = item
            if miner_id not in valid_miners: raise ValueError(f"{controller_name} output contains invalid miner id: {miner_id}")
            if not isinstance(power_kw, (int, float)): raise TypeError(f"{controller_name} output power must be numeric for miner {miner_id}")
            clamped_power = clamp(float(power_kw), MINER_OFF_POWER_KW, MINER_MAX_POWER_KW)
            if clamped_power > MINER_OFF_POWER_KW and clamped_power < MINER_MIN_POWER_KW: clamped_power = MINER_MIN_POWER_KW
            validated_decisions.append((miner_id, clamped_power)); present_ids.add(miner_id)
        if len(present_ids) != len(state.miners):
            for miner in state.miners:
                 if miner.id not in present_ids:
                      print(f"[Ctrl WARNING] Controller '{controller_name}' missing decision for miner {miner.id}. Defaulting to OFF.")
                      validated_decisions.append((miner.id, MINER_OFF_POWER_KW))
        validated_decisions.sort(key=lambda x: x[0])
        return validated_decisions
    except Exception as e:
        print(f"[ERROR] Controller '{controller_name}' failed: {e}")
        traceback.print_exc()
        print("Fallback: Requesting all miners OFF due to controller error.")
        return [(miner.id, MINER_OFF_POWER_KW) for miner in state.miners]