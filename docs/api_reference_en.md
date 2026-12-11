# API Reference

This section introduces the core classes and method interfaces of the Alicia-D SDK.

---

## Initialization Interface: `create_robot`

```python
from alicia_d_sdk import create_robot

robot = create_robot(
    port="",                    # Serial port (empty string for auto-detection)
    gripper_type=None,          # Gripper type ("50mm" or "100mm"), None to read from cache or default "50mm"
    debug_mode=False,           # Debug mode
    auto_connect=True,          # Auto-connect on creation
    base_link="base_link",      # Base link name
    end_link="tool0",           # End-effector link name
    backend=None,               # Computation backend, 'cpp', 'numpy', or 'torch' (default: None, uses 'cpp')
    device="cpu"                # Device for torch backend, 'cpu' or 'cuda' (default: 'cpu', ignored for 'cpp' / 'numpy')
)
```

---

## Control Interface: `alicia_d_sdk.api.synria_robot_api.SynriaRobotAPI`

```python
from alicia_d_sdk import create_robot

robot = create_robot()
```

### Main Methods:

#### Connection Management:
- `connect()`  
  Connect to the robot and detect firmware version

- `disconnect()`  
  Disconnect from the robot and stop update thread

- `is_connected()`  
  Check if the robot is connected

#### Robot Role (new read-only interface):

- `get_robot_role(timeout=1.0) -> Dict`

  Returns `declared_role` from the serial-number product mapping and `confirmed_role` from firmware startup topology verification. Values are `leader` (teaching arm), `follower` (operating arm), or `unknown`. The same method is available on `robot.servo_driver`.

  `query_status=ok` means a valid matching response was received. `confirmation_reason` is `matched`, `not_initialized`, `unknown_product`, `topology_mismatch`, or `unsupported_product`. A successful query may still report an unknown role. `expected_servo_mask` and `startup_servo_mask` describe expected and observed startup IDs, not live bus health.

  Requires the updated >=6.2.0 firmware. Explicit calls on older firmware return `version_unsupported` without sending the new command; demo 00 retains its old flow on older firmware. Unconfirmed identity, an unstopped reader, timeout, malformed replies, and transport failures report `identity_unconfirmed`, `reader_busy`, `timeout`, `protocol_error`, and `transport_error`. No declared role is substituted for firmware confirmation. A non-finite or non-positive timeout raises `ValueError`.

  Does not probe servos again or change mode, output, targets, role, or the existing `robot_type` cache. It owns the query transaction and pauses/restores the original reader. Call explicitly outside high-frequency control loops; connection and ordinary sending never call it automatically.

```python
roles = robot.get_robot_role()
print(roles['declared_role'], roles['confirmed_role'], roles['query_status'])
```

#### Motion Control:
- `set_home(speed_deg_s=10, gripper_speed_deg_s=483.4)`  
  Move the robot to the initial position. Only a confirmed ADF arm also receives a gripper-open target of 1000. Non-ADF arms receive no generated gripper target; identity comes from the existing connection snapshot without an extra query.
  
  **Parameters:**
  - `speed_deg_s`: Joint motion speed (degrees per second), can be int/float (same for all joints) or list/array (per-joint speeds), default 10
  - `gripper_speed_deg_s`: Gripper speed (degrees per second), if None, uses default 5500 ticks/s (≈483.4 deg/s), default 483.4

  **Returns:** `None`. This compatibility method does not return an arrival boolean.

