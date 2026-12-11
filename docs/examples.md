# 例程代码说明

`examples/` 目录包含了多个演示脚本，用于展示如何使用 Alicia-D SDK 控制机械臂。

---

以下命令均在 `examples/` 目录运行，请先执行 `cd examples`。

## 📁 文件结构

```
examples/
├── 00_demo_read_version.py              # 读取版本号
├── 01_torque_switch.py                  # 扭矩控制
├── 02_demo_set_new_zero.py              # 设置新零点
├── 03_demo_read_state.py                # 读取状态
├── 04_demo_move_gripper.py              # 夹爪控制
├── 05_demo_move_joint.py                # 关节空间运动
├── 06_demo_forward_kinematics.py        # 正向运动学
├── 07_demo_inverse_kinematics.py        # 逆向运动学
├── 08_demo_drag_teaching.py             # 拖动示教
├── 09_demo_joint_traj.py                # 关节空间轨迹规划
├── 10_demo_cartesian_traj.py            # 笛卡尔空间轨迹规划
├── 11_benchmark_read_joints.py          # 关节读取性能测试
├── 12_utmostFPS.py                      # 最大帧率测试
├── 13_demo_gravity_compensation.py      # 重力补偿
├── 14_demo_current_control.py           # 电流控制
├── 16_demo_fault_recovery.py            # J1故障恢复
├── 17_demo_ur_mount.py                  # UR构型查询与保存
└── 18_demo_grip_config.py               # Grip preferences / 握把Flash配置
```

## 📜 例程列表

### 0. `00_demo_read_version.py`
**读取机械臂固件版本号**
- 在使用前务必先运行此脚本检测固件版本
- 使用 `get_robot_state("version")` 获取版本信息
- 固件>=6.2.0时直接调用新增`get_robot_role()`，显示产品声明角色与固件启动核验角色；未确认时显示查询状态或原因
- 低版本保留原行为，不发送新角色查询；角色与力控能力、夹爪能力分别判断
- 使用 `get_robot_state("gripper_type")` 获取夹爪类型
- 如果显示超时或没有版本号输出，可能需要调整波特率

**使用方式：**
```bash
python 00_demo_read_version.py
```

---

### 1. `01_torque_switch.py`
切换机械臂所有关节的力矩状态（上电/掉电）。关闭力矩后可以自由拖动机械臂。

**参数说明：**
- `--port`: 串口端口（可选）

**功能说明：**
- 先关力矩后开力矩
- 关闭扭矩后机械臂可以手动拖动
- 示教完成后重新开启扭矩

**注意事项：**
- 关闭扭矩前请手动托住机械臂以免其突然掉落
- 示教完成后务必重新开启扭矩

**使用方式：**
```bash
python 01_torque_switch.py
```

---

### 2. `02_demo_set_new_zero.py`

识别设备后，为标准或力控舵机设置永久零点。

**参数说明：**
- `--port`: 串口端口，留空自动发现，默认 `未指定`
- `--debug`: 显示详细诊断
- `--status`: 只读查询，不发送操作请求
- `--read-timeout`: 只读查询超时，单位秒，默认 `1.0`
- `--timeout`: 操作等待上限，单位秒，默认 `30.0`
- `--output`: 新JSON记录路径，已有文件不覆盖，默认 `未指定`

**功能说明：**
- 先核对控制板版本和六轴型号，再选择调零路径。
- 托稳失能、摆好机械零姿态分两次确认，永久写入只尝试一次。
- 完成、取消和异常退出均不自动恢复力矩。

**使用方式：**
```bash
python 02_demo_set_new_zero.py --status
python 02_demo_set_new_zero.py
```

详细步骤见[调零指南](hls-zero-calibration.md)。

---

### 3. `03_demo_read_state.py`
持续读取并打印机械臂的关节角度、末端姿态和夹爪状态。支持单次或持续打印模式。

**参数说明：**
- `--port`: 串口端口（可选）
- `--gripper_type`: 夹爪型号，默认 `50mm`
- `--format`: 角度显示格式，可选 `rad`（弧度）或 `deg`（角度），默认 `deg`
- `--single`: 单次打印状态，默认持续打印
- `--fps`: 持续模式的帧率（Hz），默认 `30.0`

**使用场景：**
- 调试和故障排查
- 实时监控机械臂状态
- 验证控制指令执行效果

