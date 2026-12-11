# API 参考文档

本节介绍 Alicia-D SDK 的核心类与方法接口。

---

##  初始化接口：`create_robot`

```python
from alicia_d_sdk import create_robot

robot = create_robot(
    port="",                    # 串口（留空自动查找）
    gripper_type=None,          # 夹爪类型（"50mm" 或 "100mm"），None 时从缓存文件读取或默认 "50mm"
    debug_mode=False,           # 调试模式
    auto_connect=True,          # 自动连接
    base_link="base_link",      # 基座链路名称
    end_link="tool0",           # 末端执行器链路名称
    backend=None,               # 计算后端，'cpp'、'numpy' 或 'torch'（默认: None，使用 'cpp'）
    device="cpu"                # torch 后端设备，'cpu' 或 'cuda'（默认: 'cpu'，对 'cpp' / 'numpy' 忽略）
)
```

---

##  控制接口：`alicia_d_sdk.api.synria_robot_api.SynriaRobotAPI`

```python
from alicia_d_sdk import create_robot

robot = create_robot()
```

### 主要方法一览：

#### 连接管理：
- `connect()`  
  连接机械臂并检测固件版本

- `disconnect()`  
  断开机械臂连接并停止更新线程

- `is_connected()`  
  检查机械臂是否连接

#### 机械臂角色（新增只读接口）：

- `get_robot_role(timeout=1.0) -> Dict`

  同时返回`declared_role`（序列号声明）和`confirmed_role`（固件启动链路核验）；值为`leader`示教臂、`follower`操作臂或`unknown`未确认。相同方法也可在`robot.servo_driver`调用。

  `query_status`为`ok`才表示收到有效匹配响应；`confirmation_reason`分别说明`matched`、`not_initialized`、`unknown_product`、`topology_mismatch`或`unsupported_product`。查询成功但角色为`unknown`不等于通信失败。`expected_servo_mask`／`startup_servo_mask`表示产品预期与启动实际ID位图，不是实时在线状态。

  功能用于更新后的>=6.2.0固件；低版本显式调用返回`version_unsupported`且不发新命令，00号低版本仍走原流程。身份未确认、读取线程未停、超时、坏帧与串口异常分别返回`identity_unconfirmed`、`reader_busy`、`timeout`、`protocol_error`、`transport_error`；不把声明角色填成实际确认。超时必须为有限正数，否则抛`ValueError`。

  新接口只查询，不重新探测舵机，不修改模式、出力、目标、角色或旧`robot_type`缓存。它会独占查询接收并暂停／恢复原后台读取；调用者应在明确的查询阶段使用，不加入高频控制循环。连接与普通发送不会自动调用它。

```python
roles = robot.get_robot_role()
print(roles['declared_role'], roles['confirmed_role'], roles['query_status'])
```

#### 运动控制：
- `set_home(speed_deg_s=10, gripper_speed_deg_s=483.4)`  
  移动机械臂到初始位置。仅已确认的ADF操作臂同时请求夹爪张开到1000；非ADF不生成夹爪目标，使用已有身份快照，不新增查询。
  
  **参数：**
  - `speed_deg_s`: 关节运动速度（度/秒），可以是 int/float（所有关节相同）或 list/array（每个关节不同速度），默认 10
  - `gripper_speed_deg_s`: 夹爪运动速度（度/秒），如果为 None，使用默认 5500 ticks/s (≈483.4 deg/s)，默认 483.4

  **返回值：** `None`，不作为到位布尔值使用。

