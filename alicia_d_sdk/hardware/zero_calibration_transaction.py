## @file
## @brief 永久零位能力校验、一次写入及终态等待。
"""HLS 永久调零事务；只重试只读查询，写入丢包也不自动重发。"""

import re
import math
import time
from . import zero_calibration_protocol as wire


class ZeroCalibrationError(RuntimeError):
    """@brief 零位事务被拒绝或通信失败，保留最后有效状态。
    """

    def __init__(self, message, last_status=None):
        self.last_status = last_status
        super().__init__(f"{message}; last_status={last_status!r}")


class ZeroCalibrationTimeout(TimeoutError):
    """@brief 零位等待超时；不能据此断言设备未写入或自动重发。
    """

    def __init__(self, last_status=None):
        self.last_status = last_status
        super().__init__("HLS调零查询/完成等待超时；可能是旧固件不支持03/01或通信中断，"
                         f"不得据此重发03/00；last_status={last_status!r}")


def exchange(driver, timeout, calibrate=False):
    """@brief 共用力控事务锁独占串口，并在所有退出路径恢复原有后台读取器。
    @param driver 本会话独占的已验证设备驱动，连接所有权遵循该阶段的约定。
    @param timeout 本次等待上限，单位s；超时不代表设备动作已撤销。
    @param calibrate 是否在能力与状态核验后尝试一次永久调零写入。
    @return 匹配本次请求的响应字典；不把已接收状态当成动作完成。
    @exception ValueError 当前接口的输入、状态或执行条件不满足时抛出；不据异常自动重放控制。
    """
    if isinstance(timeout, bool) or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout must be positive")
    with driver._force_transaction_lock:
        running = driver.is_update_thread_running()
        if running:
            driver.stop_update_thread()
        try:
            return _exchange(driver.serial_comm, time.monotonic() + timeout, calibrate)
        finally:
            if running and driver.serial_comm.is_connected():
                driver.start_update_thread()


def _exchange(serial_comm, deadline, calibrate):
    last_status = None
    expected_generation = None
    poll_at = 0
    while time.monotonic() < deadline:
        if time.monotonic() >= poll_at:
            # 只读请求可以重试；暂时发送失败不触发写入重试。
            serial_comm.send_data(wire.query())
            poll_at = time.monotonic() + 0.025
        response = serial_comm.read_frame()
        if response is not None and len(response) >= 3 and bytes(response[1:3]) == b"\x03\x01":
            last_status = wire.status(response)
            if not calibrate:
                return last_status
            if expected_generation is None:
                if last_status["phase"] in (1, 2):
                    raise ZeroCalibrationError("HLS调零仍在执行或清理，拒绝新写入", last_status)
                if last_status["lock_unconfirmed_mask"]:
                    raise ZeroCalibrationError("HLS EEPROM锁定未确认，拒绝调零", last_status)
                expected_generation = (last_status["generation"] + 1) & 0xffff
                # 即使串口返回发送失败也不重试：设备可能已经收到写指令。
                if not serial_comm.send_data(wire.start()):
                    raise ZeroCalibrationError("03/00发送结果不确定，禁止自动重试", last_status)
                poll_at = 0
            elif last_status["generation"] == expected_generation:
                if last_status["phase"] == 4:
                    return last_status
                if last_status["phase"] == 3:
                    if not last_status["completed"]:
                        raise ZeroCalibrationError("调零终态缺少六轴完成/锁定确认或包含失败原因", last_status)
                    return last_status
            # 旧generation的完成/失败不属于本次写入，绝不报告为本次完成。
        time.sleep(0.002)
    raise ZeroCalibrationTimeout(last_status)


def classify_device(version, identities=None):
    """@brief 按板端版本和型号寄存器3/4选择路径，不比较舵机固件版本。
    @param version 同一已验证连接返回的控制板点分版本。
    @param identities 现有只读接口的六轴身份列表，缺失时为空。
    @return 含route、legacy和六轴models的判定，未知路径为unsupported。
    @exception ValueError 控制板版本不能解析时拒绝操作。
    """
    if not isinstance(version, str) or not re.fullmatch(r'\d+\.\d+\.\d+', version):
        raise ValueError('固件版本无效，无法判断调零路径')
    numbers = tuple(map(int, version.split('.')))
    if numbers == (0, 0, 0):
        raise ValueError('固件版本无效，无法判断调零路径')
    if numbers < (6, 1, 9):
        return dict(route='standard', legacy=True, models=[(None, None)] * 6)
    models = []
    rows = identities if isinstance(identities, (tuple, list)) else []
    for index in range(6):
        row = rows[index] if index < len(rows) and isinstance(rows[index], dict) else {}
        values = tuple(row.get(key) for key in ('model_major', 'model_minor'))
        values = tuple(value if type(value) is int and 0 <= value <= 255 else None
                       for value in values)
        # 现有固件未初始化槽位为0/0，未取得身份的槽位为255/255。
        models.append((None, None) if values in ((0, 0), (255, 255)) else values)
    route = 'unsupported'
    if len(rows) == 6 and all(None not in model for model in models):
        if all(model[0] == 10 for model in models):
            route = 'hls'
        elif len(set(models)) == 1 and models[0][0] == 9:
            route = 'standard'
    return dict(route=route, legacy=False, models=models)