- `set_robot_state(target_joints=None, gripper_value=None, joint_format='rad', speed_deg_s=10, gripper_speed_deg_s=483.4, tolerance=0.1, timeout=10.0, wait_for_completion=True)`  
  Unified interface for setting joint and gripper targets, supports simultaneous setting of joint angles and gripper position
  
  **Parameters:**
  - `target_joints`: Optional target joint angles list (radians or degrees). If None, keeps current angles
  - `gripper_value`: Optional gripper value (0-1000, 0 is fully closed, 1000 is fully open). If None, keeps current value
  - `joint_format`: Unit format for joints, 'rad' (radians) or 'deg' (degrees), default 'rad'
  - `speed_deg_s`: Joint motion speed (degrees per second), can be int/float (same for all joints) or list/array (per-joint speeds, range 4.39-439.45 deg/s), default 10
  - `gripper_speed_deg_s`: Gripper speed (degrees per second), if None, uses default 5500 ticks/s (≈483.4 deg/s), default 483.4
  - `tolerance`: Joint target tolerance (radians), default 0.1
  - `timeout`: Maximum wait time (seconds), default 10.0
  - `wait_for_completion`: If True, wait until target reached, default True
  
  **Returns:** A boolean. With `wait_for_completion=False`, success still means sent; targets may be updated before arrival, without added arrival queries, waits or retries. Waiting requires complete valid six-axis feedback. A gripper target whose final feedback remains unavailable returns False. Waiting calls that previously reported false success now return False, which callers must handle. Signatures, default tolerances, timeouts and frame formats are unchanged.

- `set_pose(target_pose, backend=None, method='dls', pos_tol=1e-3, ori_tol=1e-3, max_iters=500, num_initial_guesses=10, initial_guess_strategy='current', initial_guess_scale=1.0, random_seed=None, speed_deg_s=10, gripper_speed_deg_s=483.4, execute=True, force_execute=False)`  
  Move the end-effector to target pose using inverse kinematics
  
  **Parameters:**
  - `target_pose`: Target pose as [x, y, z, qx, qy, qz, qw] (position + quaternion)
  - `backend`: Computation backend, 'cpp', 'numpy', or 'torch' (default: None, uses backend set at initialization; SDK default is 'cpp')
  - `method`: IK solver method, 'dls' (damped least squares), 'pinv' (pseudo-inverse), or 'transpose', default 'dls'
  - `pos_tol`: Position tolerance in meters, default 1e-3
  - `ori_tol`: Orientation tolerance in radians, default 1e-3
  - `max_iters`: Maximum number of iterations, default 500
  - `num_initial_guesses`: Number of initial guesses (multi-start), default 10
  - `initial_guess_strategy`: Initial guess strategy, 'zero', 'random', 'sobol', 'latin', 'center', 'uniform', 'current' (default: 'current', uses current joint angles)
  - `initial_guess_scale`: Scale factor for initial guesses (0.0 to 1.0), default 1.0
  - `random_seed`: Random seed for reproducibility, default None
  - `speed_deg_s`: Joint motion speed (degrees per second), can be int/float (same for all joints) or list/array (per-joint speeds), default 10
  - `gripper_speed_deg_s`: Gripper speed (degrees per second), if None, uses default 5500 ticks/s (≈483.4 deg/s), default 483.4
  - `execute`: Execute motion if True and IK succeeds, default True
  - `force_execute`: Force execute motion even if IK failed (requires q to be available), default False
  
  **Returns:** Dictionary with success, q, iters, pos_err, ori_err, message, motion_executed, computation_time

#### Trajectory Planning:
- `plan_joint_trajectory(waypoints, planner_type='b_spline', duration=None, num_points=800, bspline_degree=5, segment_method='quintic', duration_per_segment=None, num_points_per_segment=100, gripper_waypoints=None)`  
  Plan joint space trajectory, supports B-Spline and multi-segment planners
  
  **Parameters:**
  - `waypoints`: Array of joint waypoints [n_waypoints, n_dof] in radians
  - `planner_type`: Planner type, 'b_spline' or 'multi_segment', default 'b_spline'
  - `duration`: Total trajectory duration in seconds (for B-Spline)
  - `num_points`: Number of points in trajectory (for B-Spline), default 800
  - `bspline_degree`: B-Spline degree, 3 (cubic) or 5 (quintic), default 5
  - `segment_method`: Multi-segment method, 'cubic' or 'quintic', default 'quintic'
  - `duration_per_segment`: Duration per segment in seconds (for Multi-Segment)
  - `num_points_per_segment`: Number of points per segment (for Multi-Segment), default 100
  - `gripper_waypoints`: Optional array of gripper values [n_waypoints] (0-1000)
  
  **Returns:** Dictionary with 't', 'q', 'qd', 'qdd', and optionally 'gripper'

