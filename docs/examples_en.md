# Example Code Guide

The `examples/` directory contains multiple demonstration scripts showing how to use the Alicia-D SDK to control the robotic arm.

---

All commands below run from the `examples/` directory. Start with `cd examples`.

## 📁 File Structure

```
examples/
├── 00_demo_read_version.py              # Read firmware version
├── 01_torque_switch.py                  # Torque control
├── 02_demo_set_new_zero.py              # Set a new zero
├── 03_demo_read_state.py                # Read state
├── 04_demo_move_gripper.py              # Gripper control
├── 05_demo_move_joint.py                # Joint motion
├── 06_demo_forward_kinematics.py        # Forward kinematics
├── 07_demo_inverse_kinematics.py        # Inverse kinematics
├── 08_demo_drag_teaching.py             # Drag teaching
├── 09_demo_joint_traj.py                # Joint trajectory planning
├── 10_demo_cartesian_traj.py            # Cartesian trajectory planning
├── 11_benchmark_read_joints.py          # Joint read benchmark
├── 12_utmostFPS.py                      # Maximum FPS test
├── 13_demo_gravity_compensation.py      # Gravity compensation
├── 14_demo_current_control.py           # Current control
├── 16_demo_fault_recovery.py            # J1 fault recovery
├── 17_demo_ur_mount.py                  # UR mounting query and save
└── 18_demo_grip_config.py               # Grip preferences / 握把Flash配置
```

## 📜 Example List

### 0. `00_demo_read_version.py`
**Read Robot Firmware Version**
- Always run this script first to detect firmware version before use
- Uses `get_robot_state("version")` to get version information
- On firmware >=6.2.0, directly calls the new `get_robot_role()` and displays both declared and firmware startup-confirmed roles, including query status or confirmation reason when unknown
- Older firmware retains the original behavior without a new role query; role, force capability, and gripper capability remain separate
- Uses `get_robot_state("gripper_type")` to get gripper type
- If timeout or no version output is displayed, baud rate may need adjustment

**Usage:**
```bash
python 00_demo_read_version.py
```

---

### 1. `01_torque_switch.py`
Switch the torque state (power on/off) of all robot joints. After power off, the robot arm can be freely dragged.

**Parameters:**
- `--port`: Serial port (optional)

**Features:**
- First disable torque, then enable torque
- Robot arm can be manually dragged after torque is disabled
- Re-enable torque after teaching is complete

**Notes:**
- Manually support the robot arm before disabling torque to prevent sudden drop
- Always re-enable torque after teaching is complete

**Usage:**
```bash
python 01_torque_switch.py
```

---

### 2. `02_demo_set_new_zero.py`

Set the permanent zero for standard or HLS servos after device identification.

**Parameters:**
- `--port`: Serial port; auto-detect when omitted; default `not specified`
- `--debug`: Show detailed diagnostics
- `--status`: Read-only status; do not send an operation request
- `--read-timeout`: Read timeout in seconds; default `1.0`
- `--timeout`: Operation wait limit in seconds; default `30.0`
- `--output`: New JSON recording path; existing files are not overwritten; default `not specified`

**Features:**
- Read board version and six servo identities before selecting the calibration route.
- Confirm support before disabling torque, then confirm the mechanical zero pose before a single write.
- Completion, cancellation and errors do not automatically re-enable torque.

**Usage:**
```bash
python 02_demo_set_new_zero.py --status
python 02_demo_set_new_zero.py
```

[Calibration guide (Chinese)](hls-zero-calibration.md)

---

### 3. `03_demo_read_state.py`
Continuously read and print robot arm joint angles, end-effector pose, and gripper state. Supports single or continuous printing mode.

**Parameters:**
- `--port`: Serial port (optional)
- `--gripper_type`: Gripper model, default `50mm`
- `--format`: Angle display format, optional `rad` (radians) or `deg` (degrees), default `deg`
- `--single`: Print state once, default is continuous printing
- `--fps`: Target frames per second for continuous mode, default `30.0`

**Use Cases:**
- Debugging and troubleshooting
- Real-time monitoring of robot arm state
- Verifying control command execution effects

**Usage:**
```bash
# Continuous printing (press Ctrl+C to stop)
python 03_demo_read_state.py --gripper_type 50mm --fps 30

# Single print
python 03_demo_read_state.py --single
```