**使用方式：**
```bash
# 持续打印状态（按 Ctrl+C 停止）
python 03_demo_read_state.py --gripper_type 50mm --fps 30

# 单次打印状态
python 03_demo_read_state.py --single
```

---

### 4. `04_demo_move_gripper.py`
夹爪控制：控制夹爪张开或闭合到指定角度。夹爪值范围为 0-1000（0为完全闭合，1000为完全张开）。
仅对已确认的ADFS/ADFX操作臂执行。所有已识别的D系列示教臂使用握把，提示后退出。未知身份同样跳过，不发送夹爪目标。

**参数说明：**
- `--port`: 串口端口（可选）

**功能说明：**
- 演示自动执行：完全张开 → 完全闭合 → 半开
- 使用 `set_robot_state(gripper_value=...)` 控制夹爪
- 使用 `get_robot_state("gripper")` 读取当前夹爪值
- 支持等待夹爪运动完成

**使用方式：**
```bash
python 04_demo_move_gripper.py
```

---

### 5. `05_demo_move_joint.py`
使用关节空间运动控制机械臂移动到设定角度。通过普通位置控制API发送目标，支持度数和弧度输入。

**参数说明：**
- `--port`: 串口端口（可选）
- `--speed_deg_s`: 关节运动速度（度/秒），默认 10，范围 5-400

**功能说明：**
- 演示自动执行：回零 → 移动到目标角度 → 回零
- 使用统一的关节和夹爪目标接口 `set_robot_state()`
- 支持 `wait_for_completion=True` 等待运动完成

**运行前确认：**
- 先通过01号或现有API准备好位置模式与力矩，并核对完整路径。
- 示例只读检查状态，不自动锁定当前位置、切换模式或管理出力。
- HLS设备需配套普通速度修复固件；无法确认接口能力时不执行。
- 动作未到位时停止后续目标，并读取逐轴诊断；当前目标和出力不自动更改。

**使用方式：**
```bash
python 05_demo_move_joint.py --speed_deg_s 10
```

---

### 6. `06_demo_forward_kinematics.py`
正运动学求解。根据当前关节角度计算末端执行器的位姿，显示位置、旋转矩阵、欧拉角、四元数等多种表示形式。

**参数说明：**
- `--port`: 串口端口（可选）
- `--version`: 机器人版本，默认 `v5_6`
- `--variant`: 机器人变体，可选 `gripper_50mm`、`gripper_100mm`、`leader_ur`、`leader`、`vertical_50mm`，默认 `gripper_50mm`
- `--model_format`: 模型格式，可选 `urdf` 或 `mjcf`，默认 `urdf`
- `--base_link`: 基座链路名称，默认 `base_link`
- `--end_link`: 末端执行器链路名称，默认 `tool0`

**功能说明：**
- 使用 RoboCore 库的机器人模型
- 显示机器人模型信息和运动学链
- 返回并显示：位置、旋转矩阵、欧拉角（弧度/角度）、四元数、齐次变换矩阵
- 注意：四元数 q 和 -q 表示相同的旋转

**使用方式：**
```bash
python 06_demo_forward_kinematics.py
```

---

### 7. `07_demo_inverse_kinematics.py`
演示逆向运动学求解：根据给定的末端目标位姿，计算并可选地执行关节角度。支持多种IK求解方法和多起点优化。

**参数说明：**
- `--port`: 串口端口（可选）
- `--speed_deg_s`: 关节运动速度（度/秒），默认 10，范围 5-400
- `--gripper_type`: 夹爪类型，默认 `50mm`
- `--base_link`: 基座链路名称，默认 `base_link`
- `--end_link`: 末端执行器链路名称，默认 `tool0`
- `--end-pose`: 目标位姿（7个浮点数：px py pz qx qy qz qw），默认值已预设
- `--method`: IK方法，可选 `dls`（阻尼最小二乘）、`pinv`（伪逆）、`transpose`（雅可比转置），默认 `dls`
- `--max-iters`: 最大迭代次数，默认 500
- `--pos-tol`: 位置容差（米），默认 1e-3
- `--ori-tol`: 姿态容差（弧度），默认 1e-3
- `--num-inits`: 初始猜测数量，默认 10
- `--init-strategy`: 初始猜测策略，可选 `zero`、`random`、`sobol`、`latin`、`center`、`uniform`、`current`，默认 `current`
- `--init-scale`: 关节限制缩放因子（0.0 到 1.0），默认 1.0
- `--seed`: 随机种子（可选）
- `--backend`: 计算后端，可选 `cpp`、`numpy` 或 `torch`，默认 `cpp`
- `--execute`: 执行移动到求解的位置
- `--force-execute`: 强制执行移动，即使求解失败