- `set_robot_state(target_joints=None, gripper_value=None, joint_format='rad', speed_deg_s=10, gripper_speed_deg_s=483.4, tolerance=0.1, timeout=10.0, wait_for_completion=True)`  
  统一的关节和夹爪目标设置接口，支持同时设置关节角度和夹爪位置
  
  **参数：**
  - `target_joints`: 可选的目标关节角度列表（弧度或度数）。如果为 None，保持当前角度
  - `gripper_value`: 可选的夹爪值（0-1000，0为完全闭合，1000为完全张开）。如果为 None，保持当前值
  - `joint_format`: 关节角度单位格式，'rad'（弧度）或 'deg'（度数），默认 'rad'
  - `speed_deg_s`: 关节运动速度（度/秒），可以是 int/float（所有关节相同）或 list/array（每个关节不同速度，范围 4.39-439.45 deg/s），默认 10
  - `gripper_speed_deg_s`: 夹爪运动速度（度/秒），如果为 None，使用默认 5500 ticks/s (≈483.4 deg/s)，默认 483.4
  - `tolerance`: 关节目标容差（弧度），默认 0.1
  - `timeout`: 最大等待时间（秒），默认 10.0
  - `wait_for_completion`: 如果为 True，等待到达目标位置，默认 True
  
  **返回值：** 布尔值。`wait_for_completion=False`仍只表示发送结果，允许未到位时连续更新目标，不增加到位查询、等待或重发。开启等待时要求完整有效的六轴反馈；夹爪目标存在但最终无法取得反馈时返回False。原先误报成功的等待调用现在会返回False，调用者须检查结果；签名、默认容差、超时和帧格式保持不变。

- `set_pose(target_pose, backend=None, method='dls', pos_tol=1e-3, ori_tol=1e-3, max_iters=500, num_initial_guesses=10, initial_guess_strategy='current', initial_guess_scale=1.0, random_seed=None, speed_deg_s=10, gripper_speed_deg_s=483.4, execute=True, force_execute=False)`  
  使用逆运动学移动末端执行器到目标位姿
  
  **参数：**
  - `target_pose`: 目标位姿，格式为 [x, y, z, qx, qy, qz, qw]（位置 + 四元数）
  - `backend`: 计算后端，'cpp'、'numpy' 或 'torch'（默认: None，使用初始化时设置的后端；SDK 默认是 'cpp'）
  - `method`: IK 求解方法，'dls'（阻尼最小二乘）、'pinv'（伪逆）或 'transpose'（转置），默认 'dls'
  - `pos_tol`: 位置容差（米），默认 1e-3
  - `ori_tol`: 姿态容差（弧度），默认 1e-3
  - `max_iters`: 最大迭代次数，默认 500
  - `num_initial_guesses`: 初始猜测数量（多起点），默认 10
  - `initial_guess_strategy`: 初始猜测策略，'zero', 'random', 'sobol', 'latin', 'center', 'uniform', 'current'（默认: 'current'，使用当前关节角度）
  - `initial_guess_scale`: 初始猜测缩放因子（0.0 到 1.0），默认 1.0
  - `random_seed`: 随机种子，用于可重复性，默认 None
  - `speed_deg_s`: 关节运动速度（度/秒），可以是 int/float（所有关节相同）或 list/array（每个关节不同速度），默认 10
  - `gripper_speed_deg_s`: 夹爪运动速度（度/秒），如果为 None，使用默认 5500 ticks/s (≈483.4 deg/s)，默认 483.4
  - `execute`: 如果为 True 且 IK 成功，执行运动，默认 True
  - `force_execute`: 如果为 True，即使 IK 失败也强制执行（需要 q 可用），默认 False
  
  **返回值：** 包含 success, q, iters, pos_err, ori_err, message, motion_executed, computation_time 的字典

#### 轨迹规划：
- `plan_joint_trajectory(waypoints, planner_type='b_spline', duration=None, num_points=800, bspline_degree=5, segment_method='quintic', duration_per_segment=None, num_points_per_segment=100, gripper_waypoints=None)`  
  规划关节空间轨迹，支持 B-Spline 和多段轨迹规划器
  
  **参数：**
  - `waypoints`: 关节路径点数组 [n_waypoints, n_dof]（弧度）
  - `planner_type`: 规划器类型，'b_spline' 或 'multi_segment'，默认 'b_spline'
  - `duration`: 轨迹总时长（秒）（B-Spline 使用）
  - `num_points`: 轨迹点数（B-Spline 使用），默认 800
  - `bspline_degree`: B-Spline 阶数，3（三次）或 5（五次），默认 5
  - `segment_method`: 多段方法，'cubic' 或 'quintic'，默认 'quintic'
  - `duration_per_segment`: 每段时长（秒）（Multi-Segment 使用）
  - `num_points_per_segment`: 每段点数（Multi-Segment 使用），默认 100
  - `gripper_waypoints`: 可选的夹爪值数组 [n_waypoints]（0-1000）
  
  **返回值：** 包含 't', 'q', 'qd', 'qdd' 和可选 'gripper' 的字典