- `plan_cartesian_trajectory(waypoints, duration=None, num_points=100, backend=None)`  
  Plan Cartesian space spline trajectory
  
  **Parameters:**
  - `waypoints`: Array of waypoint poses [n_waypoints, 4, 4] (transformation matrices) or [n_waypoints, 3] (positions only)
  - `duration`: Total trajectory duration in seconds (optional, auto-estimated if None)
  - `num_points`: Number of points in trajectory, default 100
  - `backend`: Computation backend, 'cpp', 'numpy', or 'torch' (default: None, uses backend set at initialization; SDK default is 'cpp')
  
  **Returns:** Dictionary with 't', 'poses', 'positions', 'orientations', 'velocities', 'accelerations'

- `solve_ik_for_trajectory(target_poses, q_init=None, method='dls', max_iters=100, pos_tol=1e-2, ori_tol=1e-2, num_initial_guesses=5, initial_guess_strategy='random', initial_guess_scale=0.6, random_seed=None, backend=None, use_previous_solution=True)`  
  Batch solve inverse kinematics for a sequence of Cartesian poses
  
  **Parameters:**
  - `target_poses`: Array of target poses [n_poses, 4, 4] (transformation matrices)
  - `q_init`: Initial joint configuration (uses current joints if None)
  - `method`: IK solver method, 'dls', 'pinv', or 'transpose', default 'dls'
  - `max_iters`: Maximum IK iterations per pose, default 100
  - `pos_tol`: Position tolerance in meters, default 1e-2
  - `ori_tol`: Orientation tolerance in radians, default 1e-2
  - `num_initial_guesses`: Number of initial guesses for multi-start, default 5
  - `initial_guess_strategy`: Initial guess strategy, default 'random'
  - `initial_guess_scale`: Scale factor for initial guesses (0.0 to 1.0), default 0.6
  - `random_seed`: Random seed for reproducibility, default None
  - `backend`: Computation backend, 'cpp', 'numpy', or 'torch' (default: None, uses backend set at initialization; SDK default is 'cpp')
  - `use_previous_solution`: If True, use previous solution as initial guess (ensures continuity), default True
  
  **Returns:** Dictionary with 'joint_angles', 'ik_results', 'success_rate', 'statistics'

#### Status Retrieval:
- `get_robot_state(info_type="joint_gripper", timeout=1.0, cache=True)`  
  Unified interface for retrieving robot state information. Returns different data types based on `info_type`:
  
  **Parameters:**
  - `info_type`: Type of information to retrieve. Options:
    - `"joint_gripper"`: Returns `JointState` object (default), containing:
      - `angles`: List of six joint angles (radians)
      - `gripper`: Gripper opening value (0-1000, 0 is fully closed, 1000 is fully open)
      - `timestamp`: Timestamp (seconds)
      - `run_status_text`: Run status text ("idle", "locked", "sync", "sync_locked", "overheat", "overheat_protect", "unknown")
    - `"joint"`: Returns only joint angles as `List[float]` (radians)
    - `"gripper"`: Returns only gripper value as `float` (0-1000)
    - `"version"`: Returns version info dictionary with `serial_number`, `hardware_version`, `firmware_version`
    - `"temperature"`: Returns servo temperatures as `List[float]` (Celsius)
    - `"velocity"`: Returns servo velocities as `List[float]` (degrees per second)
    - `"self_check"`: Returns self-check status dictionary with `raw_mask`, `bits`, `timestamp`
    - `"gripper_type"`: Returns gripper type string (e.g., "50mm" or "100mm"), or None if unavailable
  - `timeout`: Maximum wait time in seconds (default: 1.0)
  - `cache`: Whether to use cache (only effective for gripper_type), default True
  
  **Returns:** Data of the requested type, or `None` if failed