**功能说明：**
- 显示详细的求解结果（成功/失败、迭代次数、位置误差、姿态误差）
- 如果执行移动，会自动返回初始位置
- 支持多起点优化提高成功率

**使用方式：**
```bash
# 仅计算逆解，不执行动作
python 07_demo_inverse_kinematics.py

# 计算逆解并控制机械臂移动到目标位姿
python 07_demo_inverse_kinematics.py --execute --speed_deg_s 10

# 使用多起点优化提高成功率
python 07_demo_inverse_kinematics.py --execute --num-inits 10
```

---

### 8. `08_demo_drag_teaching.py`
拖动示教演示：手动模式记录关键点并逐点确认到位；自动模式连续采样，按记录时间回放并核验起终点；仅回放模式读取已有动作且不重写原文件。

**参数说明：**
- `--port`: 串口端口（可选）
- `--speed_deg_s`: 关节运动速度（度/秒），默认 15，范围 10-80
- `--mode`: 拖动示教模式，可选 `manual`（关键点）、`auto`（连续采样）或 `replay_only`（仅回放）；不传时交互选择
- `--sample_hz`: 自动模式采样频率，默认 200.0 Hz
- `--save-motion`: 动作名称（录制模式：新动作名；回放模式：已有动作名）；不传时交互输入
- `--list-motions`: 列出所有可用的动作并退出

**功能说明：**
- 关闭扭矩进入示教模式
- 手动拖动机械臂记录轨迹
- 支持手动模式（记录关键点）和自动模式（连续采样）
- 回放记录的轨迹；起点、任一发送或到位检查失败后停止后续目标，仅确认完成后显示回放完成
- 仅已确认的ADF执行夹爪目标；非ADF的握把记录保留，但回放时只执行六轴
- 沿用原有速度、容差和超时。旧auto记录优先使用有效相对时间t，否则仅使用原文件保存的有效sample_hz并提示；无法恢复节奏时在运动前拒绝回放

09／10连续轨迹保持中途异步定时发送，失败即停止续发，全部发送成功后只读核验终点。停止发送不表示机械臂已停止或失能。01及录制入口检查扭矩请求发送结果，发送成功不等同于硬件状态已独立核验。

**使用方式：**
```bash
# 列出所有可用的动作
python 08_demo_drag_teaching.py --list-motions

# 自动模式录制名为 "my_demo" 的轨迹
python 08_demo_drag_teaching.py --mode auto --save-motion my_demo

# 手动模式录制关键点轨迹
python 08_demo_drag_teaching.py --mode manual --save-motion key_points

# 回放已有轨迹 "my_demo"
python 08_demo_drag_teaching.py --mode replay_only --save-motion my_demo
```

---

### 9. `09_demo_joint_traj.py`

生成关节路径点，规划轨迹，并在预览和确认后执行。

**参数说明：**
- `--port`: 串口端口，留空自动发现，默认 `未指定`
- `--gripper_type`: 夹爪型号，默认 `50mm`
- `--base_link`: 基座链路，默认 `base_link`
- `--end_link`: 末端链路，默认 `tool0`
- `--planner`: 规划器：b_spline或multi_segment，默认 `b_spline`
- `--duration`: 轨迹总时长，单位秒；09号用于B-Spline，默认 `10.0`
- `--duration-per-segment`: Multi-Segment每段时长，单位秒，默认 `1.0`
- `--num-points`: 轨迹点数；09号用于B-Spline，默认 `500`
- `--num-points-per-segment`: Multi-Segment每段点数，默认 `100`
- `--bspline-degree`: 样条阶数：3或5，默认 `5`
- `--segment-method`: 分段方法：cubic或quintic，默认 `quintic`
- `--num-waypoints`: 自动生成的路径点数，默认 `6`
- `--joint-scale`: 关节采样缩放比例，默认 `0.6`
- `--use-current-joints`: 将当前关节角作为首个路径点
- `--seed`: 随机种子，默认 `666`
- `--execute`: 跳过回车确认，直接执行
- `--speed-deg-s`: 执行速度，单位度/秒，默认 `100`
- `--timeout`: 操作等待上限，单位秒，默认 `10.0`
- `--backend`: 计算后端：cpp、numpy或torch，默认 `cpp`
- `--device`: 计算设备，默认 `cpu`
- `--plot`: 关闭绘图；默认开启

