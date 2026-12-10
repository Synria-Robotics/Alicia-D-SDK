## @file
## @brief 串口连接、身份验证及增量帧接收。
# Copyright (c) 2025 Synria Robotics Co., Ltd.
# Licensed under the MIT License.
#
# Author: Synria Robotics Team
# Website: https://synriarobotics.ai

import binascii
import serial
import platform
import serial.tools.list_ports
import time
import os
from typing import List, Optional, Tuple
import threading
from datetime import datetime
# from PyCRC.CRC32 import CRC32
import getpass
from alicia_d_sdk.utils.logger import logger
from .product_identity import require_product_request
READ_LENGTH = 50
DEFAULT_LENGTH = 6


class CRC32:
    @staticmethod
    def calculate(data):
        if isinstance(data, str):
            data = data.encode()
        return binascii.crc32(data) & 0xffffffff

class SerialComm:
    """Robot arm serial communication module"""

    PLATFORM_PRIORITIES = {
        "Darwin": ["cu.wchusbserial", "cu.SLAB_USBtoUART", "cu.usbserial", "cu.usbmodem", "ttyUSB", "COM"],
        "Linux": ["ttyUSB", "ttyACM", "ttyCH343USB", "ttyCH341USB", "cu.wchusbserial",
                  "cu.SLAB_USBtoUART", "cu.usbserial", "cu.usbmodem", "COM"],
        "Windows": ["COM", "ttyUSB", "cu.usbserial", "cu.usbmodem"]
    }

    def __init__(self, port: str = "", timeout: float = 1.0, debug_mode: bool = False, lock: Optional[threading.Lock] = None):
        """
        :param port: Serial port name, leave empty to auto-search
        :param timeout: Timeout in seconds
        :param debug_mode: Whether to enable debug mode
        :param lock: Optional thread lock, auto-created if not provided
        """
        self.port_name = port
        self.timeout = timeout
        self.baudrate = 1000000
        self.debug_mode = debug_mode
        self.serial_port = None
        self._has_connected = False
        self.last_log_time = 0
        self._last_print_time = 0
        self._lock = lock if lock is not None else threading.Lock()
        self._stats_lock = threading.RLock()
        self._rx_buffer = bytearray()
        self._frames_processed = 0
        self._frames_dropped = 0

    def __del__(self):
        """Destructor, ensure serial port is closed"""
        self.disconnect()

    def connect(self) -> bool:
        """Connect to a verified D-series device.

        :return: True when the selected port and device identity are verified.
        Reconnects require the same port and serial number.
        """
        from .connection_discovery import open_d_series, ConnectionDiscoveryError
        if self.is_connected():
            return True
        try:
            result = open_d_series(
                getattr(self, '_selected_port', None) or self.port_name,
                baudrate=self.baudrate, timeout=self.timeout,
                required_firmware=getattr(self, 'required_firmware', None),
                serial_number=getattr(self, 'expected_serial_number', None),
                debug=self.debug_mode,
                identity_validator=getattr(self, 'identity_validator', None))
            self.serial_port = result.serial_port
            self._has_connected = True
            self.last_connection_error = None
            self._selected_port = result.port
            self.expected_serial_number = result.identity['serial_number']
            self.version_info = result.identity
            with self._stats_lock:
                self._rx_buffer.clear()
            return True
        except ConnectionDiscoveryError as error:
            self.last_connection_error = error
            return False

    def disconnect(self):
        """Disconnect serial port connection"""
        if self.serial_port and self.serial_port.is_open:
            self.serial_port.close()
            logger.info("Serial port closed")

    def is_connected(self) -> bool:
        """Check if serial port is connected and open"""
        return self.serial_port is not None and self.serial_port.is_open

    def find_serial_port(self) -> str:
        """Return the explicit port or the first discovered port candidate.

        Device identity is verified by connect().
        """
        from .connection_discovery import candidate_ports, normalize_port
        if self.port_name:
            return normalize_port(self.port_name)
        ports = candidate_ports()
        return ports[0] if ports else ''

    def send_data(self, data: List[int]) -> bool:
        """Send data under the serial lock.

        :param data: Data to send.
        :return: True if sent. Initial use may connect; a lost connection never replays the command.
        """
        with self._lock:
            try:
                if not self.serial_port or not self.serial_port.is_open:
                    if self.serial_port is None and not self._has_connected:
                        if not self.connect():
                            return False
                    else:
                        logger.warning("串口已断开；请显式重新连接，不自动重放控制指令")
                        return False

                # Convert to byte array
                info = getattr(self, 'version_info', None) or {}
                try:
                    require_product_request(info.get('serial_number'), data,
                                            firmware_version=info.get('firmware_version') or info.get('version'))
                except ValueError as error:
                    logger.warning(str(error))
                    return False
                data_bytes = bytes(data)
                # self._hex_print("data_bytes", data_bytes)
                # Write data
                bytes_written = self.serial_port.write(data_bytes)
                time.sleep(0.001)  # 必须 0.001， Mac上158hz
                try:
                    self.serial_port.flush()
                except Exception:
                    print("flush error")
                    pass

                if bytes_written != len(data):
                    logger.warning(f"Only wrote {bytes_written} bytes, should be {len(data)} bytes")
                    return False

                if self.debug_mode:
                    self._hex_print("Send data", data)

                return True

            except Exception as e:
                logger.error(f"Exception sending data: {str(e)}")
                return False

    def discard_input(self):
        """@brief 清除已积压的系统输入和帧解析缓存，不发送命令或切换握手线。
        @return 无返回值；结果通过记录、事件或异常传递。

        调用方须先停止后台读取器并独占事务。不会取消设备中已经接受的动作，
        也不能为缺少查询nonce的旧协议提供迟到响应的完整关联保证。
        """
        with self._lock:
            if self.serial_port and self.serial_port.is_open:
                self.serial_port.reset_input_buffer()
            with self._stats_lock:
                self._rx_buffer.clear()

    def read_frame(self) -> Optional[List[int]]:
        """@brief 先取缓存中的完整帧，不足时读取最多80字节后再解析。
        @return 校验通过的单帧列表；连接关闭或尚不完整时为None。
        """
        try:
            if not self.serial_port or not self.serial_port.is_open:
                return None

            frame = self._take_buffered_frame()
            if frame is not None:
                return frame

            available_bytes = self.serial_port.in_waiting
            if available_bytes <= 0:
                return None

            incoming = self.serial_port.read(min(available_bytes, 80))
            with self._stats_lock:
                self._rx_buffer.extend(incoming)
            return self._take_buffered_frame()
        except (OSError, AttributeError) as e:
            if getattr(e, 'errno', None) == 9:
                return None
            logger.error(f"Exception reading data: {str(e)}")
            return None
        except Exception as e:
            logger.error(f"Exception reading data: {str(e)}")
            return None

    def _take_buffered_frame(self) -> Optional[List[int]]:
        """@brief 在独立统计锁内重同步并取出一帧，不获取调用方串口锁。
        @return 完整合法帧，或等待更多字节时的None。
        """
        with self._stats_lock:
            while len(self._rx_buffer) >= DEFAULT_LENGTH:
                if self._rx_buffer[0] != 0xAA:
                    del self._rx_buffer[0]
                    continue
                if self.debug_mode:
                    print(f" Buffer size: {len(self._rx_buffer)} bytes, first bytes: {self._rx_buffer[:min(12, len(self._rx_buffer))]}")
                frame_length = self._rx_buffer[3] + DEFAULT_LENGTH
                if len(self._rx_buffer) < frame_length:
                    return None

                candidate = self._rx_buffer[:frame_length]
                if candidate[-1] != 0xFF:
                    self._frames_dropped += 1
                    del self._rx_buffer[0]
                    continue
                if not self._serial_data_check(candidate):
                    self._frames_dropped += 1
                    logger.warning(f"CRC Error. Raw: {' '.join(f'{b:02X}' for b in candidate)}")
                    del self._rx_buffer[0]
                    continue

                del self._rx_buffer[:frame_length]
                self._frames_processed += 1
                return list(candidate)
            return None

    def _serial_data_check(self, frame: bytearray) -> bool:
        """
        Verify CRC8 checksum using specific robot algorithm.
        Frame: [AA] [Cmd] [Func] [Len] [Data...] [CRC] [FF]
        """
        received_checksum = frame[-2]
        # Payload includes Cmd, Func, Len, and Data (everything between Header and CRC)
        payload_to_check = frame[1:-2]

        calculated_checksum = self.calculate_checksum(payload_to_check)
        return received_checksum == calculated_checksum

    def calculate_checksum(self, data) -> int:
        """
        Use CRC-32 and only use the last 8 bits by pycrc
        """
        crc_calculator = CRC32()
        crc = crc_calculator.calculate(bytes(data))
        return crc & 0xFF

    def get_processing_stats(self) -> dict:
        """@brief 读取本对象累计的合法帧、坏候选及当前缓存字节数。
        @return 原三个整数字段；frames_dropped不代表设备实际丢包数。
        """
        with self._stats_lock:
            return {
                "frames_processed": self._frames_processed,
                "frames_dropped": self._frames_dropped,
                "buffer_size": len(self._rx_buffer)
            }

    def _prefer_cu_port(self, port: str) -> str:
        """Convert macOS tty.* to cu.* if available"""
        if '/dev/tty.' in port:
            cu_candidate = port.replace('/dev/tty.', '/dev/cu.')
            if os.path.exists(cu_candidate) and os.access(cu_candidate, os.R_OK | os.W_OK):
                logger.info(f"Detected macOS port {port}, switching to {cu_candidate} for writing")
                return cu_candidate
        return port

    def _initialize_serial_port(self):
        """Initialize serial port buffers and handshake lines"""
        self.serial_port.reset_input_buffer()
        self.serial_port.reset_output_buffer()
        self.serial_port.setDTR(True)  # Some controllers ignore TX when DTR is low
        self.serial_port.setRTS(False)

    def _normalize_device_name(self, device_name: str, should_log: bool = False) -> str:
        # Windows: add prefix for COM ports > 9
        """Normalize device name for Windows COM port and Linux path"""
        if platform.system() == "Windows" and device_name.startswith("COM"):
            try:
                port_num = int(device_name[3:])
                if port_num > 9 and not device_name.startswith("\\\\.\\"):
                    device_name = f"\\\\.\\{device_name}"
                    if should_log:
                        logger.info(f"Windows COM port number greater than 9, add prefix: {device_name}")
            except ValueError:
                pass

        # Linux: ensure /dev/ prefix
        if platform.system() == "Linux" and not device_name.startswith("/dev/"):
            if device_name.startswith(("tty", "cu")):
                device_name = f"/dev/{device_name}"

        return device_name

    def _check_serial_permissions(self, device_name: str) -> Tuple[bool, Optional[str]]:
        """Check serial port device permissions

        :param device_name: Device name to check
        :return: Tuple of (has_permission, error_message)
        """
        if platform.system() == "Windows":
            return True, None

        if not os.path.exists(device_name):
            return False, f"Device {device_name} does not exist"

        if not os.access(device_name, os.R_OK | os.W_OK):
            current_user = getpass.getuser()
            system = platform.system()
            solutions = {
                "Linux": (
                    f"  1. Add user '{current_user}' to dialout group:\n"
                    f"     sudo usermod -a -G dialout {current_user}\n"
                    f"  2. Log out and log back in, or run: newgrp dialout\n"
                    f"  3. Or temporarily use: sudo chmod 666 {device_name}\n"
                ),
                "Darwin": (
                    f"  1. Add user '{current_user}' to dialout or uucp group\n"
                    f"  2. Or temporarily use: sudo chmod 666 {device_name}\n"
                )
            }
            solution = solutions.get(system, f"  Temporarily use: sudo chmod 666 {device_name}\n")
            return False, f"Insufficient permissions: Cannot access serial port device {device_name}\nSolution:\n{solution}"

        return True, None

    def _is_device_accessible(self, device_name: str) -> bool:
        """Check if device exists and is accessible"""
        if platform.system() == "Windows" and device_name.startswith(("COM", "\\\\.\\COM")):
            return True
        if not os.path.exists(device_name):
            return False
        # Permission check is done in connect() for detailed error messages
        has_permission, error_msg = self._check_serial_permissions(device_name)
        if not has_permission and error_msg and self.debug_mode:
            logger.warning(error_msg)
        return True

    def _hex_print(self, title: str, data: List[int]):
        hex_buf = ' '.join(f"{b:02X}" for b in data)
        logger.info(f"{title}: {hex_buf}")