---

### 4. `04_demo_move_gripper.py`
Gripper control: Control gripper to open or close to specified angle. Gripper value range is 0-1000 (0 is fully closed, 1000 is fully open).
Confirmed ADFS/ADFX follower arms execute the sequence. All recognized D-series leader arms and unknown identities exit with a message before any gripper target is sent.

**Parameters:**
- `--port`: Serial port (optional)

**Features:**
- Automatic demo execution: fully open → fully close → half open
- Uses `set_robot_state(gripper_value=...)` to control gripper
- Uses `get_robot_state("gripper")` to read current gripper value
- Supports waiting for gripper motion completion

**Usage:**
```bash
python 04_demo_move_gripper.py
```

---

### 5. `05_demo_move_joint.py`
Use joint space motion to control robot arm movement to set angles. Uses the ordinary position-control API with degree or radian input.

**Parameters:**
- `--port`: Serial port (optional)
- `--speed_deg_s`: Joint motion speed (degrees/second), default 10, range 5-400

**Features:**
- Automatic demo execution: home → move to target angle → home
- Uses unified joint and gripper target interface `set_robot_state()`
- Supports `wait_for_completion=True` to wait for motion completion

**Before running:**
- Prepare position mode and torque using demo 01 or existing APIs, and check the full path.
- Preflight is read-only. It does not hold the pose, switch modes or manage torque.
- HLS devices need the ordinary-speed firmware fix; an unconfirmed capability check stops execution.
- A failed move stops subsequent targets and reads diagnostics. The current target and torque are not automatically changed.

**Usage:**
```bash
python 05_demo_move_joint.py --port /dev/ttyUSB0 --speed_deg_s 10
```

---

### 6. `06_demo_forward_kinematics.py`
Forward kinematics solving. Calculate end-effector pose based on current joint angles, display position, rotation matrix, Euler angles, quaternion and other representation forms.

**Parameters:**
- `--port`: Serial port (optional)
- `--version`: Robot version, default `v5_6`
- `--variant`: Robot variant, optional `gripper_50mm`, `gripper_100mm`, `leader_ur`, `leader`, `vertical_50mm`, default `gripper_50mm`
- `--model_format`: Model format, optional `urdf` or `mjcf`, default `urdf`
- `--base_link`: Base link name, default `base_link`
- `--end_link`: End-effector link name, default `tool0`

**Features:**
- Uses RoboCore library robot model
- Displays robot model information and kinematic chain
- Returns and displays: position, rotation matrix, Euler angles (radians/degrees), quaternion, homogeneous transformation matrix
- Note: Quaternions q and -q represent the same rotation

**Usage:**
```bash
python 06_demo_forward_kinematics.py --port /dev/ttyUSB0
```

---

### 7. `07_demo_inverse_kinematics.py`
Demonstrate inverse kinematics solving: Calculate and optionally execute joint angles based on given end-effector target pose. Supports multiple IK solving methods and multi-start optimization.

**Parameters:**
- `--port`: Serial port (optional)
- `--speed_deg_s`: Joint motion speed (degrees/second), default 10, range 5-400
- `--gripper_type`: Gripper type, default `50mm`
- `--base_link`: Base link name, default `base_link`
- `--end_link`: End-effector link name, default `tool0`
- `--end-pose`: Target pose (7 floats: px py pz qx qy qz qw), default value is preset
- `--method`: IK method, optional `dls` (damped least squares), `pinv` (pseudo-inverse), `transpose` (Jacobian transpose), default `dls`
- `--max-iters`: Maximum iterations, default 500
- `--pos-tol`: Position tolerance (meters), default 1e-3
- `--ori-tol`: Orientation tolerance (radians), default 1e-3
- `--num-inits`: Number of initial guesses, default 10
- `--init-strategy`: Initial guess strategy, optional `zero`, `random`, `sobol`, `latin`, `center`, `uniform`, `current`, default `current`
- `--init-scale`: Joint limit scale factor (0.0 to 1.0), default 1.0
- `--seed`: Random seed (optional)
- `--backend`: Computation backend, optional `cpp`, `numpy`, or `torch`, default `cpp`
- `--execute`: Execute movement to solved position
- `--force-execute`: Force execute movement, even if solving fails