**功能说明：**
- 支持B-Spline和Multi-Segment两种规划器。
- 显示关节轨迹；`--execute`只跳过回车确认。

**使用方式：**
```bash
python 09_demo_joint_traj.py
python 09_demo_joint_traj.py --planner multi_segment --duration-per-segment 2
```

---

### 10. `10_demo_cartesian_traj.py`

生成笛卡尔路径点，规划样条轨迹，并沿路径求逆解。

**参数说明：**
- `--port`: 串口端口，留空自动发现，默认 `未指定`
- `--gripper_type`: 夹爪型号，默认 `50mm`
- `--base_link`: 基座链路，默认 `base_link`
- `--end_link`: 末端链路，默认 `tool0`
- `--num-waypoints`: 自动生成的路径点数，默认 `2`
- `--workspace-scale`: 工作空间采样缩放比例，默认 `0.6`
- `--duration`: 轨迹总时长，单位秒；09号用于B-Spline，默认 `5.0`
- `--num-points`: 轨迹点数；09号用于B-Spline，默认 `500`
- `--method`: 逆解方法：dls、pinv或transpose，默认 `dls`
- `--max-iters`: 逆解最大迭代次数，默认 `100`
- `--pos-tol`: 逆解位置容差，单位米，默认 `0.01`
- `--ori-tol`: 逆解姿态容差，单位弧度，默认 `0.01`
- `--init-scale`: 逆解初始猜测缩放比例，默认 `0.6`
- `--num-inits`: 逆解初始猜测数量，默认 `2`
- `--init-strategy`: 初始猜测策略：zero、random、sobol、latin、center、uniform或current，默认 `current`
- `--seed`: 随机种子，默认 `666`
- `--execute`: 跳过回车确认，直接执行
- `--speed-deg-s`: 执行速度，单位度/秒，默认 `30`
- `--timeout`: 操作等待上限，单位秒，默认 `10.0`
- `--backend`: 计算后端：cpp、numpy或torch，默认 `cpp`
- `--device`: 计算设备，默认 `cpu`
- `--plot`: 关闭绘图；默认开启

**功能说明：**
- 支持调整路径点采样和批量逆解参数。
- 预览轨迹后确认执行；`--execute`跳过回车确认。

**使用方式：**
```bash
python 10_demo_cartesian_traj.py
python 10_demo_cartesian_traj.py --duration 8 --num-points 100
```

---

### 11. `11_benchmark_read_joints.py`

**关节读取性能测试**

在同一测量区间内统计普通API查询频率与有效关节帧更新频率。

**参数说明：**
- `--port`: 串口端口（可选）
- `--gripper_type`: 默认未指定，读取已保存类型或回退到50mm
- `--duration`: 测试时长，默认5.0秒，必须为有限正数
- `--fast`: 将SDK读取线程休眠设为1 ms；原本为1 ms时不再降低

**功能说明：**
- API Read Frequency统计完成的`get_robot_state("joint")`调用，包含查询和等待反馈，不是纯内存读取速度。
- Data Update Frequency使用有效06/00帧计数的前后差值；角度相同也算新帧，并排除初始化样本。
- 另显示角度变化次数、主机单调时间计算的关节帧年龄、读取线程状态和串口统计差值。
- 区分未收到合法帧、仅收到其他帧、线程停止及查询失败。帧年龄超过1秒仅作诊断提示，不作为控制门槛。
- 复用单连接和原读取API，不切模式、不改变力矩、不发送运动目标或应用标定限值。

**使用方式：**
```bash
# 基本测试（5秒）
python 11_benchmark_read_joints.py

# 显式设置SDK读取线程休眠，不改变设备上报频率
python 11_benchmark_read_joints.py --fast --duration 10
```

**结果解读：**
静止机械臂可以有正常更新频率，同时角度变化次数为0。频率是主机观测值，受查询方式、串口传输和调度影响，不预设必须达到40 Hz。Frames Dropped表示被拒绝的候选数，不是设备实际丢包数。

---

### 12. `12_utmostFPS.py`
**最大帧率测试**

测试串口通信的最大发送和接收帧率。