- `plan_cartesian_trajectory(waypoints, duration=None, num_points=100, backend=None)`  
  规划笛卡尔空间样条轨迹
  
  **参数：**
  - `waypoints`: 路径点数组 [n_waypoints, 4, 4]（变换矩阵）或 [n_waypoints, 3]（仅位置）
  - `duration`: 轨迹总时长（秒），可选，如果为 None 则自动估算
  - `num_points`: 轨迹点数，默认 100
  - `backend`: 计算后端，'cpp'、'numpy' 或 'torch'（默认: None，使用初始化时设置的后端；SDK 默认是 'cpp'）
  
  **返回值：** 包含 't', 'poses', 'positions', 'orientations', 'velocities', 'accelerations' 的字典

- `solve_ik_for_trajectory(target_poses, q_init=None, method='dls', max_iters=100, pos_tol=1e-2, ori_tol=1e-2, num_initial_guesses=5, initial_guess_strategy='random', initial_guess_scale=0.6, random_seed=None, backend=None, use_previous_solution=True)`  
  为一系列笛卡尔位姿批量求解逆运动学
  
  **参数：**
  - `target_poses`: 目标位姿数组 [n_poses, 4, 4]（变换矩阵）
  - `q_init`: 初始关节配置（如果为 None，使用当前关节角度）
  - `method`: IK 求解方法，'dls', 'pinv' 或 'transpose'，默认 'dls'
  - `max_iters`: 每个位姿的最大 IK 迭代次数，默认 100
  - `pos_tol`: 位置容差（米），默认 1e-2
  - `ori_tol`: 姿态容差（弧度），默认 1e-2
  - `num_initial_guesses`: 多起点初始猜测数量，默认 5
  - `initial_guess_strategy`: 初始猜测策略，默认 'random'
  - `initial_guess_scale`: 初始猜测缩放因子（0.0 到 1.0），默认 0.6
  - `random_seed`: 随机种子，默认 None
  - `backend`: 计算后端，'cpp'、'numpy' 或 'torch'（默认: None，使用初始化时设置的后端；SDK 默认是 'cpp'）
  - `use_previous_solution`: 如果为 True，使用前一个解作为初始猜测（确保连续性），默认 True
  
  **返回值：** 包含 'joint_angles', 'ik_results', 'success_rate', 'statistics' 的字典

#### 状态获取：
- `get_robot_state(info_type="joint_gripper", timeout=1.0, cache=True)`  
  统一的机械臂状态获取接口，根据 `info_type` 返回不同类型的数据：
  
  **参数：**
  - `info_type`: 信息类型，可选值：
    - `"joint_gripper"`: 返回 `JointState` 对象（默认），包含：
      - `angles`: 六个关节角度列表（弧度）
      - `gripper`: 夹爪开合度（0-1000，0为完全闭合，1000为完全张开）
      - `timestamp`: 时间戳（秒）
      - `run_status_text`: 运行状态文本（"idle", "locked", "sync", "sync_locked", "overheat", "overheat_protect", "unknown"）
    - `"joint"`: 仅返回关节角度列表 `List[float]`（弧度）
    - `"gripper"`: 仅返回夹爪值 `float`（0-1000）
    - `"version"`: 返回版本信息字典，包含 `serial_number`, `hardware_version`, `firmware_version`
    - `"temperature"`: 返回舵机温度列表 `List[float]`（摄氏度）
    - `"velocity"`: 返回舵机速度列表 `List[float]`（度/秒）
    - `"self_check"`: 返回自检状态字典，包含 `raw_mask`, `bits`, `timestamp`
    - `"gripper_type"`: 返回夹爪类型字符串（如 "50mm" 或 "100mm"），失败时返回 None
  - `timeout`: 最大等待时间（秒），默认 1.0
  - `cache`: 是否使用缓存（仅对 gripper_type 有效），默认 True
  
  **返回值：** 根据 `info_type` 返回相应类型的数据，失败返回 `None`