**Features:**
- Displays detailed solving results (success/failure, iteration count, position error, orientation error)
- If movement is executed, automatically returns to initial position
- Supports multi-start optimization to improve success rate

**Usage:**
```bash
# Only calculate inverse solution, do not execute motion
python 07_demo_inverse_kinematics.py

# Calculate inverse solution and control robot arm to move to target pose
python 07_demo_inverse_kinematics.py --execute --speed_deg_s 10

# Use multi-start optimization to improve success rate
python 07_demo_inverse_kinematics.py --execute --num-inits 10
```

---

### 8. `08_demo_drag_teaching.py`
Manual mode records key waypoints and confirms arrival at each point. Auto mode records continuously, replays recorded timing and verifies its start and end. Replay-only loads existing motions without rewriting the original files.

**Parameters:**
- `--port`: Serial port (optional)
- `--speed_deg_s`: Joint motion speed (degrees/second), default 15, range 10-80
- `--mode`: Drag teaching mode, optional `manual` (key waypoints), `auto` (continuous sampling), or `replay_only` (replay only); omitted means interactive selection
- `--sample_hz`: Automatic mode sampling frequency, default 200.0 Hz
- `--save-motion`: Motion name (recording mode: new motion name; replay mode: existing motion name); omitted means interactive input
- `--list-motions`: List all available motions and exit

**Features:**
- Disable torque to enter teaching mode
- Manually drag robot arm to record trajectory
- Supports manual mode (record key points) and automatic mode (continuous sampling)
- Replay stops sending targets when the start, any command or arrival check fails; completion is reported only after confirmation
- Only confirmed ADF arms execute gripper targets. Non-ADF handle readings remain in recorded files, but playback executes only six joints
- Existing speeds, tolerances and timeouts are retained. Old auto files use valid recorded relative times, or a valid sample_hz saved in the file with an explicit notice. If timing cannot be recovered, playback is rejected before motion

Demos 09/10 retain asynchronous timed streaming between their endpoints. A failure stops further targets; only after all sends succeed is the endpoint checked read-only. Stopping sends does not confirm that the robot has stopped or disabled output. Torque examples and recording helpers check request-send results without claiming independent hardware-state verification.

**Usage:**
```bash
# List all available motions
python 08_demo_drag_teaching.py --list-motions

# Automatic mode record trajectory named "my_demo"
python 08_demo_drag_teaching.py --mode auto --save-motion my_demo

# Manual mode record key point trajectory
python 08_demo_drag_teaching.py --mode manual --save-motion key_points

# Replay existing trajectory "my_demo"
python 08_demo_drag_teaching.py --mode replay_only --save-motion my_demo
```

---

### 9. `09_demo_joint_traj.py`

Generate joint waypoints, plan a trajectory and execute after preview and confirmation.

**Parameters:**
- `--port`: Serial port; auto-detect when omitted; default `not specified`
- `--gripper_type`: Gripper model; default `50mm`
- `--base_link`: Base link; default `base_link`
- `--end_link`: End link; default `tool0`
- `--planner`: Planner: b_spline or multi_segment; default `b_spline`
- `--duration`: Trajectory duration in seconds; B-Spline in demo 09; default `10.0`
- `--duration-per-segment`: Multi-Segment duration per segment in seconds; default `1.0`
- `--num-points`: Trajectory samples; B-Spline in demo 09; default `500`
- `--num-points-per-segment`: Multi-Segment samples per segment; default `100`
- `--bspline-degree`: Spline degree: 3 or 5; default `5`
- `--segment-method`: Segment method: cubic or quintic; default `quintic`
- `--num-waypoints`: Number of generated waypoints; default `6`
- `--joint-scale`: Joint sampling scale; default `0.6`
- `--use-current-joints`: Use current joints as the first waypoint
- `--seed`: Random seed; default `666`
- `--execute`: Execute without waiting for the Enter confirmation
- `--speed-deg-s`: Execution speed in degrees/second; default `100`
- `--timeout`: Operation wait limit in seconds; default `10.0`
- `--backend`: Compute backend: cpp, numpy or torch; default `cpp`
- `--device`: Compute device; default `cpu`
- `--plot`: Disable plotting; plots are enabled by default