**参数说明：**
- `--port`: 串口端口（必需，例如：/dev/ttyUSB0 或 COM3）
- `--baudrate`: 波特率，默认 1000000
- `--timeout`: 串口读取超时（秒），默认 0.015
- `--test-timeout`: 测试持续时间（秒），默认 300.0

**功能说明：**
- 测试串口通信的极限性能
- 显示发送帧率、接收帧率和同步率
- 适用于性能优化和硬件测试

**使用方式：**
```bash
# Linux/Ubuntu
python 12_utmostFPS.py --port /dev/ttyACM0

# Windows
python 12_utmostFPS.py --port COM3

# macOS
python 12_utmostFPS.py --port /dev/cu.wchusbserial5B140413941

# 自定义设置
python 12_utmostFPS.py --port /dev/ttyUSB0 --baudrate 2000000 --test-timeout 60
```

---

### 13. `13_demo_gravity_compensation.py`

通过图形界面启停、观察和记录板端重力补偿。

**参数说明：**
- `--port`: 串口端口，留空自动发现，默认 `未指定`
- `--debug`: 显示详细诊断
- `--dry-run`: 仅打印配置，不连接设备或创建窗口
- `--observe`: 只读观察反馈，关闭不改变设备出力
- `--preview`: 模拟数据窗口，不连接设备
- `--interval`: 反馈查询间隔，单位秒，默认 `0.05`
- `--peak-currents`: 六轴双向峰值，单位A；零峰值轴不调节，默认 `[0.0, 5.8, 3.0, 0.8, 0.8, 0.0]`
- `--torque-gains`: 六轴显示估算系数，单位N·m/A，未经标定，默认 `[2.0398, 2.0398, 2.0398, 2.0398, 2.0398, 2.0398]`
- `--profile-id`: 板端重力模型编号，默认 `3`
- `--get-mount`: 只读查询生效和已保存安装构型后退出
- `--set-mount`: 确认后保存current或flipped180，重启生效
- `--output`: 新JSON记录路径，默认在`outputs/gravity/`生成时间戳文件
- `--csv`: 新CSV记录路径，保存原始电流A；默认与JSON同名，后缀为`.csv`

**功能说明：**
- 使用固件提供的模型，按设备产品和安装构型选择。
- 要求固件6.1.9或6.2.0支持相应接口。
- 停止运行中的控制前，需要确认整臂已托稳。

**使用方式：**
```bash
python 13_demo_gravity_compensation.py
python 13_demo_gravity_compensation.py --observe
```

详细操作见[电流与重力补偿图形演示](hls-current-demo-guide.md)。

---

### 14. `14_demo_current_control.py`

通过图形界面的六轴滑块设置DIRECT电流目标。

**参数说明：**
- `--port`: 串口端口，留空自动发现，默认 `未指定`
- `--debug`: 显示详细诊断
- `--dry-run`: 仅打印配置，不连接设备或创建窗口
- `--observe`: 只读观察反馈，关闭不改变设备出力
- `--preview`: 模拟数据窗口，不连接设备
- `--interval`: 反馈查询间隔，单位秒，默认 `0.05`
- `--peak-currents`: 六轴双向峰值，单位A；零峰值轴不调节，默认 `[0.0, 5.8, 3.0, 0.8, 0.8, 0.0]`
- `--torque-gains`: 六轴显示估算系数，单位N·m/A，未经标定，默认 `[2.0398, 2.0398, 2.0398, 2.0398, 2.0398, 2.0398]`
- `--output`: 新JSON记录路径，默认在`outputs/current/`生成时间戳文件
- `--csv`: 新CSV记录路径，保存原始电流A；默认与JSON同名，后缀为`.csv`

**功能说明：**
- 确认启动后预装六轴零电流目标。
- 零电流目标不保持位置，也不等于失能。
- 要求固件6.1.9或6.2.0支持相应接口。

**使用方式：**
```bash
python 14_demo_current_control.py
python 14_demo_current_control.py --dry-run
```

详细操作见[电流与重力补偿图形演示](hls-current-demo-guide.md)。

---

### 16. `16_demo_fault_recovery.py`

请求清除J1故障隔离，或只读查询当前状态。

**参数说明：**
- `--port`: 串口端口，留空自动发现，默认 `未指定`
- `--status`: 只读查询，不发送操作请求
- `--timeout`: 操作等待上限，单位秒，默认 `3.0`
- `--debug`: 显示详细诊断