- `get_pose(backend=None)`  
  获取当前末端执行器位置与姿态，返回字典包含 `transform`, `position`, `rotation`, `euler_xyz`, `quaternion_xyzw`
  
  **参数：**
  - `backend`: 计算后端，'cpp'、'numpy' 或 'torch'（默认: None，使用初始化时设置的后端；SDK 默认是 'cpp'）
  
  **返回值：** 包含位姿信息的字典，失败返回 None

- `print_state(continuous=False, output_format='deg', fps=200.0)`  
  打印当前机械臂信息，可持续打印，支持角度/弧度格式。包含关节角度、夹爪状态、末端位姿、温度、速度等信息
  
  **参数：**
  - `continuous`: 如果为 True，持续打印；如果为 False，仅打印一次，默认 False
  - `output_format`: 角度格式，'deg'（度）或 'rad'（弧度），默认 'deg'
  - `fps`: 连续模式的目标帧率（Hz），默认 200.0

- `get_current_feedback(timeout=1.0, *, version=2)`

  查询六轴实测电流A、位置计数和有效性；固件支持时，version=3还返回故障隔离状态。返回字典或None，使用测量前检查valid和sample_age_ms。

- `get_gravity_compensation_status(timeout=1.0)`

  只读查询重力补偿状态；PENDING结果需继续查询确认，其中raw电流字段不代表实测电流。

#### 夹爪控制：
仅已确认的ADF操作臂具有夹爪。非ADF示教臂的同名反馈字段是被动握把读数，不能作为夹爪执行目标。08／09回放会保留历史文件中的该字段，但非ADF只回放六轴。

- `set_robot_state(gripper_value=...)`  
  通过统一接口控制夹爪，gripper_value 范围 0-1000（0为完全闭合，1000为完全张开）
  
  **示例：**
  ```python
  # 打开夹爪
  robot.set_robot_state(gripper_value=1000)
  
  # 关闭夹爪
  robot.set_robot_state(gripper_value=0)
  
  # 同时设置关节和夹爪
  robot.set_robot_state(target_joints=[0.1, 0.2, 0.3, 0.4, 0.5, 0.6], gripper_value=500)
  ```

#### 系统控制：
- `torque_control(command, timeout=1.0)`  
  启用或关闭扭矩（'on' 或 'off'）
  
  **参数：**
  - `command`: 命令，'on' 或 'off'
  - `timeout`: 最大等待响应时间（秒），默认 1.0
  
  **返回值：** 成功返回 True，失败返回 False

- `zero_calibration()`  
  已弃用的交互式兼容入口；关闭扭矩并人工确认URDF姿态，调零后保持失能。
  按六轴实际型号选择标准协议或HLS事务，不按产品名称猜测。
  标准协议返回发送布尔结果，True不代表永久写入已核验；HLS返回板端确认结果。
  两种路径均只尝试写入一次，不自动恢复力矩或重发。

- `hls_zero_calibration_status(timeout=1.0)` / `hls_zero_calibrate(timeout=30.0)`
  HLS只读状态及永久调零事务，返回包含`completed`、`generation`、`reason`和
  位置有效掩码的字典。必须先显式设置POSITION、关闭扭矩、可靠支撑在URDF零姿态；
  不自动切模式或使能扭矩。详见[HLS永久调零指南](hls-zero-calibration.md)。

- `set_gravity_compensation(enabled, timeout=1.0)`

  请求启停重力补偿，返回状态字典或None；PENDING不表示完成。启停顺序见图形演示指南。

- `clear_fault_isolation(timeout=3.0)`

  发送清除请求，当前无故障时也由固件确认。返回字典包含`status`、`reason`、`request_id`和`confirmed`。

  - `no_fault`：当前无故障。
  - `cleared`：隔离已清除，恢复已确认。
  - `fault_present`：故障仍存在，保持隔离。
  - `recovery_failed`：恢复失败或结果未确认，需结合`confirmed`和原因判断。

  恢复可能重新使能原先出力的关节；位置模式锁定清除时的当前姿态。结果未确认时先只读查询，不自动重发。

  支持隔离的固件可让健康关节继续承托。隔离期间显式OFF会撤销已保存的恢复使能意图；故障、隔离和出力状态应结合判断，故障锁存不代表全臂已经失能。


