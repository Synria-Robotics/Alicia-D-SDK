# Installation Guide

This guide will walk you through the installation and runtime environment configuration of the Alicia D SDK.

---

## Environment Requirements

- Python 3.11 on x86-64 Windows or Ubuntu 22.04 and later
- Computer with serial port support (USB to serial chip is integrated in the robot arm)

---

## Installation Steps

### Method 1: Install from Source with Conda (Recommended)

Clone the `v6.1.9_Edev` branch, or download and extract its source from GitHub. Run these commands from the source directory after installing Conda or Miniforge.

```bash
# 1. Clone the project
git clone --branch v6.1.9_Edev https://github.com/Synria-Robotics/Alicia-D-SDK.git
cd Alicia-D-SDK

# 2. Create and activate the Python 3.11 environment
conda env create -f environment.yml
conda activate Adsdk_ur
```

### Method 2: Install from Source in an Existing Environment

With the required dependencies already available in a Python 3.11 environment, run the following from the source directory.

```bash
python -m pip install -e .
```

This branch provides SDK source version `6.1.9rc1`. It has not been repackaged or published as a new wheel. PyPI and existing wheels may contain an earlier version; install this branch from source to use these changes.

---

## Quick Start

### Basic Usage Example

```python
from alicia_d_sdk import create_robot

robot = create_robot()
try:
    print(robot.get_robot_state("version"))
finally:
    robot.disconnect()
```

### Manually Specify Serial Port

If auto-connection fails, you can manually specify the serial port:

```python
# Linux
robot = create_robot(port="/dev/ttyACM0")

# Windows
robot = create_robot(port="COM3")
```

---

## Hardware Connection

- Connect the robot arm to the computer via USB
- Ensure power is on
- System should automatically recognize serial port devices, such as:
  - Linux: `/dev/ttyACM0`, `/dev/ttyACM1` ...
  - Windows: `COM3`, `COM4` ...

---

## Example Verification

Confirm that the SDK prints `6.1.9rc1` and a module path inside your source checkout.

```bash
python -c "import alicia_d_sdk; print(alicia_d_sdk.__version__); print(alicia_d_sdk.__file__)"
```

Execute the following commands to test connection and read status:
```bash
cd examples
python 00_demo_read_version.py   # Read firmware version
python 03_demo_read_state.py     # Read robot arm state
```

If connection is successful, the terminal will output firmware version, current joint angles, end-effector pose, and gripper state.

---

## ⚠️ Troubleshooting

### Cannot Find Serial Port/Connection Failed
- Check USB cable and power
- Linux users need to ensure they are in the `dialout` user group:
  ```bash
  sudo usermod -a -G dialout $USER
  # Then log out and log back in
  ```
- Run `00_demo_read_version.py` to detect firmware version

### Permission Error (Permission denied)
- Linux: Ensure user is in dialout group
- Check if serial port is occupied by another program

### Firmware Version Detection Failed
- Run `00_demo_read_version.py` multiple times
- Check if serial port connection is stable

---

## 📦 Dependency Package Description

Main dependencies installed from the source configuration:
- `pyserial`: Serial communication
- `numpy`: Numerical computation
- `scipy`: Scientific computing
- `matplotlib`: Plotting
- `pycrc`: CRC checksum
- `synria-robocore`: Kinematics and trajectory planning library
- `synriard`: Robot description files

Note: the pinned `synria-robocore 2.5.0rc4` supports `cpp`, `numpy`, and `torch` backends, and Alicia-D SDK now defaults to `cpp`.

---

After successful installation, you can control the robot arm to perform various actions through the `SynriaRobotAPI` interface.