**Features:**
- Supports B-Spline and Multi-Segment planning.
- Plots joint trajectories; `--execute` skips only the Enter confirmation.

**Usage:**
```bash
python 09_demo_joint_traj.py
python 09_demo_joint_traj.py --planner multi_segment --duration-per-segment 2
```

---

### 10. `10_demo_cartesian_traj.py`

Generate Cartesian waypoints, plan a spline and solve inverse kinematics along the path.

**Parameters:**
- `--port`: Serial port; auto-detect when omitted; default `not specified`
- `--gripper_type`: Gripper model; default `50mm`
- `--base_link`: Base link; default `base_link`
- `--end_link`: End link; default `tool0`
- `--num-waypoints`: Number of generated waypoints; default `2`
- `--workspace-scale`: Workspace sampling scale; default `0.6`
- `--duration`: Trajectory duration in seconds; B-Spline in demo 09; default `5.0`
- `--num-points`: Trajectory samples; B-Spline in demo 09; default `500`
- `--method`: IK method: dls, pinv or transpose; default `dls`
- `--max-iters`: Maximum IK iterations; default `100`
- `--pos-tol`: IK position tolerance in metres; default `0.01`
- `--ori-tol`: IK orientation tolerance in radians; default `0.01`
- `--init-scale`: IK initial-guess scale; default `0.6`
- `--num-inits`: Number of IK initial guesses; default `2`
- `--init-strategy`: Initial-guess strategy: zero, random, sobol, latin, center, uniform or current; default `current`
- `--seed`: Random seed; default `666`
- `--execute`: Execute without waiting for the Enter confirmation
- `--speed-deg-s`: Execution speed in degrees/second; default `30`
- `--timeout`: Operation wait limit in seconds; default `10.0`
- `--backend`: Compute backend: cpp, numpy or torch; default `cpp`
- `--device`: Compute device; default `cpu`
- `--plot`: Disable plotting; plots are enabled by default

**Features:**
- Supports configurable waypoint sampling and batch inverse kinematics.
- Preview the trajectory before confirming execution; `--execute` skips the Enter confirmation.

**Usage:**
```bash
python 10_demo_cartesian_traj.py
python 10_demo_cartesian_traj.py --duration 8 --num-points 100
```

---

### 11. `11_benchmark_read_joints.py`

**Joint Reading Performance Benchmark**

Measure ordinary API queries and valid joint-frame updates over the same interval.

**Parameters:**
- `--port`: Serial port (optional)
- `--gripper_type`: Unspecified by default; uses the saved gripper type or 50mm fallback
- `--duration`: Test duration in seconds, default 5.0; must be finite and positive
- `--fast`: Set SDK reader sleep to 1 ms; if already 1 ms, no further reduction occurs

**Features:**
- API Read Frequency counts completed `get_robot_state("joint")` calls, including the query and response wait; it is not a pure memory-read benchmark.
- Data Update Frequency uses valid 06/00 frame-count differences. Identical angles count as new frames, and initialization samples are excluded.
- Reports angle-change count, last joint-frame age in host monotonic time, reader status and serial-statistic differences.
- Distinguishes no valid frames, only non-joint frames, stopped readers and query errors. Host frame age above 1 second is a diagnostic warning, not a control threshold.
- Uses one connection and existing read APIs; it does not switch modes, change torque, send motion targets or apply calibration limits.

**Usage:**
```bash
# Basic test (5 seconds)
python 11_benchmark_read_joints.py

# Set SDK reader sleep explicitly; this does not set the device reporting rate
python 11_benchmark_read_joints.py --fast --duration 10
```

**Interpretation:**
A stationary arm can have a nonzero update rate and zero angle changes. Rates are host observations affected by query mode, serial transfer and scheduling; no fixed 40 Hz expectation is imposed. Frames Dropped counts rejected frame candidates, not actual device packet loss.

---

### 12. `12_utmostFPS.py`
**Maximum FPS Test**

Tests the maximum send and receive frame rate for serial communication.

**Parameters:**
- `--port`: Serial port (required, e.g., /dev/ttyUSB0 for Linux, COM3 for Windows, /dev/cu.* for macOS)
- `--baudrate`: Baud rate, default 1000000
- `--timeout`: Serial read timeout (seconds), default 0.015
- `--test-timeout`: Test duration (seconds), default 300.0