---

##  硬件层接口：`alicia_d_sdk.hardware.ServoDriver`

提供底层串口通信、数据解析和舵机控制功能。

### 主要方法：

#### 连接管理：
- `connect(*, start_reader=True) -> bool`

  连接已核验的设备，默认启动状态更新线程；由调用者自行管理事务时可使用start_reader=False。

- `disconnect()`  
  断开机械臂硬件连接并停止状态更新线程

新增`get_robot_role(timeout=1.0)`与高层同名方法返回相同角色字典，见上文角色接口。

#### 信息获取：
- `acquire_info(info_type: str, wait: bool = False, timeout: float = 2.0, retry_interval: float = 0.2) -> bool`  
  向机械臂硬件请求信息。支持的 `info_type` 值：
  - `"version"`: 固件版本信息
  - `"joint_gripper"`: 关节角度和夹爪状态
  - `"temperature"`: 舵机温度
  - `"velocity"`: 舵机速度
  - `"self_check"`: 自检状态
  - `"gripper_type"`: 夹爪类型信息
  - `"torque_on"` / `"torque_off"`: 启用/禁用扭矩
  - `"zero_cali"`: 将当前位置设置为零点

#### 控制：
- `set_joint_and_gripper(joint_angles=None, gripper_value=None, speed_deg_s=10, gripper_speed_deg_s=None) -> bool`

  发送普通组合目标。关节角使用弧度，夹爪值为0～1000，速度参数使用度/秒；返回值表示发送结果。

- `set_single_joint_position(joint_id, position, speed=50) -> bool`

  直接发送普通06/04单轴目标并返回发送结果，不附加状态查询、模式/力矩操作或终态等待。此底层入口使用原有整数协议字段，与原生速度API分开。

普通度/秒运动由支持速度修复的固件换算为HLS舵机单位。SDK沿用原有量化：10度/秒发送100计数/秒，在HLS上约8.784度/秒；公开参数单位保持不变。

#### HLS控制与反馈：

以下驱动接口要求固件支持相应功能。

- `set_control_mode(mode, timeout=3.0)`

  整臂position/current物理模式；切换不自动开启扭矩。

- `set_joint_currents(currents_ampere, valid_mask=63, timeout=3.0)`

  六轴DIRECT目标电流A，只更新掩码内轴。各项允许范围为−13.305～13.305 A，实际输出仍受固件限制。

- `stop_current_output(timeout=3.0)`

  平滑停止DIRECT、GRAVITY、TELEOP或HOLD输出，保留物理模式；不等于关闭力矩。

- `select_gravity_profile(profile_id, timeout=3.0)`

  在POSITION失能时选择固件提供的重力模型。支持产品模型的固件使用profile 3按产品和安装构型选参；模型选择本身不启用补偿。

- `select_teleop_source(timeout=3.0)`

  在CURRENT下显式选择TELEOP来源，不自动使能。

- `get_force_status(timeout=1.0)`

  读取模式、能力和最近请求结果。历史result/phase与当前fault分别判断。

- `get_current_feedback(timeout=1.0, *, version=2)`

  读取六轴实测电流、位置及有效性；version=3需要对应固件支持。

- `clear_fault_isolation(timeout=3.0)`

  与高层同名入口返回相同的四种业务状态及原因、请求编号和确认状态。

- `set_gravity_compensation(enabled, timeout=1.0)`

  请求启停重力补偿，沿用06/21兼容接口；PENDING需继续查询。

- `get_gravity_compensation_status(timeout=1.0)`

  只读查询重力补偿状态；raw电流字段不是测量值。

- `get_gravity_model_identity(profile_id=3, timeout=1.0)`

  查询板端实际选用模型的身份及摘要，不加载或替换参数。

- `set_current_hold(positions_rad, velocities_rad_s, kp_ampere_per_rad, kd_ampere_second_per_rad, feedforward_ampere, valid_mask=63, gravity=True, timeout=3.0)`

  设置六轴电流域PD：位置rad、速度rad/s、Kp A/rad、Kd A·s/rad、前馈A。仅使用已确认就绪的轴，接口可用不代表实机承托已验收。