- `get_pose(backend=None)`  
  Get current end-effector position and orientation, returns a dictionary containing `transform`, `position`, `rotation`, `euler_xyz`, `quaternion_xyzw`
  
  **Parameters:**
  - `backend`: Computation backend, 'cpp', 'numpy', or 'torch' (default: None, uses backend set at initialization; SDK default is 'cpp')
  
  **Returns:** Dictionary with pose information, or None if failed

- `print_state(continuous=False, output_format='deg', fps=200.0)`  
  Print current robot information, supports continuous printing, supports angle/radian format. Includes joint angles, gripper state, end-effector pose, temperature, velocity, and more
  
  **Parameters:**
  - `continuous`: If True, print continuously; if False, print once, default False
  - `output_format`: Angle format, 'deg' (degrees) or 'rad' (radians), default 'deg'
  - `fps`: Target frames per second for continuous mode (Hz), default 200.0

- `get_current_feedback(timeout=1.0, *, version=2)`

  Read six-axis measured current in A, position counts and sample validity. With supported firmware, version=3 also returns fault-isolation state. Returns a dictionary or None; check valid and sample_age_ms before using measurements.

- `get_gravity_compensation_status(timeout=1.0)`

  Read gravity-compensation state. A pending result needs a later query; raw current fields are not measured current.

#### Gripper Control:
Only confirmed ADF arms have a gripper actuator. On non-ADF teaching arms the similarly named feedback field is a passive handle reading, not an executable gripper target. Demos 08/09 retain that field in old files but replay only six joints on non-ADF arms.

- `set_robot_state(gripper_value=...)`  
  Control gripper through unified interface, gripper_value range 0-1000 (0 is fully closed, 1000 is fully open)
  
  **Examples:**
  ```python
  # Open gripper
  robot.set_robot_state(gripper_value=1000)
  
  # Close gripper
  robot.set_robot_state(gripper_value=0)
  
  # Set joints and gripper together
  robot.set_robot_state(target_joints=[0.1, 0.2, 0.3, 0.4, 0.5, 0.6], gripper_value=500)
  ```

#### System Control:
- `torque_control(command, timeout=1.0)`  
  Enable or disable torque ('on' or 'off')
  
  **Parameters:**
  - `command`: Command, 'on' or 'off'
  - `timeout`: Maximum time to wait for response in seconds, default 1.0
  
  **Returns:** True if successful, False otherwise

- `zero_calibration()`  
  Deprecated interactive entry point. Route selection follows servo capabilities. HLS confirms completion; standard protocol returns send success, which does not confirm a permanent write. Neither route automatically re-enables torque or retries the write.

- `hls_zero_calibration_status(timeout=1.0)` / `hls_zero_calibrate(timeout=30.0)`
  Query zero-calibration status or run permanent HLS zero calibration. Before writing, select POSITION, disable torque, and support the arm at the URDF zero pose. See the [calibration guide (Chinese)](hls-zero-calibration.md).


- `set_gravity_compensation(enabled, timeout=1.0)`

  Request gravity-compensation enable/disable. Returns a status dictionary or None; a pending response does not confirm completion. See the GUI guide for the supported startup and stop sequence.

- `clear_fault_isolation(timeout=3.0)`

  Send a clear request, including when there is no current fault. Returns a dictionary containing `status`, `reason`, `request_id` and `confirmed`.

  - `no_fault`: no current fault.
  - `cleared`: isolation cleared and recovery confirmed.
  - `fault_present`: fault remains; isolation is retained.
  - `recovery_failed`: recovery failed or its outcome is unconfirmed; check `confirmed` and the reason.

  Recovery may restore previously enabled joints and holds the current pose in position mode. Query an unconfirmed outcome without automatically repeating the clear request.

  With supporting firmware, healthy joints may remain enabled during isolation. An explicit OFF while isolated cancels the saved re-enable intent. Interpret fault, isolation and output state together; a latched fault does not mean every joint is disabled.


---

## Hardware Interface: `alicia_d_sdk.hardware.ServoDriver`

Access the driver through `robot.servo_driver` for serial communication, feedback and low-level control.