**Features:**
- Tests the extreme performance of serial communication
- Displays send frame rate, receive frame rate, and sync rate
- Suitable for performance optimization and hardware testing

**Usage:**
```bash
# Linux/Ubuntu
python 12_utmostFPS.py --port /dev/ttyACM0

# Windows
python 12_utmostFPS.py --port COM3

# macOS
python 12_utmostFPS.py --port /dev/cu.wchusbserial5B140413941

# Custom settings
python 12_utmostFPS.py --port /dev/ttyUSB0 --baudrate 2000000 --test-timeout 60
```

---

### 13. `13_demo_gravity_compensation.py`

Use the GUI to control and observe board-side gravity compensation.

**Parameters:**
- `--port`: Serial port; auto-detect when omitted; default `not specified`
- `--debug`: Show detailed diagnostics
- `--dry-run`: Print configuration without connecting or opening a window
- `--observe`: Read-only feedback; closing does not change device output
- `--preview`: Simulated window without hardware
- `--interval`: Feedback interval in seconds; default `0.05`
- `--peak-currents`: Six peak values in A; zero-peak axes cannot be adjusted; default `[0.0, 5.8, 3.0, 0.8, 0.8, 0.0]`
- `--torque-gains`: Six display-only estimates in N·m/A; uncalibrated; default `[2.0398, 2.0398, 2.0398, 2.0398, 2.0398, 2.0398]`
- `--profile-id`: Board gravity profile; default `3`
- `--get-mount`: Read active and saved mounting configuration, then exit
- `--set-mount`: Save current or flipped180 after confirmation; takes effect after restart
- `--output`: New JSON recording path; defaults to a timestamped file under `outputs/gravity/`
- `--csv`: New CSV path for original current in A; defaults to the JSON path with a `.csv` suffix

**Features:**
- Uses a firmware model selected by product and mounting configuration.
- Requires firmware 6.1.9 or 6.2.0 with the required interfaces.
- Confirm support before stopping active output.

**Usage:**
```bash
python 13_demo_gravity_compensation.py
python 13_demo_gravity_compensation.py --observe
```

[GUI guide (Chinese)](hls-current-demo-guide.md)

---

### 14. `14_demo_current_control.py`

Control six DIRECT current targets using the GUI sliders.

**Parameters:**
- `--port`: Serial port; auto-detect when omitted; default `not specified`
- `--debug`: Show detailed diagnostics
- `--dry-run`: Print configuration without connecting or opening a window
- `--observe`: Read-only feedback; closing does not change device output
- `--preview`: Simulated window without hardware
- `--interval`: Feedback interval in seconds; default `0.05`
- `--peak-currents`: Six peak values in A; zero-peak axes cannot be adjusted; default `[0.0, 5.8, 3.0, 0.8, 0.8, 0.0]`
- `--torque-gains`: Six display-only estimates in N·m/A; uncalibrated; default `[2.0398, 2.0398, 2.0398, 2.0398, 2.0398, 2.0398]`
- `--output`: New JSON recording path; defaults to a timestamped file under `outputs/current/`
- `--csv`: New CSV path for original current in A; defaults to the JSON path with a `.csv` suffix

**Features:**
- Starts with six zero-current targets after explicit confirmation.
- A zero-current target does not hold the arm or disable torque.
- Requires firmware 6.1.9 or 6.2.0 with the required interfaces.

**Usage:**
```bash
python 14_demo_current_control.py
python 14_demo_current_control.py --dry-run
```

[GUI guide (Chinese)](hls-current-demo-guide.md)

---

### 16. `16_demo_fault_recovery.py`

Request J1 fault-isolation recovery, or read its current state.

**Parameters:**
- `--port`: Serial port; auto-detect when omitted; default `not specified`
- `--status`: Read-only status; do not send an operation request
- `--timeout`: Operation wait limit in seconds; default `3.0`
- `--debug`: Show detailed diagnostics

**Features:**
- Requires firmware supporting J1 isolation recovery and v3 feedback.
- Sends a clear request by default; `--status` is read-only.
- Reports no_fault, cleared, fault_present or recovery_failed with a reason and request ID.
- Recovery may re-enable previously enabled joints; position mode holds the current pose.
- A timeout does not automatically repeat the clear request.