- `get_current_hold_status(timeout=1.0)`

  查询HOLD逐轴就绪原因和状态，当前无已验收的HOLD轴。

写事务即使被固件拒绝也可能返回字典；只有completed=True（result=0且phase=0）确认目标已应用，不表示机械到位。发送失败或超时返回None，不代表板端请求已撤销或输出归零。参数或帧非法抛ValueError，传输异常可能向调用者传播；故障恢复使用上文列出的业务结果。

物理模式、电流来源与力矩开关分别控制。使用实测电流前检查valid和sample_age_ms；电流尚未标定为关节力矩或外力。清理接收缓存不能严格关联迟到响应，采样年龄也不包含主机传输积压。

#### UR安装构型：

V产品（ADVS/ADVX/ADVT）识别与固定异型构型要求固件>=6.2.1及配套SDK；原有07/00角色查询的固件要求仍为>=6.2.0。

SDK依据同次连接握手版本限制V产品：低于6.2.1或版本未确认时，保留诊断查询、显式失能、停止电流／补偿及返回POSITION；禁止位置／电流／HOLD目标、使能、开启补偿／遥操、选择模型、保存构型、永久调零及故障隔离恢复。查询是否可用以实际响应为准。底层发送被拒绝时返回False，电流／补偿事务及构型保存预检抛出ValueError。此检查不增加查询、重试或到位等待；旧U／ADLU及其他产品沿用既有行为。

- `get_ur_wrist_mount(timeout=1.0) -> Dict`

  在已连接的`robot.servo_driver`上显式调用。返回`active_mount`（本次生效）、`saved_mount`（Flash保存）、`raw_saved_flag`及`reboot_required`；先检查`completed`和`result_name`。UR产品中`current`为标准UR，`flipped180`为异型UR。V代码（ADVS/ADVX/ADVT）固定异型；旧U及ADLU继续按Flash标志运行，不探测机械安装。V仍返回真实Flash值，但不因旧标志与实际构型不同而提示重启；若成功响应的实际构型不是异型，则报告不匹配，不伪造成功。

- `set_ur_wrist_mount(mount, timeout=5.0) -> Dict`

  单次永久保存。ADUT／ADLU可保存两种构型，重启后生效；ADVT仅可保存flipped180，实际构型始终由V身份决定，无需为此重启。保存仍需满足板端六轴力控、POSITION失能及就绪条件；ADUS／ADUX、ADVS／ADVX不开放保存。调用者应先核验状态并确认操作，保存后查询回读；超时不自动重发，不代表Flash未改变。V产品需配套支持该代码的固件及SDK。

以上是已有`ServoDriver`方法，高层`SynriaRobotAPI`不新增同名包装。构型事务独占串口，暂停并恢复后台读取且清理接收缓存；适用于显式一次性操作，不放入高频目标发送或状态刷新循环。入口示例：`python examples/17_demo_ur_mount.py`；显式保存加`--set-mount current|flipped180`。设备不支持查询时报告失败。

#### HLS原生位置：

- `get_native_position_capabilities(timeout=1.0, *, trace=None)`

  只读查询原生位置能力及普通速度契约，不改变出力。

- `set_native_joint_positions(positions_raw, speeds_raw, valid_mask=63, timeout=3.0, *, trace=None)`

  使用真实位置计数0～4095（J1不取反）及原生速度0～32767。速度0为停止，1/2在HLS上约为4.392/8.784度/秒。未选中轴不修改，不切模式、使能或改变限流。

完成只表示目标应用，不表示到位。不支持或超时不自动回退、重发；首次使用及更换连接后，先读取板端最近请求编号再分配新编号。

可选trace(direction, frame)回调记录原始帧。发送后回调失败时，SDK仍处理终态或超时并恢复读取器，再抛出current_transaction.TraceRecordingError；异常附command_sent、outgoing和transaction_result，不可据此重发目标。

#### 反馈更新统计：