### Main Methods:

#### Connection Management:

- `connect(*, start_reader=True) -> bool`

  Open the verified connection; start the feedback thread by default. Set start_reader=False only when the caller manages transactions.

- `disconnect()`

  Close the connection and stop the feedback thread.

The new `get_robot_role(timeout=1.0)` returns the same role dictionary as the high-level method documented above.

#### Information Requests:

- `acquire_info(info_type, wait=False, timeout=2.0, retry_interval=0.2) -> bool`

  Send an information request. Supported names include version, joint_gripper, temperature, velocity, self_check and gripper_type. torque_on/torque_off control output; zero_cali writes zero calibration. Send success is not per-servo readback.

#### Control:

- `set_joint_and_gripper(joint_angles=None, gripper_value=None, speed_deg_s=10, gripper_speed_deg_s=None) -> bool`

  Send an ordinary combined target. Joint angles use radians, gripper values use 0..1000, and speed arguments use degrees/second. The result indicates send success.

- `set_single_joint_position(joint_id, position, speed=50) -> bool`

  Send one ordinary 06/04 target and return send success, without extra status queries, mode/torque changes or terminal waiting. This low-level interface uses its existing integer protocol fields; it is separate from the native-speed API.

Ordinary degree/second motion is converted to HLS servo units by firmware supporting the ordinary-speed fix. Existing SDK quantization is retained: a 10 deg/s command sends 100 counts/s, approximately 8.784 deg/s on HLS. This does not change the public units.

#### HLS Control and Feedback:

These driver methods require firmware supporting the corresponding interfaces.

- `set_control_mode(mode, timeout=3.0)`

  Select whole-arm position/current physical mode; does not automatically enable torque.

- `set_joint_currents(currents_ampere, valid_mask=63, timeout=3.0)`

  Set six DIRECT current targets in A, updating selected axes only. Input range is -13.305..13.305 A per axis; firmware may impose lower limits.

- `stop_current_output(timeout=3.0)`

  Ramp DIRECT, GRAVITY, TELEOP or HOLD output to zero while retaining physical mode; does not disable torque.

- `select_gravity_profile(profile_id, timeout=3.0)`

  Select a firmware gravity model in POSITION with torque disabled. Firmware with product-specific models uses profile 3 and the saved mounting configuration; selection alone does not enable compensation.

- `select_teleop_source(timeout=3.0)`

  Explicitly select TELEOP in CURRENT without enabling torque.

- `get_force_status(timeout=1.0)`

  Read modes, capabilities and the last request outcome. Historical result/phase and live fault are separate.

- `get_current_feedback(timeout=1.0, *, version=2)`

  Read measured current, position counts and validity; version=3 requires supporting firmware.

- `clear_fault_isolation(timeout=3.0)`

  Return the same four business states, reasons, request ID and confirmation flag as the high-level method.

- `set_gravity_compensation(enabled, timeout=1.0)`

  Request gravity enable/disable through the 06/21 compatibility interface; poll again on PENDING.

- `get_gravity_compensation_status(timeout=1.0)`

  Read gravity-compensation state; raw current fields are not measurements.

- `get_gravity_model_identity(profile_id=3, timeout=1.0)`

  Read the board-selected model identity and digest without loading or replacing parameters.

- `set_current_hold(positions_rad, velocities_rad_s, kp_ampere_per_rad, kd_ampere_second_per_rad, feedforward_ampere, valid_mask=63, gravity=True, timeout=3.0)`

  Set six-axis current-domain PD: position in rad, velocity in rad/s, Kp in A/rad, Kd in A·s/rad and feedforward in A. Use only confirmed-ready axes; protocol availability is not physical hold acceptance.

- `get_current_hold_status(timeout=1.0)`

  Read per-axis HOLD readiness and status; no HOLD axes have completed physical acceptance.

Mutation transactions return a dictionary even when the firmware refuses a request. Only completed=True (result=0 and phase=0) confirms application, not arrival. Send failure or timeout returns None; this does not cancel an accepted request or confirm zero output. Invalid arguments or frames raise ValueError; transport exceptions may propagate. Fault recovery uses its explicit business result described above.

