## @file
## @brief 机械臂底层驱动与明确的模式、电流和零位事务接口。
# Copyright (c) 2025 Synria Robotics Co., Ltd.
# Licensed under the MIT License.
#
# Author: Synria Robotics Team
# Website: https://synriarobotics.ai

from . import force_protocol, hold_protocol, current_transaction, zero_calibration_transaction
from . import mount_configuration, gravity_handover
import math
import time
import threading
import struct
from typing import List, Optional, Dict, Union
import numpy as np

from alicia_d_sdk.hardware.serial_comm import SerialComm
from alicia_d_sdk.hardware.data_parser import DataParser
from alicia_d_sdk.utils.logger import logger, hex_print


class ServoDriver:
    """Robot arm control module"""

    def get_grip_configuration(self, timeout: float = 1.0) -> Dict:
        """@brief 只读查询右键功能、远端力偏好及实际许可，旧固件无响应时报超时。
        @param timeout 正数响应等待秒数。
        @return 配置查询结果，不使能或改变模式。
        """
        from . import grip_configuration
        return grip_configuration.exchange(self, timeout=timeout)

    def set_grip_configuration(self, right_button_gravity: bool, remote_force: bool, timeout: float = 5.0) -> Dict:
        """@brief 确认实际力控能力后单次保存，要求两键关闭、POSITION失能且空闲。
        @param right_button_gravity True重力补偿，False位置锁定。
        @param remote_force 远端力Flash许可；重力偏好开启时静默。
        @param timeout 正数保存等待秒数；超时不重发，不自动恢复输出。
        @return 板端实际保存结果；成功后立即生效，失败须查询核验。
        """
        from . import grip_configuration
        return grip_configuration.save(self, right_button_gravity, remote_force, timeout)

    def get_robot_role(self, timeout: float = 1.0) -> Dict:
        """@brief 显式只读查询产品声明角色与固件启动核验角色。
        @param timeout 角色响应等待秒数，不包括后台读取停止时间。
        @return 角色、查询状态和核验原因字典；低于6.2.0不发送新查询。
        """
        from . import robot_role
        return robot_role.exchange(self, timeout)

    def get_ur_wrist_mount(self, timeout: float = 1.0) -> Dict:
        """@brief 只读查询本次生效与永久保存的腕部安装构型。
        @param timeout 本次等待上限，单位s；超时不代表设备动作已撤销。
        @return 本次生效与永久保存构型及是否需要重启的结果字典。
        """
        return mount_configuration.exchange(self, timeout=timeout)

    def set_ur_wrist_mount(self, mount: str, timeout: float = 5.0) -> Dict:
        """@brief 确认POSITION失能后保存一次；旧U重启生效，V固定异型；超时不重发。
        @param mount 安装构型标识current或flipped180；翻转使用固定几何变换。
        @param timeout 本次等待上限，单位s；超时不代表设备动作已撤销。
        @return 保存事务结果及读回字段；completed为真才表示请求确认完成。

        Does not stop, move, calibrate, reboot or enable the arm. Callers must check
        result and query readback. A timeout is not evidence that Flash was unchanged.
        """
        return mount_configuration.exchange(self, mount=mount, timeout=timeout)

    # Constant definitions

    RAD_TO_DEG = 180.0 / math.pi  # 弧度转角度系数
    DEG_TO_RAD = math.pi / 180.0  # 角度转弧度系数
    # Frame constants
    FRAME_HEADER = 0xAA
    FRAME_FOOTER = 0xFF

    # Command IDs
    CMD_JOINT = 0x06       # Arm joint angle feedback and control
    FUNC_ADVANCED_CURRENT_CONTROL = 0x21  # 0x06 下的高级电流控制功能

    GRAVITY_COMP_ACTION_DISABLE = 0x00
    GRAVITY_COMP_ACTION_ENABLE = 0x01
    GRAVITY_COMP_ACTION_GET_STATUS = 0x02
    GRAVITY_COMP_ACTION_PREVIEW_MODEL = 0x03


    GRAVITY_COMP_STATE_NAMES = {
        0: "OFF",
        1: "PENDING",
        2: "ACTIVE",
        3: "FAULT",
        4: "MODEL_UNAVAILABLE",
    }
    GRAVITY_COMP_FAULT_NAMES = {
        0: "NONE",
        1: "NOT_TEACH_ARM",
        2: "OVER_TEMPERATURE",
        3: "FEEDBACK_TIMEOUT",
        4: "MODEL_UNAVAILABLE",
        5: "MODE_OR_BUSY",
        6: "UNSUPPORTED_ACTION",
    }

    # Gripper type configuration
    GRI_MAX_50MM = 3290
    GRI_MAX_100MM = 3590

    # Default gripper speed: 5500 ticks/s ≈ 483.4 deg/s
    DEFAULT_GRIPPER_SPEED_TICKS = 5500

    # Raw instruction mapping table for information retrieval and control
    INFO_COMMAND_MAP: Dict[str, List[int]] = {
        # Get firmware version
        "version": [0xAA, 0x01, 0x00, 0x01, 0xFE, 0x23, 0xFF],
        # Set current position as zero
        "zero_cali": [0xAA, 0x03, 0x00, 0x01, 0xFE, 0xA8, 0xFF],
        # Torque on/off
        "torque_on": [0xAA, 0x05, 0x00, 0x01, 0x01, 0xF9, 0xFF],
        "torque_off": [0xAA, 0x05, 0x00, 0x01, 0x00, 0x6F, 0xFF],
        # Joint information acquisition (position and status)
        "joint_gripper": [0xAA, 0x06, 0x00, 0x01, 0xFE, 0x9A, 0xFF],
        # Temperature information acquisition
        "temperature": [0xAA, 0x06, 0x01, 0x01, 0xFE, 0xAD, 0xFF],
        # Velocity information acquisition
        "velocity": [0xAA, 0x06, 0x02, 0x01, 0xFE, 0xF4, 0xFF],
        "self_check": [0xAA, 0xFE, 0x00, 0x01, 0xFE, 0xD2, 0xFF],
        # Gripper type acquisition
        "gripper_type": [0xAA, 0x04, 0x0E, 0x01, 0xFE, 0x1B, 0xFF],
    }

    def __init__(self, port: str = "", debug_mode: bool = False):
        self.debug_mode = debug_mode
        self._lock = threading.Lock()
        self._force_transaction_lock = threading.RLock()
        self._force_request_id = 0

        # Create serial communication module and data parser
        self.serial_comm = SerialComm(lock=self._lock, port=port, debug_mode=debug_mode)
        self.data_parser = DataParser(lock=self._lock, debug_mode=debug_mode)


        self.joint_count = 6
        # State update thread related
        self._update_thread = None
        self.thread_update_interval = 0.001  # Update interval in seconds
        self._stop_thread = threading.Event()
        self._thread_running = False

        self._current_transaction = current_transaction.CurrentTransaction(
            self.serial_comm, self._force_transaction_lock,
            lambda: self.is_update_thread_running(),
            lambda: self.stop_update_thread(),
            lambda: self.start_update_thread(),
        )
        self.disconnect()

    def wait_for_valid_state(self, timeout: float = 1.5) -> bool:
        """
        Wait for robot arm state to become valid

        :param timeout: Maximum waiting time (seconds)
        :return: Whether a valid state was received within timeout
        """
        start_time = time.time()
        while time.time() - start_time < timeout:
            js = self.data_parser.get_joint_state()
            if js and max(abs(a) for a in js.angles) > 1e-3:
                return True
            time.sleep(0.05)
        # print(f"[Timeout] No valid joint state received")
        return False

    def __del__(self):
        """Destructor to ensure threads and connections are properly cleaned up"""
        try:
            # Stop state update thread
            self.stop_update_thread()
            # Disconnect
            self.disconnect()
        except Exception as e:
            if hasattr(logger, 'error'):  # logger may be destroyed in some cases
                logger.error(f"Exception in destructor: {str(e)}")

    def connect(self, *, start_reader: bool = True) -> bool:
        """Connect to the robot arm.

        :param start_reader: Start the background state reader by default.
        :return: Whether the connection succeeded.
        """
        result = self.serial_comm.connect()
        if result and start_reader:
            self.start_update_thread()
        return result

    def disconnect(self):
        """Disconnect from the robot arm"""
        # Stop state update thread first
        self.stop_update_thread()
        self.serial_comm.disconnect()

    def start_update_thread(self):
        """Start state update thread"""
        if self._update_thread is not None and self._thread_running:
            logger.info("State update thread is already running")
            return

        # Reset stop flag
        self._stop_thread.clear()
        self._thread_running = True

        # Create and start thread
        self._update_thread = threading.Thread(target=self._update_loop, daemon=True)
        self._update_thread.start()

    def stop_update_thread(self):
        """Stop state update thread"""
        if self._update_thread is None or not self._thread_running:
            return

        # Set stop flag
        self._stop_thread.set()
        self._thread_running = False

        # Wait for thread to finish
        if self._update_thread.is_alive():
            self._update_thread.join(timeout=2.0)

        self._update_thread = None

    def is_update_thread_running(self) -> bool:
        """
        Check whether state update thread is running
        """
        return self._thread_running and self._update_thread is not None and self._update_thread.is_alive()

    def get_update_thread_status(self) -> Dict:
        """
        Get detailed status of the state update thread

        :return: Dictionary containing thread status
        """
        return {
            "running": self.is_update_thread_running(),
            "enabled": self._thread_running,
            "thread_exists": self._update_thread is not None,
            "thread_alive": self._update_thread.is_alive() if self._update_thread else False,
            "stop_flag_set": self._stop_thread.is_set()
        }

    def get_joint_update_stats(self) -> Dict:
        """@brief 只读取得本驱动成功解析的06/00关节帧更新统计。
        @return frames_received及主机last_received_monotonic_s；不查询硬件或改变出力。
        """
        return self.data_parser.get_joint_update_stats()

    def _update_loop(self):
        """Main loop of state update thread (supports responsive polling)"""
        while not self._stop_thread.is_set():
            try:
                # Read and process all available frames in one iteration
                frames_read = 0
                max_frames_per_iteration = 10  # Limit to prevent blocking too long

                while frames_read < max_frames_per_iteration and not self._stop_thread.is_set():
                    with self._lock:
                        frame = self.serial_comm.read_frame()
                    
                    if frame is None:
                        # No more frames available, break inner loop
                        break
                    
                    # Handle severe communication error
                    if frame == 9999999:
                        try:
                            logger.error("Severe serial communication error detected, robot arm may be disconnected")
                        except Exception:
                            pass  # Logger raises exception, but we want to continue to break
                        break
                    
                    if frame:
                        self.data_parser.parse_frame(frame)
                        frames_read += 1
                
                # If we read frames, continue immediately (no sleep) for better responsiveness
                # Otherwise, sleep to avoid busy waiting
                if frames_read == 0:
                    time.sleep(self.thread_update_interval)
            except Exception as e:
                # Log error but continue loop for resilience (improved from breaking)
                try:
                    logger.error(f"State update thread exception: {str(e)}")
                except Exception:
                    # Logger raises exception, but we want to continue the loop
                    pass
                # Sleep briefly before retrying to avoid rapid error loops
                time.sleep(self.thread_update_interval)
        self._thread_running = False

    def acquire_info(self, info_type: str, wait: bool = False, timeout: float = 2.0, retry_interval: float = 0.2) -> bool:
        """
        General information acquisition interface, selecting different commands by type.

        :param info_type: Type of information to acquire (version, zero_cali, torque_on, torque_off, joint, etc.)
        :param wait: If True, wait for the response to be received and parsed
        :param timeout: Maximum time to wait in seconds (only used if wait=True)
        :param retry_interval: Time interval between retry attempts in seconds (default 0.2s)
        :return: True if successful
        """
        if info_type not in self.INFO_COMMAND_MAP:
            raise ValueError(f"Unsupported info type: {info_type}")

        # Clear the corresponding event before sending request (if applicable)
        if info_type in self.data_parser._info_event_map:
            event = self.data_parser._info_event_map[info_type]
            event.clear()

        command = self.INFO_COMMAND_MAP[info_type]
        # If not waiting, just send once
        if not wait:
            success = self.serial_comm.send_data(command)
            return success

        # If waiting and has an event, implement retry logic
        if info_type in self.data_parser._info_event_map:
            event = self.data_parser._info_event_map[info_type]
            start_time = time.time()

            while time.time() - start_time < timeout:
                # Send command
                success = self.serial_comm.send_data(command)
                if not success:
                    logger.warning(f"Failed to send {info_type} command, retrying...")
                    time.sleep(retry_interval)
                    continue

                # Wait for response with a short timeout (retry_interval)
                remaining_time = timeout - (time.time() - start_time)
                wait_time = min(retry_interval, remaining_time)

                if event.wait(wait_time):
                    # Successfully received response
                    return True

            # Timeout exceeded
            logger.warning(f"Failed to get {info_type} within timeout period after multiple retries")
            return False
        else:
            # For commands without events, just send once
            success = self.serial_comm.send_data(command)
            return success

    def set_joint_and_gripper(self,
                              joint_angles: Optional[List[float]] = None,
                              gripper_value: Optional[float] = None,
                              speed_deg_s: Union[int, float, List[float], np.ndarray] = 10,
                              gripper_speed_deg_s: Optional[float] = None) -> bool:
        """
        Unified method to set joints, gripper, or both in a single combined frame.

        :param joint_angles: Optional angle list (radians) for 6 joints. If None, keeps current joints (or zeros if state unavailable)
        :param gripper_value: Optional gripper value (0-1000). If None, keeps current gripper
        :param speed_deg_s: Speed in degrees per second. Can be int/float (same for all joints) or list/array (per-joint speeds, 4.39-439.45 deg/s), default 10
        :param gripper_speed_deg_s: Gripper speed in degrees per second. If None, uses default 5500 ticks/s (≈483.4 deg/s)
        :return: True if successful
        """

        # Speed validation
        if isinstance(speed_deg_s, (int, float)):
            if speed_deg_s <= 0:
                logger.error(f"Speed must be positive: {speed_deg_s} deg/s")
                return False
        elif isinstance(speed_deg_s, (list, np.ndarray)):
            speed_list = list(speed_deg_s) if isinstance(speed_deg_s, np.ndarray) else speed_deg_s
            if any(s <= 0 for s in speed_list):
                logger.error(f"All speeds must be positive: {speed_list} deg/s")
                return False
            if len(speed_list) != 6:
                logger.error(f"Incorrect speed list length: need 6, got {len(speed_list)}")
                return False
        else:
            logger.error(f"Invalid speed_deg_s type: {type(speed_deg_s)}")
            return False

        if gripper_speed_deg_s is not None and gripper_speed_deg_s <= 0:
            logger.error(f"Gripper speed must be positive: {gripper_speed_deg_s} deg/s")
            return False

        frame = self._build_joint_frame(
            joint_angles=joint_angles,
            gripper_value=gripper_value,
            speed_deg_s=speed_deg_s,
            gripper_speed_deg_s=gripper_speed_deg_s
        )


        # self.serial_comm._hex_print("Send combined control", frame)
        result = self.serial_comm.send_data(frame)

        if self.debug_mode:
            self.serial_comm._hex_print("Send combined control", frame)

        return result

    def set_single_joint_position(self, joint_id: int, position: int, speed: int = 50) -> bool:
        """以原始位置模式只移动一个示教臂关节。

        使用既有06/04直接发送，不改写其他关节目标、不使能或切模式。
        HLS普通速度由固件换算；原生速度请显式使用set_native_joint_positions。

        :param joint_id: 示教臂关节 ID，范围 1~6。
        :param position: 目标位置，范围 0~4095。
        :param speed: 普通协议速度字段，HLS为编码计数/秒；不在SDK重编码，STS沿用既有配置。
        :return: 帧是否成功发送到串口，不表示目标已应用或到位。
        """
        if joint_id < 1 or joint_id > self.joint_count:
            raise ValueError(f"joint_id must be in 1~{self.joint_count}: {joint_id}")
        if position < 0 or position > 4095:
            raise ValueError(f"position must be in 0~4095: {position}")
        if speed < 0 or speed > 0xFFFF:
            raise ValueError(f"speed must be in 0~65535: {speed}")

        frame = [
            self.FRAME_HEADER,
            self.CMD_JOINT,
            0x04,
            0x05,
            joint_id,
            position & 0xFF,
            (position >> 8) & 0xFF,
            speed & 0xFF,
            (speed >> 8) & 0xFF,
            0x00,
            self.FRAME_FOOTER,
        ]
        frame[-2] = self.serial_comm.calculate_checksum(frame[1:-2])
        return self.serial_comm.send_data(frame)

    def _force_exchange(self, function, outgoing, timeout, expected_id=None, *, trace=None):
        if trace is None:
            return self._current_transaction.exchange(function, outgoing, timeout, expected_id)
        return self._current_transaction.exchange(function, outgoing, timeout, expected_id, trace=trace)

    def get_native_position_capabilities(self, timeout=1.0, *, trace=None):
        """@brief 只读查询HLS原生位置动作和普通速度单位契约。
        @param timeout 等待秒数，必须为正数。
        @param trace 可选真实帧收发回调，接收方向和帧列表。
        @return 含supported的状态；通信未确认返回None。
        """
        from . import native_position
        return native_position.query_capabilities(self, timeout, trace)

    def set_native_joint_positions(self, positions_raw, speeds_raw, valid_mask=63, timeout=3.0, *, trace=None):
        """@brief 提交真实计数和HLS原生速度，不切模式或启动力矩。
        @param positions_raw 六轴真实位置计数，0至4095；J1不取反。
        @param speeds_raw 六轴HLS原生速度，0至32767。
        @param valid_mask 有效轴掩码，1至63；未选中轴不修改。
        @param timeout 等待目标应用终态的秒数，不代表到位时限。
        @param trace 可选真实收发回调，供采集证据记录。
        @return 应用终态或None；不支持时保留失败结果，不回退旧位置帧。
        """
        from . import native_position
        args = native_position.arguments(positions_raw, speeds_raw, valid_mask)
        return native_position.exchange(self, args, timeout, trace)

    def set_current_hold(self, positions_rad, velocities_rad_s, kp_ampere_per_rad,
                         kd_ampere_second_per_rad, feedforward_ampere,
                         valid_mask=63, gravity=True, timeout=3.0):
        """@brief 设置六轴电流域 MIT HOLD；仅已完成台架配置的轴可用。
        @param positions_rad 六轴目标位置，单位rad。
        @param velocities_rad_s 六轴目标速度，单位rad/s。
        @param kp_ampere_per_rad 六轴比例系数，单位A/rad。
        @param kd_ampere_second_per_rad 六轴微分系数，单位A·s/rad。
        @param feedforward_ampere 六轴前馈电流，单位A。
        @param valid_mask 六轴位掩码，bit0对应J1；只更新被选中的轴。
        @param gravity 是否叠加重力前馈，或模型明确规定的重力向量，按本接口说明使用。
        @param timeout 本次等待上限，单位s；超时不代表设备动作已撤销。
        @return A5/v2 HOLD应用请求的终态及六轴诊断结果。

        Kp 单位 A/rad，Kd 单位 A*s/rad，前馈单位 A。返回匹配请求的终态，
        失败仍返回字典；发送失败或超时返回 None。停止请用 stop_current_output。
        """
        args = hold_protocol.arguments(positions_rad, velocities_rad_s,
            kp_ampere_per_rad, kd_ampere_second_per_rad, feedforward_ampere,
            valid_mask, gravity)
        with self._force_transaction_lock:
            self._force_request_id = (self._force_request_id + 1) & 0xffff
            request_id = self._force_request_id
            return self._force_exchange(0x22, hold_protocol.set_request(request_id, args), timeout, request_id)

    def get_current_hold_status(self, timeout=1.0):
        """@brief 查询 HOLD，request_id 是上次应用的控制请求编号，查询不覆盖它。
        @param timeout 本次等待上限，单位s；超时不代表设备动作已撤销。
        @return 当前HOLD终态与六轴诊断字段。
        """
        return self._force_exchange(0x22, hold_protocol.query(0), timeout)

    def _force_command(self, action, args=b"", timeout=3.0):
        with self._force_transaction_lock:
            self._force_request_id = (self._force_request_id + 1) & 0xffff
            return self._force_exchange(0x20, force_protocol.request(action, self._force_request_id, args), timeout, self._force_request_id)

    def set_control_mode(self, mode, timeout=3.0):
        """@brief 切换整臂六轴物理模式，并等待写入、读回及稳定阶段完成。
        @param mode 当前业务或物理模式，不能仅据模式推断扭矩使能。
        @param timeout 本次等待上限，单位s；超时不代表设备动作已撤销。
        @return 模式写入及读回核验的实际终态。
        @exception ValueError 当前接口的输入、状态或执行条件不满足时抛出；不据异常自动重放控制。

        进入 CURRENT 要求六轴均已识别且支持电流控制、反馈新鲜且无故障；
        否则由固件返回失败。切换期间扭矩关闭，CURRENT 初始目标为零，
        不会自动使能扭矩；需要输出时应在成功后显式请求 torque_on。

        :param mode: "position"（位置/速度）或 "current"（电流），作用于整臂。
        :param timeout: 等待终态的正数秒，默认 3.0；ACCEPTED 不视为完成。
        :return: 含 completed/result/phase 的终态字典，固件拒绝也返回字典；
            发送失败或超时返回 None。超时不表示已撤销板端请求。
        :raises ValueError: 模式或超时非法，或收到的匹配协议帧损坏。
        """
        if mode not in ("position", "current"):
            raise ValueError("mode must be 'position' or 'current'")
        return self._force_command(1, bytes((mode == "current",)), timeout)

    def set_joint_currents(self, currents_ampere, valid_mask=0x3f, timeout=3.0):
        """@brief 设置 DIRECT 电流源的六轴目标，只更新掩码选中的轴。
        @param currents_ampere 六轴DIRECT目标电流，单位A。
        @param valid_mask 六轴位掩码，bit0对应J1；只更新被选中的轴。
        @param timeout 本次等待上限，单位s；超时不代表设备动作已撤销。
        @return DIRECT目标应用请求的实际终态。
        @exception ValueError 当前接口的输入、状态或执行条件不满足时抛出；不据异常自动重放控制。

        前置条件为整臂已完成 CURRENT 切换；实际输出还需显式使能扭矩。
        从其他电流源切入时，固件先将旧输出平滑归零。目标保持到显式停止、
        来源/模式切换、失能或故障，不要求主机周期重发；实际输出仍受板端
        逐轴限流和变化率约束，不能从请求值推断实测电流。

        这里设置的是CURRENT模式的有符号输出目标，不是位置模式的MAX电流上限，
        也不是PID刚度。HLS地址44在POSITION下表示限流，在CURRENT下表示目标；
        配套固件返回POSITION时按地址28恢复默认限流，旧固件可能仍用启动44快照。

        :param currents_ampere: 按 ID1~ID6 排列的六个有限数值，单位 A，
            每项范围 [-13.305, 13.305]（HLS合法幅值2047 raw），包含未选中的轴；编码为 int16 mA，
            发送前按绝对值四舍五入到1 mA；板端再量化为6.5 mA/raw。正负号沿用舵机电流方向，不套用关节角度方向。
        :param valid_mask: 1~63 的轴掩码，bit0~bit5 对应 ID1~ID6。
        :param timeout: 等待终态的正数秒，默认 3.0；ACCEPTED 不视为完成。
        :return: 终态字典（含失败码）；发送失败或超时返回 None。超时不会
            自动停止板端已接收的目标。
        :raises ValueError: 数量、掩码、电流、超时非法或响应帧损坏。
        """
        if (len(currents_ampere) != 6 or isinstance(valid_mask, bool)
                or not isinstance(valid_mask, int) or not 0 < valid_mask <= 63):
            raise ValueError("Six currents and a nonzero six-axis mask are required")
        if any(isinstance(x, bool) or not math.isfinite(x) or abs(x) > 13.305 for x in currents_ampere):
            raise ValueError("Current must be finite and within HLS +/-13.305 A (2047 raw)")
        values = [int(math.copysign(math.floor(abs(x) * 1000 + 0.5), x)) for x in currents_ampere]
        return self._force_command(2, struct.pack("<B6h", valid_mask, *values), timeout)

    def stop_current_output(self, timeout=3.0):
        """@brief 清除整臂电流目标并平滑归零，保留当前物理模式。
        @param timeout 本次等待上限，单位s；超时不代表设备动作已撤销。
        @return 清除目标并归零请求的实际终态，不代表已关闭扭矩。

        CURRENT 下停止 DIRECT、GRAVITY、TELEOP 或 HOLD 输出，不隐式切回 POSITION，
        也不等同于急停或 torque_off。恢复输出必须显式提交新的目标或来源。

        :param timeout: 等待归零终态的正数秒，默认 3.0；ACCEPTED 不视为完成。
        :return: 终态字典（包括故障/模式等失败）；发送失败或超时返回 None。
            超时不能作为输出已归零的依据。
        :raises ValueError: 超时非法或响应帧损坏。
        """
        return self._force_command(3, timeout=timeout)

    def get_force_status(self, timeout=1.0):
        """@brief 只读查询整臂模式、电流来源、六轴能力及最近请求结果。
        @param timeout 本次等待上限，单位s；超时不代表设备动作已撤销。
        @return 当前物理模式、能力和最近应用请求结果。

        不要求 CURRENT 或扭矩使能。返回的 request_id/result/phase 属于最近
        应用请求，可能仍为 ACCEPTED；查询自身不会完成或覆盖那个请求。

        :param timeout: 等待响应的正数秒，默认 1.0。
        :return: 状态字典；发送失败或超时返回 None。completed 仅在最近请求
            result=OK 且 phase=COMPLETED 时为 True，失败结果保留在字典内。
        :raises ValueError: 超时非法或响应帧损坏/版本不支持。
        """
        return self._force_exchange(0x20, force_protocol.request(0, 0), timeout)

    def hls_zero_calibration_status(self, timeout=1.0):
        """@brief 只读查询 HLS 永久调零状态，要求固件支持 03/01 版本1。
        @param timeout 本次等待上限，单位s；超时不代表设备动作已撤销。
        @return 当前永久零位能力、锁定和事务状态字典。

        返回状态字典；只有 completed=True 才确认六轴调零及 EEPROM 锁定完成。
        pre/post 原始位置必须结合各自有效掩码解释。无响应抛出
        ZeroCalibrationTimeout，帧损坏或不支持版本抛出 ValueError。
        查询不切模式、不改扭矩、不开始调零。
        """
        return zero_calibration_transaction.exchange(self, timeout)

    def hls_zero_calibrate(self, timeout=30.0):
        """@brief 永久修改整臂 HLS 零点；调用前必须人工确认 URDF 零姿态并可靠支撑。
        @param timeout 本次等待上限，单位s；超时不代表设备动作已撤销。
        @return 本次单次零位事务的终态字典，失败时不表示可自动重发。

        调用者必须事先显式设置 POSITION、关闭扭矩及电流输出；本方法不自动
        切模式或使能扭矩，硬件前置仍由固件检查。先查询支持及非忙/锁定状态，
        03/00只发送一次，然后等待新generation的六轴完成与锁定确认。
        返回终态字典，固件FAILED也返回字典且completed=False；串口发送不等于
        完成。超时抛ZeroCalibrationTimeout（含last_status），不能自动重试调零。
        前置拒绝或异常完成抛ZeroCalibrationError；任何退出均不自动恢复扭矩。
        """
        return zero_calibration_transaction.exchange(self, timeout, calibrate=True)

    def get_current_feedback(self, timeout=1.0, *, version=2):
        """@brief 只读请求最新六轴实测、请求和输出电流，不保存历史缓存。
        @param version 反馈版本2或3；3包含故障隔离与恢复状态。
        @param timeout 本次等待上限，单位s；超时不代表设备动作已撤销。
        @return 六轴实际反馈字典；正常通信超时时按接口返回空值。

        不要求 CURRENT 或扭矩使能。joints 按 ID1~ID6 排列，各电流字段单位
        为 A；position 为有符号计数，position_encoded 保留HLS寄存器原始编码。
        每圈4096计数；sample_timestamp_ms/sample_age_ms 为 ms。
        每轴 valid 为 False 或采样过期时，不应将数值当作有效实测零电流；
        requested_ampere/output_ampere 也不是测量值或实测力矩。
        output_ampere 是控制器限流/斜坡后的软件目标，按1mA封装；总线发送时
        还会量化为6.5mA/raw，不代表舵机寄存器具有1mA控制分辨率或已读回目标。

        :param timeout: 等待响应的正数秒，默认 1.0。
        :return: v2 反馈字典，含模式、故障、最近请求结果和六轴值；发送失败
            或超时返回 None。反馈中的 phase 可以为 ACCEPTED。
        :raises ValueError: 超时非法，响应损坏或固件只支持旧版反馈。
        """
        if version not in (2, 3):
            raise ValueError('反馈版本须为2或3')
        result = self._force_exchange(0x24, force_protocol.frame(0x24, bytes((version,))), timeout)
        if result is not None and result['version'] != version:
            raise ValueError('固件未提供请求的反馈版本')
        return result


    def clear_fault_isolation(self, timeout=3.0):
        """@brief 发送一次清除请求，由固件核验后恢复当前位置功能。
        @param timeout 等待终态的秒数；超时通过查询核对，不重发清除动作。
        @return status为no_fault、cleared、fault_present或recovery_failed，附原因和请求编号。
        @exception ValueError 超时参数无效。
        """
        import math
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or timeout <= 0:
            raise ValueError('恢复超时须为正数秒')
        names = ('recovery_failed', 'no_fault', 'cleared', 'fault_present', 'recovery_failed')
        messages = ('恢复结果尚未确认', '当前无故障', '故障隔离已清除，已恢复当前位置功能',
                    '故障仍存在，保持隔离', '恢复失败，需核对当前隔离状态')
        with self._force_transaction_lock:
            try:
                capability = self.get_current_feedback(timeout=min(timeout, 1.0), version=3)
            except (ValueError, OSError) as error:
                return dict(status='recovery_failed', message='隔离查询失败，清除请求未发送',
                            reason='INVALID' if isinstance(error, ValueError) else 'TRANSPORT',
                            detail=str(error), request_id=None, confirmed=False)
            if capability is None:
                return dict(status='recovery_failed', message='隔离查询未确认，清除请求未发送',
                            reason='UNCONFIRMED', request_id=None, confirmed=False)
            self._force_request_id = capability["request_id"]
            outcome = None
            try:
                outcome = self._force_command(9, timeout=timeout)
                snapshot = self.get_current_feedback(timeout=min(timeout, 1.0), version=3)
            except (ValueError, OSError) as error:
                return dict(status='recovery_failed', message='恢复响应未确认，请只读查询当前状态',
                            reason='INVALID' if isinstance(error, ValueError) else 'TRANSPORT',
                            detail=str(error), request_id=self._force_request_id, confirmed=False,
                            transaction=outcome, feedback=None)
            request_id = self._force_request_id
            if outcome is not None and outcome['result'] and (
                    snapshot is None or snapshot['clear_request_id'] != request_id):
                return dict(status='recovery_failed', message='固件拒绝了本次恢复请求',
                            reason=force_protocol.RESULT_NAMES[outcome['result']],
                            request_id=request_id, confirmed=True, transaction=outcome, feedback=snapshot)
            if snapshot is None or snapshot['clear_request_id'] != request_id or snapshot['clear_pending']:
                return dict(status='recovery_failed', message='恢复结果未确认，请只读查询当前状态',
                            reason='UNCONFIRMED', request_id=request_id, confirmed=False,
                            transaction=outcome, feedback=snapshot)
            result = snapshot['clear_result']
            return dict(status=names[result], message=messages[result],
                        reason=force_protocol.RESULT_NAMES[snapshot['clear_reason']],
                        reason_text=('成功', '参数错误', '固件不支持', '模式不符', '事务忙', '反馈过期', '模型不可用', '故障仍存在或核验失败')[snapshot['clear_reason']],
                        request_id=request_id, confirmed=result != 0,
                        transaction=outcome, feedback=snapshot)

    def select_gravity_profile(self, profile_id, timeout=3.0):
        """@brief 在 POSITION 且扭矩关闭时选择整臂重力模型，清理补偿状态。
        @param profile_id 板端重力模型编号，模型是否可用由固件判断。
        @param timeout 本次等待上限，单位s；超时不代表设备动作已撤销。
        @return 模型选择事务的实际终态，成功不等于扭矩已使能。
        @exception ValueError 当前接口的输入、状态或执行条件不满足时抛出；不据异常自动重放控制。

        选择本身不使能重力补偿。当前内置 ID1 为灵动，ID0 表示无模型，
        ID2 为 UR：默认候选关闭时不可用，显式试验构建可注册；未注册时返回 MODEL。
        候选可用不等于实机验收，也不开放未验收的 HOLD 轴。
        选择成功后仍需显式进入 CURRENT、使能扭矩并开启重力补偿。

        :param profile_id: 0~255 的整型模型编号，可用性由固件判断。
        :param timeout: 等待终态的正数秒，默认 3.0；ACCEPTED 不视为完成。
        :return: 终态字典（包括模式、忙或模型不可用等失败）；发送失败或
            超时返回 None。超时不保证板端未切换模型。
        :raises ValueError: 编号、超时非法或响应帧损坏。
        """
        if isinstance(profile_id, bool) or not isinstance(profile_id, int) or not 0 <= profile_id <= 255:
            raise ValueError("profile_id must be a byte")
        return self._force_command(4, bytes((profile_id,)), timeout)

    def get_gravity_model_identity(self, profile_id=3, timeout=1.0):
        """@brief 只读查询已编译模型和逐台配置摘要，并核对本次nonce。
        @param profile_id 模型编号，默认3。
        @param timeout 响应等待秒数。
        @return 模型可用状态及两个SHA256摘要。
        """
        return gravity_handover.query_model_identity(self,profile_id,timeout)

    def handover_gravity_compensation(self, enabled, expected_model_sha256,
                                     expected_config_sha256, timeout=1.0, *, expected_mount='current'):
        """@brief 单次请求独立试验固件的位置与重力带载接管。
        @param enabled 为真进入重力，为假返回位置保持。
        @param expected_model_sha256 冻结候选模型摘要。
        @param expected_config_sha256 配套逐台配置摘要。
        @param timeout 请求终态等待秒数，超时后需只读核对原事务。
        @param expected_mount 与冻结候选一致的安装标志，默认current。
        @return 控制器实际终态，失败保留结果码，超时返回空值。
        """
        return gravity_handover.handover_gravity(self,enabled,expected_model_sha256,
                                                expected_config_sha256,timeout,
                                                expected_mount=expected_mount)

    def select_teleop_source(self, timeout=3.0):
        """@brief 在整臂 CURRENT 下显式选择 TELEOP 电流源。
        @param timeout 本次等待上限，单位s；超时不代表设备动作已撤销。
        @return 电流来源切换事务终态，仍需显式管理扭矩使能。

        固件先将原来源输出归零，再按遥操链路的独立样本超时规则输出；
        不隐式切换物理模式或使能扭矩，实际输出仍需 torque_on。

        :param timeout: 等待来源切换终态的正数秒，默认 3.0；
            ACCEPTED 不视为完成。
        :return: 终态字典（含模式/反馈/故障等失败）；发送失败或超时返回
            None。超时不保证原电流来源仍有效。
        :raises ValueError: 超时非法或响应帧损坏。
        """
        return self._force_command(5, timeout=timeout)


    def set_gravity_compensation(self, enabled: bool, timeout: float = 1.0) -> Optional[Dict]:
        """@brief 手动开启或关闭 STM32 板端重力补偿。
        @param enabled 期望的扭矩使能读回状态。
        @param timeout 本次等待上限，单位s；超时不代表设备动作已撤销。
        @return 重力来源状态字典，可能仍为PENDING，须继续核验。

        先显式调用 set_control_mode("current") 并确认 completed；开启还要求
        当前模型标定有效，实际输出需显式使能扭矩。此命令选择或清除整臂
        重力电流源，SDK 不直接向单个 HLS 舵机写补偿电流。

        :param enabled: True 开启补偿，False 清零并保留电流模式。
        :param timeout: 等待此兼容接口响应的正数秒，默认 1.0。
        :return: 状态字典（含失败），可能仍处于 PENDING，不能据响应到达
            推断已完成；应继续查询 get_gravity_compensation_status。
            超时或发送失败时返回 None。
        :raises ValueError: 超时非法或响应帧损坏。
        """
        return self._gravity_compensation_transaction(
            self.GRAVITY_COMP_ACTION_ENABLE if enabled else self.GRAVITY_COMP_ACTION_DISABLE,
            timeout,
        )

    def get_gravity_compensation_status(self, timeout: float = 1.0) -> Optional[Dict]:
        """@brief 只读获取板端补偿状态和 ID2/ID3/ID5 输出电流（raw，0.0065 A/LSB）。
        @param timeout 本次等待上限，单位s；超时不代表设备动作已撤销。
        @return 兼容重力状态；raw电流字段是输出而非实测。

        此兼容接口的电流不是测量值；六轴实测电流使用 get_current_feedback。
        timeout 为正数秒；返回状态字典（可能 PENDING 或失败），超时或发送
        失败返回 None。非法超时或损坏响应抛出 ValueError。
        """
        return self._gravity_compensation_transaction(
            self.GRAVITY_COMP_ACTION_GET_STATUS,
            timeout,
        )

    def preview_gravity_compensation(self, timeout: float = 1.0) -> Optional[Dict]:
        """@brief 只计算板端模型结果，不切换模式、不向舵机写电流。
        @param timeout 本次等待上限，单位s；超时不代表设备动作已撤销。
        @return 只计算的参考模型输出、位置和兼容电流字段。

        返回本次参与计算的 position、q2/q3/q5、tau2/tau3/tau5 和理论电流。
        position 为编码器原始值，q 单位 rad，tau 单位 N·m；兼容字段
        current_id2/3/5 单位 raw（0.0065 A/LSB），不是实测电流。timeout 为
        正数秒；返回预览字典（含模型不可用等失败），发送失败或超时返回
        None。非法超时或损坏响应抛出 ValueError。
        """
        return self._gravity_compensation_transaction(
            self.GRAVITY_COMP_ACTION_PREVIEW_MODEL,
            timeout,
        )


    def _gravity_compensation_transaction(self,
                                          action: int,
                                          timeout: float) -> Optional[Dict]:
        from .product_identity import require_product_request
        info = getattr(self.serial_comm, 'version_info', None) or {}
        require_product_request(info.get('serial_number'), self._build_gravity_compensation_frame(action),
                                firmware_version=info.get('firmware_version') or info.get('version'))
        with self._force_transaction_lock:
            if not math.isfinite(timeout) or timeout <= 0:
                raise ValueError("timeout must be positive")

            was_update_thread_running = self.is_update_thread_running()
            if was_update_thread_running:
                self.stop_update_thread()

            try:
                if hasattr(self.serial_comm, "_rx_buffer"):
                    self.serial_comm._rx_buffer.clear()
                if getattr(self.serial_comm, "serial_port", None) is not None:
                    self.serial_comm.serial_port.reset_input_buffer()

                frame = self._build_gravity_compensation_frame(action)
                if not self.serial_comm.send_data(frame):
                    return None

                deadline = time.monotonic() + timeout
                while time.monotonic() < deadline:
                    response = self.serial_comm.read_frame()
                    if response is None:
                        time.sleep(0.002)
                        continue
                    if (len(response) < 7 or response[1] != self.CMD_JOINT
                            or response[2] != self.FUNC_ADVANCED_CURRENT_CONTROL):
                        continue
                    if response[4] != action:
                        continue
                    return self._parse_gravity_compensation_response(response)

                logger.warning("Timed out waiting for gravity compensation response")
                return None
            finally:
                if was_update_thread_running and self.serial_comm.is_connected():
                    self.start_update_thread()

    def _build_gravity_compensation_frame(self, action: int) -> List[int]:
        """构建 AA 06 21 01 action crc FF 板端重力补偿协议帧。"""
        if action not in (
            self.GRAVITY_COMP_ACTION_DISABLE,
            self.GRAVITY_COMP_ACTION_ENABLE,
            self.GRAVITY_COMP_ACTION_GET_STATUS,
            self.GRAVITY_COMP_ACTION_PREVIEW_MODEL,
        ):
            raise ValueError(f"Unsupported gravity compensation action: {action}")

        frame = [
            self.FRAME_HEADER,
            self.CMD_JOINT,
            self.FUNC_ADVANCED_CURRENT_CONTROL,
            0x01,
            action,
            0x00,
            self.FRAME_FOOTER,
        ]
        frame[-2] = self.serial_comm.calculate_checksum(frame[1:-2])
        return frame

    def _parse_gravity_compensation_response(self, frame: List[int]) -> Dict:
        if (len(frame) < 15 or frame[1] != self.CMD_JOINT
                or frame[2] != self.FUNC_ADVANCED_CURRENT_CONTROL):
            raise ValueError("Invalid gravity compensation response frame")

        force_protocol.payload(frame, self.FUNC_ADVANCED_CURRENT_CONTROL)
        action = frame[4]
        payload_length = frame[3]
        state = frame[5]
        fault = frame[6]
        current_id2, current_id3, current_id5 = struct.unpack_from("<hhh", bytes(frame), 7)
        result = {
            "action": action,
            "control": action,
            "state": state,
            "state_name": self.GRAVITY_COMP_STATE_NAMES.get(state, f"UNKNOWN({state})"),
            "fault": fault,
            "fault_name": self.GRAVITY_COMP_FAULT_NAMES.get(fault, f"UNKNOWN({fault})"),
            "current_id2": current_id2,
            "current_id3": current_id3,
            "current_id5": current_id5,
        }

        if action == self.GRAVITY_COMP_ACTION_PREVIEW_MODEL:
            if payload_length != 45 or len(frame) != 51:
                raise ValueError("Invalid gravity compensation preview response length")
            unpacked = struct.unpack_from("<6Hffffff", bytes(frame), 13)
            result.update({
                "positions": list(unpacked[:6]),
                "q2": unpacked[6],
                "q3": unpacked[7],
                "q5": unpacked[8],
                "tau2": unpacked[9],
                "tau3": unpacked[10],
                "tau5": unpacked[11],
            })
        elif payload_length != 9:
            raise ValueError("Invalid gravity compensation status response length")

        return result


    def _build_joint_frame(self,
                           joint_angles: Optional[List[float]] = None,
                           gripper_value: Optional[float] = None,
                           speed_deg_s: Union[int, float, List[float], np.ndarray] = 10,
                           gripper_speed_deg_s: Optional[float] = None) -> List[int]:
        # 6 joints * 4 bytes (value + speed) + 1 gripper * 4 bytes (value + speed) = 28 bytes
        """
        Build combined joint + gripper + speed control frame (CMD=0x06, FUNC=0x03)

        :param joint_angles: Optional angle list (radians) for 6 joints. If None, keeps current joints (or zeros if state unavailable)
        :param gripper_value: Optional gripper value (0-1000). If None, keeps current gripper
        :param speed_deg_s: Speed in degrees per second. Can be int/float (same for all joints) or list/array (per-joint speeds, 4.39-439.45 deg/s)
        :param gripper_speed_deg_s: Gripper speed in degrees per second. If None, uses default 5500 ticks/s (≈483.4 deg/s)
        :return: Frame byte list
        """
        DATA_LENGTH = 0x1C
        FRAME_SIZE = 1 + 1 + 1 + 1 + DATA_LENGTH + 1 + 1  # header + cmd + func + len + data + checksum + footer

        # Create frame
        frame = [0] * FRAME_SIZE
        frame[0] = self.FRAME_HEADER  # 0xAA
        frame[1] = self.CMD_JOINT     # 0x06
        frame[2] = 0x03               # Function code
        frame[3] = DATA_LENGTH        # Data length: 0x1C (28 bytes)
        frame[-1] = self.FRAME_FOOTER  # 0xFF

        data_start = 4

        # Get current state for optional values
        current_state = self.data_parser.get_joint_state()
        if joint_angles is None:
            if current_state and current_state.angles:
                effective_joints = current_state.angles
            else:
                # Default to zero if no current state available
                effective_joints = [0.0] * self.joint_count
        else:
            if len(joint_angles) != self.joint_count:
                logger.error(f"Incorrect joint count: need {self.joint_count}, got {len(joint_angles)}")
                # Fall back to current or zeros to avoid crashing
                if current_state and current_state.angles:
                    effective_joints = current_state.angles
                else:
                    effective_joints = [0.0] * self.joint_count
            else:
                effective_joints = joint_angles

        # Handle speed_deg_s: can be int/float (uniform) or list/array (per-joint)
        if isinstance(speed_deg_s, (int, float)):
            # Uniform speed for all joints
            speed_hw_values = [self._value_to_hardware_value_speed(speed_deg_s)] * 6
        elif isinstance(speed_deg_s, (list, np.ndarray)):
            # Per-joint speeds
            speed_list = list(speed_deg_s) if isinstance(speed_deg_s, np.ndarray) else speed_deg_s
            if len(speed_list) != 6:
                logger.error(f"Incorrect speed list length: need 6, got {len(speed_list)}, using first value for all joints")
                speed_hw_values = [self._value_to_hardware_value_speed(speed_list[0])] * 6
            else:
                speed_hw_values = [self._value_to_hardware_value_speed(s) for s in speed_list]
        else:
            logger.error(f"Invalid speed_deg_s type: {type(speed_deg_s)}, using default 10 deg/s")
            speed_hw_values = [self._value_to_hardware_value_speed(10)] * 6

        for joint_idx in range(6):
            angle_rad = effective_joints[joint_idx]
            hardware_value = self._rad_to_hardware_value(angle_rad)
            # print(f"hardware_value_target: {hardware_value}")
            offset = data_start + joint_idx * 4
            frame[offset] = hardware_value & 0xFF              # low byte
            frame[offset + 1] = (hardware_value >> 8) & 0xFF   # high byte
            frame[offset + 2] = speed_hw_values[joint_idx] & 0xFF
            frame[offset + 3] = (speed_hw_values[joint_idx] >> 8) & 0xFF

        # Gripper value and speed (4 bytes: 2 bytes value, 2 bytes speed)
        gripper_offset = data_start + 6 * 4
        if gripper_value is not None:
            gripper_hw_value = int(max(0, min(1000, gripper_value)))
        else:
            if current_state and current_state.gripper is not None:
                gripper_hw_value = int(max(0, min(1000, current_state.gripper)))
            else:
                gripper_hw_value = 1000  # Default middle position

        # Handle gripper speed: convert from deg/s to ticks/s, default is 5500 ticks/s
        if gripper_speed_deg_s is not None:
            gripper_speed_hw_value = self._gripper_speed_deg_s_to_ticks(gripper_speed_deg_s)
        else:
            # Default: 5500 ticks/s (≈483.4 deg/s)
            gripper_speed_hw_value = self.DEFAULT_GRIPPER_SPEED_TICKS

        frame[gripper_offset] = gripper_hw_value & 0xFF
        frame[gripper_offset + 1] = (gripper_hw_value >> 8) & 0xFF
        frame[gripper_offset + 2] = gripper_speed_hw_value & 0xFF
        frame[gripper_offset + 3] = (gripper_speed_hw_value >> 8) & 0xFF
        frame[-2] = self.serial_comm.calculate_checksum(frame[1:-2])

        if self.debug_mode:
            angle_deg = [round(angle * self.RAD_TO_DEG, 2) for angle in effective_joints]
            if isinstance(speed_deg_s, (int, float)):
                speed_str = f"{speed_deg_s} deg/s (uniform)"
            else:
                speed_str = f"{speed_deg_s} deg/s (per-joint)"
            default_gripper_speed_deg_s = self._gripper_speed_ticks_to_deg_s(self.DEFAULT_GRIPPER_SPEED_TICKS)
            gripper_speed_str = f"{gripper_speed_deg_s} deg/s" if gripper_speed_deg_s is not None else f"{self.DEFAULT_GRIPPER_SPEED_TICKS} ticks/s (≈{default_gripper_speed_deg_s:.1f} deg/s, default)"
            logger.debug(f"Send combined frame - joints (deg): {angle_deg}, gripper: {gripper_value}, joint speeds: {speed_str}, gripper speed: {gripper_speed_str}")

        return frame

    def _rad_to_hardware_value(self, angle_rad: float) -> int:
        # Range check in radians
        """
        Convert radians to hardware value (0-4095)

        :param angle_rad: Angle (radians)
        :return: Hardware value (0-4095)
        """
        if angle_rad < -math.pi or angle_rad > math.pi:
            logger.warning(f"Angle out of range: {angle_rad:.2f} rad, will be clipped")
            angle_rad = max(-math.pi, min(math.pi, angle_rad))

        value = int((angle_rad + math.pi) / (2 * math.pi) * 4096)

        return max(0, min(4095, value))

    def _value_to_hardware_value_speed(self, speed_deg_s: Union[int, float]) -> int:
        # Hardware speed range: 50-5000 ticks/s (step 50)
        """
        Converts speed from degrees per second to hardware value (50-5000, step 50).
        Mapping: 360 deg/s = 4096 ticks/s, so 50 ticks/s ≈ 4.39 deg/s, 5000 ticks/s ≈ 439.45 deg/s.

        :param speed_deg_s: The desired speed in degrees per second (4.39-439.45, required range)
        :return: A corresponding raw integer speed value (50-5000, multiple of 50)
        """
        MIN_HARDWARE_VALUE = 50
        MAX_HARDWARE_VALUE = 5000
        STEP_SIZE = 50

        # Known mapping: 360 deg/s = 4096 ticks/s
        # Calculate speed range based on hardware range
        # Ratio: 360 / 4096 = 0.087890625 deg/(tick/s)
        DEG_PER_TICK_PER_SEC = 360.0 / 4096.0
        MIN_SPEED_DEG_S = MIN_HARDWARE_VALUE * DEG_PER_TICK_PER_SEC  # ≈ 4.39 deg/s
        MAX_SPEED_DEG_S = MAX_HARDWARE_VALUE * DEG_PER_TICK_PER_SEC  # ≈ 439.45 deg/s

        # Validate and clip speed to required range
        if speed_deg_s < MIN_SPEED_DEG_S:
            logger.warning(f"Speed below range: {speed_deg_s} deg/s (min {MIN_SPEED_DEG_S:.2f}), will be clipped to {MIN_SPEED_DEG_S:.2f}")
            speed_deg_s = MIN_SPEED_DEG_S
        elif speed_deg_s > MAX_SPEED_DEG_S:
            logger.warning(f"Speed above range: {speed_deg_s} deg/s (max {MAX_SPEED_DEG_S:.2f}), will be clipped to {MAX_SPEED_DEG_S:.2f}")
            speed_deg_s = MAX_SPEED_DEG_S

        # Convert deg/s to ticks/s using the known ratio
        hardware_value = speed_deg_s / DEG_PER_TICK_PER_SEC

        # Round to nearest multiple of 50
        hardware_value = round(hardware_value / STEP_SIZE) * STEP_SIZE
        logger.debug(f"Speed: {speed_deg_s} deg/s, Hardware value: {hardware_value}")

        return max(MIN_HARDWARE_VALUE, min(MAX_HARDWARE_VALUE, int(hardware_value)))

    def _gripper_speed_deg_s_to_ticks(self, speed_deg_s: float) -> int:
        # Known mapping: 360 deg/s = 4096 ticks/s
        """
        Converts gripper speed from degrees per second to hardware ticks/s.
        Mapping: 360 deg/s = 4096 ticks/s.
        No step size restriction for gripper speed.

        :param speed_deg_s: Gripper speed in degrees per second
        :return: Hardware speed value in ticks/s
        """
        DEG_PER_TICK_PER_SEC = 360.0 / 4096.0
        hardware_value = speed_deg_s / DEG_PER_TICK_PER_SEC
        return int(round(hardware_value))

    def _gripper_speed_ticks_to_deg_s(self, speed_ticks: int) -> float:
        # Known mapping: 360 deg/s = 4096 ticks/s
        """
        Converts gripper speed from hardware ticks/s to degrees per second.
        Mapping: 360 deg/s = 4096 ticks/s.

        :param speed_ticks: Gripper speed in ticks/s
        :return: Speed in degrees per second
        """
        DEG_PER_TICK_PER_SEC = 360.0 / 4096.0
        return speed_ticks * DEG_PER_TICK_PER_SEC