**功能说明：**
- 要求固件支持J1隔离恢复及v3反馈。
- 默认发送清除请求；`--status`只读查询。
- 返回当前无故障、清除完成、故障仍存在或恢复失败，并附原因和请求编号。
- 恢复可能重新使能原先出力的关节；位置模式锁定清除时的当前姿态。
- 超时后不自动重发清除请求。

**使用方式：**
```bash
python 16_demo_fault_recovery.py --status
python 16_demo_fault_recovery.py
```

---

### 17. `17_demo_ur_mount.py`

V产品识别与固定异型构型从固件6.2.1起支持，需配套更新SDK；旧U/ADLU保留原接口能力要求。

V产品握手版本低于6.2.1或未确认时，SDK保留诊断查询、失能、停止电流／补偿及返回POSITION，拒绝目标、使能、补偿／遥操启动、模型选择、构型保存、永久调零及故障隔离恢复。查询仍需设备实际支持；不会通过查询结果推定版本兼容，也不会自动重发控制。

UR示教臂安装构型：默认只查询，显式参数才修改并保存。

- `current`：标准UR；`flipped180`：异型UR（腕部绕第3→4关节连线翻转180°）。
- 分别显示本次生效与Flash已保存构型；旧U/ADLU配置待生效时提示重新上电，V固定构型不受旧Flash值影响。
- ADUT／ADLU力控款保留两种安装配置，可在POSITION失能、六轴能力就绪且无故障时，经人工确认保存一次并回读，重启后生效。
- ADVS／ADVX／ADVT由V身份固定为异型UR，不受旧Flash值影响；显示真实Flash配置，但不因旧值提示重启。仅ADVT允许保存flipped180，不允许current。
- ADUS／ADUX、ADVS／ADVX非力控UR不开放保存。HLS可只读查询；设备不支持协议时明确报不支持，不推定读取成功。新V产品需配套支持该代码的固件及SDK。
- 非UR或未知身份不发送构型请求；本工具不移动、调零、切换模式、关闭出力或重启。
- `--port`留空自动发现；`--dry-run`仅预览，不连接；`--output`指定新的JSON记录路径，默认放`outputs/mount/`。

```bash
python 17_demo_ur_mount.py
python 17_demo_ur_mount.py --port COM154
python 17_demo_ur_mount.py --set-mount flipped180
python 17_demo_ur_mount.py --set-mount current
python 17_demo_ur_mount.py --set-mount flipped180 --dry-run
```

保存前请先自行托稳、停止补偿并确认POSITION失能。保存后重新上电才生效；失败或超时不自动重发保存。13号原有`--get-mount`／`--set-mount`仍可用。

---

## ⚙️ 常见参数调整场景

### 运动控制参数调整：

- **速度**：05号使用`--speed_deg_s`，09/10号使用`--speed-deg-s`。
- **轨迹密度**：调整`--num-points`；09号Multi-Segment规划可调整`--num-points-per-segment`。
- **轨迹时长**：调整`--duration`；09号Multi-Segment规划可调整`--duration-per-segment`。

### IK求解参数调整：

- **多起点**：在支持的入口中调整`--num-inits`和`--init-strategy`。
- **精度**：调整`--pos-tol`、`--ori-tol`和`--max-iters`。
- **方法**：通过`--method`选择dls、pinv或transpose。

### 拖动示教参数调整：

- **采样频率**：08号`--sample_hz`默认200.0 Hz。
- **模式**：manual记录关键点，auto连续采样，replay_only回放已有动作。

### 18. `18_demo_grip_config.py`

握把Flash偏好配置：默认只查询，显式参数才经人工确认保存。此18号为新用途，不恢复历史电流实验。

```bash
python examples/18_demo_grip_config.py --port COM120
python examples/18_demo_grip_config.py --port COM120 --right-button lock
python examples/18_demo_grip_config.py --port COM120 --right-button gravity --remote-force on
```

未指定项保留当前值；保存要求关闭两键、POSITION失能且空闲，不自动停止或恢复输出。默认两项偏好均开启，右键重力优先使远端力静默；锁定优先于远端力，不叠加两种力。保存成功立即生效，无需重启；不支持新接口的旧固件明确报告失败。查询、保存和回读使用同一连接，超时不重发保存；记录集中到`outputs/grip/`。`--dry-run`不连接设备，`--output`指定不覆盖的JSON路径。
