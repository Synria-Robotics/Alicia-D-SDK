## @file
## @brief 共享串口锁及请求关联的力控事务。
"""电流事务模块：显式接收串口、共享锁及后台读取生命周期，独占收发并等待终态。"""
import math
import time
from . import force_protocol, hold_protocol

class CurrentTransaction:
    """@brief 串口排他事务、响应核验及后台读取生命周期管理器。

    serial_comm 提供 discard_input/send_data/read_frame/is_connected；lock 必须与调用方的
    请求编号分配、旧重力补偿事务共用同一个 RLock，允许分配编号后重入。
    三个回调分别查询、停止、启动后台读取器；驱动负责提供动态方法查找，
    使初始化后的线程方法替换仍生效。请求编号仍由驱动在共享锁内分配。
    """

    def __init__(self, serial_comm, lock, reader_is_running, stop_reader, start_reader):
        self.serial_comm = serial_comm
        self._lock = lock
        self._reader_is_running = reader_is_running
        self._stop_reader = stop_reader
        self._start_reader = start_reader

    def exchange(self, function, outgoing, timeout, expected_id=None):
        """@brief 独占串口校验响应，并等待指定事务实际完成或失败。
        @param function 被调用的业务函数或协议功能编号，具体语义由本接口确定。
        @param outgoing 待发送的完整协议帧。
        @param timeout 本次等待上限，单位s；超时不代表设备动作已撤销。
        @param expected_id 期望匹配的请求编号；为空时使用查询语义。
        @return 匹配本次请求的响应字典；不把已接收状态当成动作完成。
        @exception ValueError 当前接口的输入、状态或执行条件不满足时抛出；不据异常自动重放控制。

        ``timeout`` 为正数秒；写请求收到 ACCEPTED 后仍以 25 ms 周期查询，
        直到匹配 expected_id 的终态。查询不等待上次事务完成。返回状态字典
        （包括固件失败结果），发送失败或超时返回 None；非法帧抛出 ValueError。
        事务期间暂停后台读取线程，并在连接仍有效时恢复。
        """
        if isinstance(timeout, bool) or not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("timeout must be positive")
        with self._lock:
            running = self._reader_is_running()
            if running:
                self._stop_reader()
            try:
                self.serial_comm.discard_input()
                if not self.serial_comm.send_data(outgoing):
                    return None
                deadline = time.monotonic() + timeout
                poll_at = time.monotonic() + 0.025
                while time.monotonic() < deadline:
                    response = self.serial_comm.read_frame()
                    if response is not None and len(response) >= 6 and bytes(response[1:3]) == bytes((6, function)):
                        parsed = {0x20: force_protocol.status, 0x22: hold_protocol.status, 0x24: force_protocol.feedback}[function](response)
                        if expected_id is None or parsed["request_id"] == expected_id:
                            if expected_id is None or parsed["phase"] != 1:
                                return parsed
                    if expected_id is not None and time.monotonic() >= poll_at:
                        if not self.serial_comm.send_data((hold_protocol.query(expected_id) if function == 0x22 else force_protocol.request(0, expected_id))):
                            return None
                        poll_at = time.monotonic() + 0.025
                    time.sleep(0.002)
                return None
            finally:
                if running and self.serial_comm.is_connected():
                    self._start_reader()

