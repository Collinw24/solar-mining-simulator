# Solar Mining Simulator - Readme (Updated)

## 1. Introduction

### 1.1 The Challenge: Off-Grid Solar Mining Instability

Running energy-intensive ASIC cryptocurrency miners solely on solar power presents significant challenges. Unlike stable grid connections, solar energy generation is inherently intermittent due to factors like the day/night cycle and unpredictable cloud cover. This variability causes rapid power fluctuations that can destabilize a microgrid if not managed correctly.

Key challenges include:
* **Hardware Cycling:** Frequent power ramps or shutdowns cause excessive wear on miners (ASICs) and power supply units (PSUs). Miners require significant time (often ~10 minutes) to stabilize and begin hashing effectively after a power state change ("flapping"), leading to lost revenue.
* **Battery Degradation:** Uncontrolled load demands during solar dips force rapid and frequent battery discharging/charging, drastically reducing battery lifespan and increasing operational costs.
* **Inverter Stress:** Sudden large load changes can stress or trip inverters.
* **Wasted Energy & Lost Revenue:** Failing to rapidly adjust miner loads to match available solar power (either ramping down during dips or ramping up during surges) leads directly to wasted energy potential and reduced mining output (profitability).

### 1.2 The Solution: Dynamic Solar Mining Control Simulation

This project provides a simulation environment to develop, test, and refine **Dynamic Solar Mining Control Systems**. The core purpose is to create intelligent controllers capable of managing the complex interplay between fluctuating solar generation, battery storage, base infrastructure loads, and the power consumption of a fleet of ASIC miners. By accurately simulating the system components and their interactions, we can evaluate control strategies in a safe, fast, and cost-effective manner.

### 1.3 Project Goal

The ultimate goal is to develop controller strategies that:
1.  **Maximize Solar Energy Utilization:** Ensure all available solar power is productively used for mining whenever possible, minimizing curtailment.
2.  **Maximize Mining Profitability:** Achieve the highest sustainable hashrate by intelligently managing miner power levels, leveraging efficiency gains from underclocking, and minimizing downtime.
3.  **Ensure System Stability:** Prevent grid collapse, voltage drops, or equipment damage by balancing power generation and consumption in real-time, respecting component limits.
4.  **Protect Critical Equipment:**
    * **Minimize Battery Cycling:** Extend battery lifespan by avoiding unnecessary deep or frequent charge/discharge cycles. Use the battery strategically for essential overnight loads and buffering short solar dips, rather than as a primary daytime power source for mining.
    * **Minimize Miner Stress:** Prevent frequent "flapping" (on/off/power changes) to reduce wear and tear and maximize effective hashing time by implementing cooldown periods and stable power allocation.

This simulator allows for rapid prototyping and testing of different control algorithms without risking real-world hardware.

## 2. Simulation Components

The simulator models the key elements of an off-grid solar mining operation:

* **Solar Panel Array (`simulation.py`):** Generates power based on a configurable maximum output (`max_solar_kw`), a simulated sinusoidal day/night cycle (`day_length_seconds`), and a basic cloud cover model (`cloud_cover`). Includes minor noise simulation. Tracks solar history for trend analysis (`get_solar_trend_kw_per_minute`). *Future enhancement: More realistic cloud event simulation.*
* **Battery Storage (`simulation.py`):** Represents the energy storage system.
    * Tracks State of Charge (SoC) based on **accurate kWh energy flow** (`update_battery`), resolving previous calculation issues. Energy balance considers solar generation minus the *final* total system load (miners + base load) for the step.
    * Models capacity degradation based on cycles and time (`battery_health`, `battery_equivalent_cycles`). Effective capacity (`battery_capacity_kwh`) decreases over time.
    * Has configurable charge/discharge power limits (`battery_charge_power_limit_kw`, `battery_discharge_power_limit_kw`).
    * Simulates voltage based on SoC (`simulate_voltage`), used for low-voltage cutoff checks (`LOW_VOLTAGE_SHUTDOWN_V`).
    * Discharge is limited by the minimum SoC threshold (`ADVANCED_MIN_BATT_DISCHARGE_SOC`).