- `get_joint_update_stats() -> Dict`

  只读取得本地解析统计，不发送查询或改变设备状态。返回字典包含：

  - `frames_received`：成功解析的06/00关节帧累计数，角度相同也递增。
  - `last_received_monotonic_s`：最后发布关节状态时的主机单调时间；未收到有效关节帧时为None。

  初始为0和None；其他类型帧、无效关节载荷及重复读取缓存不递增。原JointState字段与墙钟时间戳不变。主机解析时间不是设备采样时间，也不能证明传输没有积压。

  `serial_comm.get_processing_stats()`保留三个整数字段：frames_processed为校验通过并由接收器返回的累计帧数，frames_dropped为CRC或帧尾失败的候选数，buffer_size为当前缓存字节数。区间测量使用前后快照差值；坏候选数不等于设备实际丢包数。普通噪声、半帧等待和主动清理输入不计为坏帧。

#### 线程管理：
- `start_update_thread()`  
  启动后台线程，持续读取和解析传入的数据帧

- `stop_update_thread()`  
  停止后台状态更新线程

- `is_update_thread_running() -> bool`  
  检查更新线程是否正在运行

### 数据解析器：`alicia_d_sdk.hardware.DataParser`

通过 `servo_driver.data_parser` 访问 `DataParser`，提供解析后的数据：

- `get_info(info_type: str)`  
  统一的解析信息获取方法。根据 `info_type` 返回数据（与 `acquire_info` 相同的值）

- `get_joint_state() -> Optional[JointState]`  
  获取当前关节状态（旧方法，建议使用 `get_info("joint_gripper")`）

- `get_joint_update_stats() -> Dict`

  返回ServoDriver同名入口使用的本地更新统计，不访问串口。

**注意：** 不推荐用户直接使用硬件层。建议通过 `SynriaRobotAPI` 高级接口操作，该接口提供了更简洁、更用户友好的 API。


---

##  RoboCore 集成

SDK 集成了 [RoboCore](https://github.com/Synria-Robotics/RoboCore) 库，提供高性能运动学和轨迹规划功能：

### 运动学功能（来自 robocore.kinematics）：
- `forward_kinematics(robot_model, q, backend='cpp', return_end=True)`
- `inverse_kinematics(robot_model, pose, q_init, backend='cpp', method='dls', ...)`
- `jacobian(robot_model, q, backend='cpp', method='analytic')`

说明：SDK 默认使用 `cpp` backend，也可显式切换为 `numpy` 或 `torch`。

### 轨迹规划功能（来自 robocore.planning）：
- `cubic_polynomial_trajectory(q_start, q_end, duration, num_points)`
- `quintic_polynomial_trajectory(q_start, q_end, duration, num_points)`
- `linear_joint_trajectory(q_start, q_end, duration, num_points)`
- `linear_cartesian_trajectory(robot_model, pose_start, pose_end, duration, ...)`
- `trapezoidal_velocity_profile(distance, max_vel, max_acc)`

---

如需更多细节，请参考源码文档或查看 `logs/` 下日志文件输出。

### 握把个性化配置（06/29）

`get_grip_configuration(timeout=1.0)`只读查询；`set_grip_configuration(right_button_gravity, remote_force, timeout=5.0)`一次保存两项布尔偏好，两者均可在robot及robot.servo_driver上调用。新接口从6.2.1提供，旧固件无有效响应时报告超时，不尝试保存；不修改旧API签名或控制发送流程。

实际力控臂默认两项均开启：右键重力偏好开启时，灯亮启用重力补偿、灯灭退出并返回POSITION失能，远端力偏好即使开启也静默。将右键重力偏好关闭后，右键改为位置锁定，远端力按其自身偏好决定是否许可。位置锁定优先，解锁后仅接受新的远端样本。标准产品只有同步和锁定，不开放保存力控偏好。左键同步不清除本机补偿或锁定；双击、长按不配置功能，主控忽略特殊态。

返回字典包含`completed/result_name`、`force_capable`、`active_flags/saved_flags/effective_flags`、`right_button_function`、`remote_force_allowed/remote_force_muted`及两个原始Flash字。flags的bit0为右键重力、bit1为远端力；许可字段不表示电机已启用。

保存前须关闭两键、停止补偿并保持POSITION失能和空闲。保存成功立即生效、不自动出力；BUSY表示前置不满足，FLASH_ERROR表示保存或核验失败。超时不代表未写入，只查询复核、不重发。V型号仍要求固件>=6.2.1才允许写入；旧版诊断连接仅放行合法06/29只读查询。