Mode, current source and torque enable are independent. Validate measured-current valid flags and sample_age_ms; current is not calibrated joint torque or external force. Clearing buffered responses cannot strictly associate a late response, and sample age excludes host transport backlog.

#### UR Mounting Configuration:

V-product recognition (ADVS/ADVX/ADVT) and fixed alternate geometry require firmware >=6.2.1 and the updated SDK. The existing 07/00 role query still requires firmware >=6.2.0.

The SDK checks the handshake version for V products on each connection. Below 6.2.1 or with an unconfirmed version, diagnostic queries, explicit torque-off, current/gravity stop, and return to POSITION remain available. Position/current/HOLD targets, enabling output, starting gravity/teleop, profile selection, mount saves, permanent zero calibration, and fault-isolation recovery are blocked. Query support depends on the actual response. Rejected low-level sends return False; current/gravity transactions and mount-save prechecks raise ValueError. This check adds no queries, retries, or arrival waits. Existing U/ADLU and other products retain their previous behaviour.

- `get_ur_wrist_mount(timeout=1.0) -> Dict`

  Call explicitly on the connected `robot.servo_driver`. Returns `active_mount` (this boot), `saved_mount` (Flash), `raw_saved_flag`, and `reboot_required`; check `completed` and `result_name` first. For UR products, `current` means standard UR and `flipped180` means alternate UR. V codes (ADVS/ADVX/ADVT) fix the alternate configuration; existing U/ADLU devices retain Flash-based selection. This does not probe physical installation. V responses preserve the real Flash fields without reporting a restart requirement caused by an old flag. A successful V response reporting a standard active mount is rejected as a mismatch.

- `set_ur_wrist_mount(mount, timeout=5.0) -> Dict`

  Saves once. ADUT/ADLU allow either mount, effective after restart. ADVT only allows flipped180; its active mount is fixed by the V identity, so saving does not require a restart. Saving still requires actual six-axis force capability, disabled POSITION, and board readiness. ADUS/ADUX and ADVS/ADVX cannot save. Check state and confirm the operation before calling, then query readback. A timeout never triggers an automatic retry and does not prove Flash was unchanged. V products require firmware and SDK builds supporting the new codes.

These are existing `ServoDriver` methods; no same-name wrapper is added to `SynriaRobotAPI`. The transaction owns the serial connection, pauses and restores the reader, and clears received input. Use it explicitly once, outside high-frequency target sending or state polling. Demo: `python examples/17_demo_ur_mount.py`; add `--set-mount current|flipped180` to save. Unsupported queries report failure.

#### HLS Native Position:

- `get_native_position_capabilities(timeout=1.0, *, trace=None)`

  Read native-position support and the ordinary-speed contract without changing output.

- `set_native_joint_positions(positions_raw, speeds_raw, valid_mask=63, timeout=3.0, *, trace=None)`

  Set real position counts 0..4095 (no J1 inversion) and native speeds 0..32767. Zero speed stops; values 1/2 are approximately 4.392/8.784 deg/s on HLS. Unselected axes are unchanged. Does not switch modes, enable torque or change limits.

Completion confirms target application, not arrival. Unsupported firmware and timeout do not trigger fallback or replay. First use and a replacement connection read the latest board request ID before allocating one.

The optional trace(direction, frame) callback records raw frames. If it fails after sending, the SDK still handles the request terminal result or timeout and restores the reader before raising current_transaction.TraceRecordingError. The exception carries command_sent, outgoing and transaction_result; do not replay a target because recording failed.

#### Feedback Update Statistics:

- `get_joint_update_stats() -> Dict`

  Read local parser statistics without sending a query or changing device state. The result contains:

  - `frames_received`: lifetime count of successfully parsed 06/00 joint frames, including identical angles.
  - `last_received_monotonic_s`: host monotonic time when the last joint state was published, or None before the first valid joint frame.

  Initial values are 0 and None. Other frame types, invalid joint payloads and repeated cache reads do not increment this count. JointState fields and its wall-clock timestamp are unchanged. Host parse time is not a device sampling timestamp or proof of transport freshness.

  `serial_comm.get_processing_stats()` retains three integer fields: frames_processed counts validated frames returned by the receiver, frames_dropped counts candidates rejected by CRC or frame-tail checks, and buffer_size is the current byte count. These are lifetime counters; use snapshot differences for an interval. Bad candidates are not a measurement of device packet loss. Noise, incomplete-frame waiting and explicit input cleanup do not increment frames_dropped.

#### Thread Management:

- `start_update_thread()`

  Start the background feedback reader.

- `stop_update_thread()`

  Stop the background feedback reader.

- `is_update_thread_running() -> bool`

  Return whether the feedback reader is running.

### Data Parser: `alicia_d_sdk.hardware.DataParser`

Access parsed data through `robot.servo_driver.data_parser`.

- `get_info(info_type)`

  Return parsed information for the requested type.

- `get_joint_state()`

  Legacy joint-state accessor; prefer get_info("joint_gripper").

- `get_joint_update_stats() -> Dict`

  Return the same local counters exposed by ServoDriver.get_joint_update_stats(); does not access the serial port.

**Note:** Prefer SynriaRobotAPI for ordinary application control.

---

## RoboCore Integration

The SDK integrates the [RoboCore](https://github.com/Synria-Robotics/RoboCore) library, providing high-performance kinematics and trajectory planning functionality:

### Kinematics Functions (from robocore.kinematics):
- `forward_kinematics(robot_model, q, backend='cpp', return_end=True)`
- `inverse_kinematics(robot_model, pose, q_init, backend='cpp', method='dls', ...)`
- `jacobian(robot_model, q, backend='cpp', method='analytic')`

Note: the SDK defaults to the `cpp` backend, while `numpy` and `torch` remain available as explicit overrides.


### Trajectory Planning Functions (from robocore.planning):

- `cubic_polynomial_trajectory(q_start, q_end, duration, num_points)`
- `quintic_polynomial_trajectory(q_start, q_end, duration, num_points)`
- `linear_joint_trajectory(q_start, q_end, duration, num_points)`
- `linear_cartesian_trajectory(robot_model, pose_start, pose_end, duration, ...)`
- `trapezoidal_velocity_profile(distance, max_vel, max_acc)`


---

For more details, please refer to the source code documentation or check the log files in the `logs/` directory.

### Grip preferences (06/29)

`get_grip_configuration(timeout=1.0)` queries without changing output. `set_grip_configuration(right_button_gravity, remote_force, timeout=5.0)` saves both Boolean preferences once. Both methods are available on robot and robot.servo_driver. This interface is provided from firmware 6.2.1; an older firmware without a valid reply times out and is never sent a save. Existing API signatures and streaming sends are unchanged.

Actual force-capable arms default to both preferences enabled. The right-button gravity preference takes priority: the illuminated right button enables gravity compensation, turning it off returns to disabled POSITION, and remote force remains muted even when its preference is enabled. Disable the gravity preference to use the right button for position locking; remote-force permission then follows its own preference. Locking takes priority, and unlocking only accepts fresh remote samples. Standard products retain synchronization and position locking and cannot save force preferences. Left-button synchronization preserves local compensation/locking. Double-click and long-press states are ignored by the main controller.

Results include completed/result_name, force_capable, active_flags/saved_flags/effective_flags, right_button_function, remote_force_allowed/remote_force_muted, and both raw Flash words. Flag bit0 is right-button gravity and bit1 is remote force; permission does not mean motor output is enabled.

Saving requires both buttons off, disabled POSITION, no compensation, and an idle controller. A confirmed save takes effect immediately without enabling output. BUSY indicates unmet preconditions; FLASH_ERROR indicates a write or verification failure. A timeout never triggers a save retry; query to verify. V-product writes still require firmware >=6.2.1; older diagnostic connections only permit the exact read-only 06/29 query.