* **Mining Units (ASICs) (`MinerState` in `simulation.py`, `utils.py`):** Represents individual miners.
    * Consumes power based on controller requests (`requested_power_limit_kw`) and system constraints (voltage, available power), resulting in `actual_power_limit_kw`.
    * Calculates hashrate based on actual power consumption using a **refined, piecewise linear efficiency curve** (`_calculate_hashrate` in `utils.py`) based on the S19j Pro example, modeling underclocking efficiency gains and overclocking losses more accurately.
    * Tracks operational status (`OFF`, `RUNNING`, `VOLT LIMITED`, `PWR LIMITED`).
    * Tracks uptime (`total_time_on_seconds`) and time of last power change (`last_power_limit_change_time`).
    * Includes parameters for power range (`MINER_MIN_POWER_KW`, `MINER_MAX_POWER_KW`) and cooldown (`MINER_POWER_CHANGE_COOLDOWN_SECONDS`).
* **Base Load (`simulation.py`, `utils.py`):** Represents the power draw of essential site infrastructure, including a constant component (`BASE_LOAD_INVERTER_NETWORK_KW`) and a variable component based on the number of *active* miners (`BASE_LOAD_FAN_KW_PER_MINER`). Calculated each step based on the previous step's active miners.
* **Controller (`controller.py`):** The brain of the operation. Contains logic to analyze the system state and decide the `requested_power_limit_kw` for each miner. Designed to be pluggable (`CONTROLLER_MAP`). The `advanced_controller` now includes predictive elements and refined allocation logic.
* **GUI (`gui.py`):** A graphical user interface built with PySide6. Allows users to:
    * Configure simulation parameters.
    * Start, pause, reset, save, and load simulations.
    * Monitor system status (SoC, net power, voltages, loads, uptime, **total hashrate, average hashrate**).
    * View real-time plots of key metrics using **Plotly** (via `QWebEngineView`) for improved interactivity and aesthetics.

## 3. Miner Model & Power Control

### 3.1 Adaptive Power Management via PSU Limits

Modern ASIC firmware (like Braiins OS+) allows for dynamic adjustment of the miner's Power Supply Unit (PSU) power limit. This is the core mechanism the controller uses to manage load. By changing the power limit, the controller influences both the miner's power consumption and its hashrate/efficiency.

### 3.2 Simulated Miner Performance (ANTMINER S19j Pro + Braiins - Refined Model)

This simulation models the performance characteristics based on testing data for an ANTMINER S19j Pro running Braiins firmware, using a **piecewise linear interpolation** between key operational points defined in `utils.py`:

* **Underclocking Target (`MINER_MIN_POWER_KW` = 2.568 kW):**
    * Hashrate: 95.0 TH/s (`HASHRATE_AT_MIN_KW_THS`)
    * Efficiency: ~27.0 J/TH (Calculated: `get_hashes_per_joule(2.568)`) - Most efficient point.
* **Default Power Target (`MINER_NOMINAL_POWER_KW` = 3.068 kW):**
    * Hashrate: 104.0 TH/s (`HASHRATE_AT_NOMINAL_KW_THS`)
    * Efficiency: ~29.5 J/TH (Calculated: `get_hashes_per_joule(3.068)`) - Baseline efficiency.
* **Overclocking Target (`MINER_MAX_POWER_KW` = 3.568 kW):**
    * Hashrate: 118.0 TH/s (`HASHRATE_AT_MAX_KW_THS`)
    * Efficiency: ~30.2 J/TH (Calculated: `get_hashes_per_joule(3.568)`) - Least efficient point, highest throughput.

The `_calculate_hashrate` function in `utils.py` interpolates linearly between these points. This refined model more accurately captures the efficiency benefits of underclocking and the diminishing returns of overclocking, which is critical for the controller's optimization decisions (`get_marginal_efficiency_delta`).

Underclocking is crucial during periods of low solar availability, maximizing efficiency (J/TH) to continue mining profitably. Overclocking maximizes throughput when excess power exists.

### 3.3 Preventing Miner "Flapping"

ASICs require considerable time (potentially 5-10 minutes or more) to initialize, stabilize, and reach their target hashrate after being powered on or having their power limit significantly changed. Frequent changes ("flapping") result in substantial downtime where the miner consumes power but produces little to no hashrate, severely impacting profitability and potentially stressing hardware.

