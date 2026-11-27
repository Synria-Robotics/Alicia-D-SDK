# 安装指南

本指南将引导您完成 Alicia D SDK 的安装与运行环境配置。

---

##  环境要求

- Python 3.11，适用于 x86-64 Windows 或 Ubuntu 22.04 及以上版本
- 支持串口的计算机（USB 转串口芯片已集成在机械臂）

---

##  安装步骤

### 方法一：使用 Conda 从源码安装（推荐）

安装 Conda 或 Miniforge，并下载或克隆 `v6.1.9_Edev` 分支源码。

```bash
# 1. 克隆项目
git clone --branch v6.1.9_Edev https://github.com/Synria-Robotics/Alicia-D-SDK.git
cd Alicia-D-SDK

# 2. 创建并激活 Python 3.11 环境
conda env create -f environment.yml
conda activate Adsdk_ur
```

### 方法二：在已有环境中从源码安装

若已有依赖齐全的 Python 3.11 环境，在源码根目录运行：

```bash
python -m pip install -e .
```

本分支源码版本为 `6.1.9rc1`，尚未重新打包或发布新wheel。PyPI及现有wheel可能是旧版本，请从本分支源码安装以使用这些修改。

---

##  快速开始

### 基本使用示例

```python
from alicia_d_sdk import create_robot

robot = create_robot()
try:
    print(robot.get_robot_state("version"))
finally:
    robot.disconnect()
```

### 手动指定串口

如果自动连接失败，可手动指定串口：

```python
# Linux
robot = create_robot(port="/dev/ttyACM0")

# Windows
robot = create_robot(port="COM3")
```

---

##  连接硬件

- 将机械臂通过 USB 连接到计算机
- 确保电源打开
- 系统应自动识别串口设备，如：
  - Linux: `/dev/ttyACM0`, `/dev/ttyACM1` ...
  - Windows: `COM3`, `COM4` ...

---

##  示例验证

确认 SDK 报告 `6.1.9rc1`，模块路径指向当前源码目录。

```bash
python -c "import alicia_d_sdk; print(alicia_d_sdk.__version__); print(alicia_d_sdk.__file__)"
```

执行以下命令测试连接和读取状态：
```bash
cd examples
python 00_demo_read_version.py   # 读取固件版本
python 03_demo_read_state.py     # 读取机械臂状态
```

若连接成功，终端将输出固件版本、当前关节角度、末端位姿与夹爪状态。

---

## ⚠️ 故障排查

### 找不到串口/连接失败
- 检查 USB 线与电源
- Linux 用户需确保在 `dialout` 用户组中：
  ```bash
  sudo usermod -a -G dialout $USER
  # 然后重新登录
  ```
- 运行 `00_demo_read_version.py` 检测固件版本

### 权限错误 (Permission denied)
- Linux 用户请检查串口所属用户组及账户权限。
- 检查串口是否被其他程序占用

### 固件版本检测失败
- 多次运行 `00_demo_read_version.py`
- 检查串口连接是否稳定

---

## 📦 依赖包说明

从源码安装时自动安装以下主要依赖：
- `pyserial`: 串口通信
- `numpy`: 数值计算
- `scipy`: 科学计算
- `matplotlib`: 绘图
- `pycrc`: CRC校验
- `synria-robocore`: 运动学和轨迹规划库
- `synriard`: 机器人描述文件

说明：`synria-robocore 2.5.0rc4` 默认支持 `cpp`、`numpy`、`torch` 三种后端，Alicia-D SDK 默认选择 `cpp`。

---

安装成功后，即可通过 `SynriaRobotAPI` 接口控制机械臂完成各种动作。