**Usage:**
```bash
python 16_demo_fault_recovery.py --status
python 16_demo_fault_recovery.py
```

---

### 17. `17_demo_ur_mount.py`

V-product recognition and fixed alternate geometry require firmware >=6.2.1 and the updated SDK. Existing U/ADLU devices retain their previous interface requirements.

For V products with a handshake version below 6.2.1 or an unconfirmed version, the SDK retains diagnostic queries, torque-off, current/gravity stop, and return to POSITION. Targets, output enable, gravity/teleop start, profile selection, mount saves, permanent zero calibration, and fault-isolation recovery are blocked. Queries still require device support; their responses do not override the version requirement, and control commands are never automatically replayed.

UR teaching-arm mounting configuration: query by default; save only with an explicit argument.

- `current`: standard UR; `flipped180`: alternate UR, with the wrist rotated 180 degrees around the J3-to-J4 line.
- Displays active and Flash-saved configurations separately. Pending U/ADLU changes require restart; V configurations are fixed independently of old Flash flags.
- ADUT/ADLU force variants retain both mount options and can save once after manual confirmation in disabled POSITION, with six-axis capability ready and no fault; readback verifies the result, effective after restart.
- ADVS/ADVX/ADVT fix the alternate UR configuration through the V identity. Real Flash fields are displayed, but old flags do not cause a restart notice. Only ADVT may save flipped180; saving current is not supported.
- ADUS/ADUX and ADVS/ADVX cannot save. HLS supports read-only queries; unsupported devices report failure rather than inventing a result. New V products require matching firmware and SDK support.
- Non-UR and unknown identities send no mounting request. The tool does not move, calibrate, change mode, disable outputs, or restart the arm.
- Leave `--port` empty for discovery. `--dry-run` previews without connecting. `--output` selects a new JSON report; the default is under `outputs/mount/`.

```bash
python 17_demo_ur_mount.py
python 17_demo_ur_mount.py --port COM154
python 17_demo_ur_mount.py --set-mount flipped180
python 17_demo_ur_mount.py --set-mount current
python 17_demo_ur_mount.py --set-mount flipped180 --dry-run
```

Support the arm, stop compensation, and confirm disabled POSITION before saving. Restart for the saved configuration to take effect. Failed or timed-out saves are never retried automatically. Demo 13 retains its existing `--get-mount` / `--set-mount` options.

---

## ⚙️ Common Parameter Adjustment Scenarios

### Motion Control Parameter Adjustment:

- **Speed**: demo 05 uses `--speed_deg_s`; demos 09/10 use `--speed-deg-s`.
- **Trajectory density**: adjust `--num-points`, or `--num-points-per-segment` for demo 09 Multi-Segment planning.
- **Trajectory duration**: adjust `--duration`, or `--duration-per-segment` for demo 09 Multi-Segment planning.

### IK Solver Parameter Adjustment:

- **Multiple starts**: adjust `--num-inits` and `--init-strategy` where supported.
- **Accuracy**: adjust `--pos-tol`, `--ori-tol` and `--max-iters`.
- **Method**: choose dls, pinv or transpose with `--method`.

### Drag Teaching Parameter Adjustment:

- **Sampling**: `--sample_hz` defaults to 200.0 Hz in demo 08.
- **Mode**: manual records key points; auto samples continuously; replay_only plays a saved motion.

### 18. `18_demo_grip_config.py`

Queries grip Flash preferences by default; explicit options request a confirmed single save. This is a new use of number 18, not a restored current experiment.

```bash
python examples/18_demo_grip_config.py --port COM120
python examples/18_demo_grip_config.py --port COM120 --right-button lock
python examples/18_demo_grip_config.py --port COM120 --right-button gravity --remote-force on
```

Unspecified preferences retain their current values. Saving requires both buttons off, disabled POSITION, and an idle controller; the tool never stops or restores output automatically. Both preferences default on, with right-button gravity muting remote force. Position locking takes priority over remote force, and the two forces are not summed. A confirmed save takes effect immediately without a restart. Older firmware lacking the interface reports failure. Query, save, and readback share one connection; saves are never retried. Records go to outputs/grip/. Use --dry-run without connecting, or --output for a new JSON file.