* **Simulator Feature:** The `MINER_POWER_CHANGE_COOLDOWN_SECONDS` constant in `utils.py` enforces a minimum *simulated* time that must pass before the *simulator* accepts a different power level request for the same miner (`apply_miner_power_requests` in `simulation.py`).
* **Controller Goal:** The `advanced_controller` logic attempts to respect this cooldown internally during its allocation phase, favouring stable power allocation to minimize flapping and maximize effective hashing time.

## 4. Controller Development: Goals & Philosophy (Updated for `advanced_controller`)

The `controller.py` module is the heart of the optimization effort. The current `advanced_controller` aims to embody the following principles:

1.  **Maximize Solar Harvest & Profitability:**
    * Continuously monitor `current_solar_kw` and **solar trend** (`get_solar_trend_kw_per_minute`).
    * Estimate the next step's `estimated_next_base_load_kw`.
    * Calculate a **dynamic power buffer** (`dynamic_power_buffer_kw`) that increases if solar is dropping or near sunset.
    * Determine `target_total_miner_power` based on available solar minus the dynamic buffer and estimated base load.
    * Use a **greedy allocation algorithm** prioritizing **marginal efficiency** (`get_marginal_efficiency_delta`) to add/remove power in small steps (`CONTROLLER_POWER_STEP_KW`).
    * Use **miner runtime** (`total_time_on_seconds`) as a secondary sorting criterion during allocation to promote load balancing (prefer turning on/up miners with less runtime, prefer turning down/off miners with more runtime).
2.  **Preserve Battery Life:**
    * Treat the battery primarily as a buffer and for overnight base load, not the main daytime mining power source.
    * Prioritize reaching and maintaining a high SoC (`ADVANCED_SOC_TARGET_HIGH`, `ADVANCED_SOC_TARGET_LOW`) during the day using excess solar.
    * Reduce or stop mining load if SoC drops below `SOLAR_MATCHING_MIN_SOC_THRESHOLD` to allow charging.
    * Allow controlled discharge to buffer **short-term solar drops**, but aggressively reduce load if discharging continues while SoC is below `ADVANCED_SOC_TARGET_LOW`.
    * Strictly avoid discharging below `ADVANCED_MIN_BATT_DISCHARGE_SOC` (enforced in `simulation.py`).
    * Increase the power buffer near sunset (`get_time_until_sunset`) to conserve energy for overnight.
3.  **Protect Miners & Ensure Stability:**
    * Respect the `MINER_POWER_CHANGE_COOLDOWN_SECONDS` during allocation decisions to minimize flapping.
    * Implement failsafes (e.g., shut down miners if `battery_voltage < LOW_VOLTAGE_SHUTDOWN_V`, enforced in `simulation.py`).
    * The allocation mechanism inherently respects the calculated `available_power_for_miners`, preventing requests that would immediately violate system limits based on current solar and battery state.
4.  **Load Balancing (Improved):**
    * The secondary sorting criterion based on miner runtime in the greedy allocation loop helps distribute load more evenly over time compared to purely efficiency-based allocation.
5.  **Operational Frequency:**
    * The `advanced_controller` logic runs every `ADVANCED_CONTROLLER_TICK_RATE_SECONDS` (e.g., 5 simulated seconds) to allow rapid response while providing some buffer against noise.

## 5. Simulator Architecture & Usage

### 5.1 Key Files

* `main.py`: Entry point. Initializes the PySide6 app and the main GUI window. (No changes needed).
* `gui.py`: Defines the `SolarMiningApp` class (main window). Uses **Plotly** for plotting, displays status including **hashrate**, manages user interactions and simulation control.
* `simulation.py`: Contains `SimulationState` (holds all data) and `Simulator` (manages loop, state updates, physics). Includes **refactored battery model** and solar trend calculation.
* `controller.py`: Contains controller logic functions (`advanced_controller`, etc.) and `get_controller_decision` dispatcher. `advanced_controller` includes **predictive elements and runtime balancing**. **This is the primary file to modify for new control strategies.**
* `utils.py`: Contains constants, helper functions (clamping, voltage sim, **refined efficiency/hashrate calculations**, marginal efficiency), and state saving/loading logic.

### 5.2 Running the Simulation

