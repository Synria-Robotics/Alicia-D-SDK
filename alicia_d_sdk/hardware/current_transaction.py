## @file
## @brief 共享串口锁及请求关联的力控事务。
"""独占收发并等待终态；记录失败不得把已发送目标误报为未发送。"""
import math
import time
from . import force_protocol, hold_protocol
from .product_identity import require_product_request


class TraceRecordingError(RuntimeError):
    """@brief 收发记录失败，携带已发送帧和已知事务结果；不得据此重发。
    @param message 记录失败原因。
    @param outgoing 已发出的请求帧。
    @param transaction_result 已取得终态；超时或后续发送失败时为None。
    """

    def __init__(self, message, outgoing, transaction_result):
        super().__init__(message)
        self.command_sent = True
        self.outgoing = tuple(outgoing)
        self.transaction_result = transaction_result


class CurrentTransaction:
    """@brief 串口排他事务与后台读取生命周期管理器，使用驱动共享RLock。"""

    def __init__(self, serial_comm, lock, reader_is_running, stop_reader, start_reader):
        self.serial_comm = serial_comm
        self._lock = lock
        self._reader_is_running = reader_is_running
        self._stop_reader = stop_reader
        self._start_reader = start_reader

    def exchange(self, function, outgoing, timeout, expected_id=None, *, trace=None):
        """@brief 独占串口等待匹配请求终态，记录错误在等待结束后报告。
        @param function 协议功能编号。
        @param outgoing 待发送的完整帧。
        @param timeout 等待秒数，必须为正数。
        @param expected_id 本次请求编号；为空时使用只读查询语义。
        @param trace 可选真实收发回调；首个记录错误后停止调用回调。
        @return 匹配终态或None；记录失败抛TraceRecordingError并保留已知结果。
        @exception ValueError 超时或回调参数非法、响应损坏时抛出。
        """
        if isinstance(timeout, bool) or not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("timeout must be positive")
        if trace is not None and not callable(trace):
            raise ValueError("trace must be callable")
        info = getattr(self.serial_comm, 'version_info', None) or {}
        require_product_request(info.get('serial_number'), outgoing,
                                firmware_version=info.get('firmware_version') or info.get('version'))
        trace_errors = []

        def record(direction, frame):
            if trace is not None and not trace_errors:
                try:
                    trace(direction, list(frame))
                except Exception as error:
                    trace_errors.append(f"{direction}: {type(error).__name__}: {error}")

        def finish(result):
            if trace_errors:
                raise TraceRecordingError(trace_errors[0], outgoing, result)
            return result

        with self._lock:
            running = self._reader_is_running()
            if running:
                self._stop_reader()
            try:
                self.serial_comm.discard_input()
                if not self.serial_comm.send_data(outgoing):
                    return None
                record('tx', outgoing)
                deadline = time.monotonic() + timeout
                poll_at = time.monotonic() + 0.025
                while time.monotonic() < deadline:
                    response = self.serial_comm.read_frame()
                    if response is not None:
                        record('rx', response)
                    if response is not None and len(response) >= 6 and bytes(response[1:3]) == bytes((6, function)):
                        parsed = {0x20: force_protocol.status, 0x22: hold_protocol.status, 0x24: force_protocol.feedback}[function](response)
                        if expected_id is None or parsed["request_id"] == expected_id:
                            if expected_id is None or parsed["phase"] != 1:
                                return finish(parsed)
                    if expected_id is not None and time.monotonic() >= poll_at:
                        query = hold_protocol.query(expected_id) if function == 0x22 else force_protocol.request(0, expected_id)
                        if not self.serial_comm.send_data(query):
                            return finish(None)
                        record('tx', query)
                        poll_at = time.monotonic() + 0.025
                    time.sleep(0.002)
                return finish(None)
            finally:
                if running and self.serial_comm.is_connected():
                    self._start_reader()