1.  Ensure Python and required libraries (PySide6, numpy, **plotly**, **pandas**, **PySide6-WebEngine**) are installed.
    ```bash
    pip install PySide6 numpy plotly pandas PySide6-WebEngine
    ```
2.  Navigate to the project directory in your terminal.
3.  Run the main script:
    ```bash
    python minesimulator/main.py
    ```
    *(Adjust python path if necessary based on your environment setup)*
4.  Use the GUI to set parameters, start/pause/reset the simulation, and observe the results on the Plotly chart and status panels.

### 5.3 Modifying/Adding Controllers

1.  Open `minesimulator/controller.py`.
2.  **To Modify Existing Logic:** Edit functions like `advanced_controller`.
3.  **To Add New Logic:**
    * Define a new Python function that accepts `state: SimulationState` as input.
    * This function must return a list of tuples: `[(miner_id, requested_power_kw), ...]`. Ensure every active miner ID is included in the output list.
    * Add your new function's name and reference to the `CONTROLLER_MAP` dictionary.
    * ```python
        # Example:
        def my_new_controller(state: SimulationState) -> List[Tuple[int, float]]:
            # ... your logic here ...
            decisions = []
            # Ensure decisions list covers all miner IDs in state.miners
            # Example: default to off if not otherwise specified
            miner_ids = {m.id for m in state.miners}
            assigned_ids = set()
            # ... your logic to populate decisions for some miners ...
            for miner_id, power in your_calculated_decisions:
                 decisions.append((miner_id, power))
                 assigned_ids.add(miner_id)
            # Add default decisions for unassigned miners
            for miner_id in miner_ids - assigned_ids:
                 decisions.append((miner_id, MINER_OFF_POWER_KW))
            return decisions

        CONTROLLER_MAP = {
            # ... existing controllers ...
            "MyNewController": my_new_controller, # Add your controller
        }
        ```
4.  Restart the simulator and select your new controller from the "Controller Logic" dropdown in the GUI.

## 6. Current State, Known Issues & Roadmap (Updated)

### 6.1 Implemented Features
* Simulation of solar cycle, basic cloud cover impact.
* **Refined battery model** with accurate kWh-based energy flow, SoC tracking, charge/discharge limits, voltage simulation, and wear calculation.
* Miner model with configurable power range, status tracking, cooldown, and **refined piecewise linear efficiency curve**.
* Pluggable controller architecture with an **`advanced_controller` incorporating predictive elements (solar trend, time-to-sunset), dynamic buffering, and efficiency/runtime-based allocation.**
* **PySide6 GUI with Plotly integration** for interactive plotting.
* GUI displays key parameters, system status, miner status, **total hashrate, and rolling average hashrate**.
* Save/Load simulation state functionality (JSON format).

### 6.2 Known Issues
* *(None currently identified based on recent fixes. Further testing may reveal new issues.)*

### 6.3 Roadmap / Future Enhancements
* **Advanced Cloud Simulation:** Implement an event-based cloud model allowing simulation of varying cloud densities and durations, accurately reflecting the sharp, significant drops (and occasional edge-effect spikes) in solar power observed in reality. *(High Priority)*
* **Controller Refinements:**
    * Explore more sophisticated predictive methods (e.g., short-term forecasting).
    * Investigate hysteresis in controller decisions to further reduce minor oscillations.
    * Consider temperature impacts on efficiency/performance if thermal model is added.
* **(Future) Thermal Management:** Integrate simulation of miner and container temperatures. Develop controller logic to adjust miner power and (simulated) fan speeds based on thermal readings. This is a significant addition.
* **(Future) Miner Health Model:** Simulate varying miner health/degradation, potentially influencing efficiency, power limits, or controller decisions.
* **GUI Enhancements:** Add more detailed performance metrics (e.g., total energy mined, cost analysis if price data is added), improve plot customization options.
* **Unit Testing:** Add comprehensive unit tests for simulation, controller, and utility functions.

## 7. Contributing (Optional)

Contributions are welcome! Potential areas include:
* Implementing new controller strategies in `controller.py`.
* Improving the realism of the simulation models (especially clouds).
* Enhancing the GUI (metrics, plot options).
* Refactoring code for clarity or performance.
* Adding unit tests.

