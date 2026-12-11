## @file
## @brief 06/29握把偏好的只读查询和单次保存，不自动修改出力。
import math
import secrets
import struct
import threading
import time

from .force_protocol import frame, payload
from .product_identity import get_product_identity, require_product_request

RESULTS = ('OK', 'INVALID', 'UNSUPPORTED', 'BUSY', 'FLASH_ERROR')  ##< @brief 配置事务结果。
GRAVITY_DISABLED = 0x47524F46  ##< @brief Flash明确关闭右键重力的编码。
REMOTE_DISABLED = 0x52464F46  ##< @brief Flash明确关闭远端力的编码。


def request(action, nonce, flags=0):
    """@brief 编码版本1请求，bit0为右键重力偏好，bit1为远端力偏好。
    @param action 0只读查询或1保存；查询的flags必须为0。
    @param nonce 无符号32位关联值。
    @param flags 两位完整配置，保存时必须同时给出。
    @return 完整协议帧，不访问设备。
    """
    if (type(action) is not int or action not in (0, 1) or type(flags) is not int
            or not 0 <= flags <= 3 or (action == 0 and flags != 0)):
        raise ValueError('握把配置动作或标志无效')
    return frame(0x29, struct.pack('<BBIB', 1, action, nonce, flags))


def status(data):
    """@brief 校验配置响应，分别保留生效、保存、许可和实际Flash原始值。
    @param data 完整响应帧，包含CRC。
    @return 配置字典；completed只表示本次查询或保存成功，不表示电机出力。
    """
    value = payload(data, 0x29)
    if len(value) != 19:
        raise ValueError('握把配置响应长度无效')
    version, action, nonce, result, force, active, saved, effective, raw_g, raw_r = struct.unpack('<BBIBBBBBII', value)
    expected_saved = int(raw_g != GRAVITY_DISABLED) | (int(raw_r != REMOTE_DISABLED) << 1)
    expected_effective = 0 if not force else (1 if active & 1 else active & 2)
    if (version != 1 or action > 1 or result >= len(RESULTS) or force > 1
            or active > 3 or saved != expected_saved or effective != expected_effective):
        raise ValueError('握把配置响应字段无效')
    return dict(version=version, action=action, nonce=nonce, result=result,
                result_name=RESULTS[result], completed=result == 0, force_capable=bool(force),
                active_flags=active, saved_flags=saved, effective_flags=effective,
                right_button_gravity=bool(active & 1), remote_force=bool(active & 2),
                right_button_function='gravity' if effective & 1 else 'lock',
                remote_force_allowed=bool(effective & 2),
                remote_force_muted=bool(force and active == 3),
                raw_gravity_flag=raw_g, raw_remote_flag=raw_r)


def exchange(driver, *, flags=None, timeout=1.0):
    """@brief 独占现有连接查询或保存一次，超时不自动重发。
    @param driver 已连接的ServoDriver，后台读取按原状态停止和恢复。
    @param flags None只读，否则保存两位完整配置；硬件前置由板端最终检查。
    @param timeout 本次等待秒数，必须有限且为正。
    @return nonce和动作匹配的响应；不支持或失败结果原样保留。
    """
    if type(timeout) not in (int, float) or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError('配置超时必须为有限正数秒')
    action, nonce = int(flags is not None), secrets.randbits(32)
    outgoing = request(action, nonce, 0 if flags is None else flags)
    info = getattr(driver.serial_comm, 'version_info', None) or {}
    product = get_product_identity(info.get('serial_number'))
    if product is None or product.series != 'Alicia-D' or product.role != 'leader':
        raise ValueError('握把配置仅支持已确认的D系列示教臂')
    require_product_request(info.get('serial_number'), outgoing,
                            firmware_version=info.get('firmware_version') or info.get('version'))
    with driver._force_transaction_lock:
        running = driver.is_update_thread_running()
        original = getattr(driver, '_update_thread', None)
        stop_attempted = False
        try:
            if original is not None and original.is_alive() and not running:
                raise RuntimeError('原后台读取尚未退出，不发送配置请求')
            if running:
                if original is None or original is threading.current_thread():
                    raise RuntimeError('无法独占当前读取线程，不发送配置请求')
                stop_attempted = True
                driver.stop_update_thread()
                if original.is_alive():
                    raise RuntimeError('后台读取停止未确认，不发送配置请求')
            if not driver.serial_comm.is_connected():
                raise ConnectionError('配置需要已有连接，不自动重连')
            driver.serial_comm.discard_input()
            if not driver.serial_comm.send_data(outgoing):
                raise ConnectionError('配置请求发送未确认，请只读复查；不会重发保存')
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                response = driver.serial_comm.read_frame()
                if response is not None and bytes(response[1:3]) == b'\x06\x29':
                    parsed = status(response)
                    if parsed['nonce'] == nonce and parsed['action'] == action:
                        return parsed
                time.sleep(.002)
            raise TimeoutError('握把配置无有效响应，旧固件可能不支持06/29；不会重发保存')
        finally:
            if stop_attempted:
                if original.is_alive():
                    driver._update_thread = original
                elif driver.serial_comm.is_connected():
                    driver.start_update_thread()


def save(driver, right_button_gravity, remote_force, timeout=5.0):
    """@brief 确认新接口与实际力控能力后保存一次，不停止补偿或使能。
    @param driver 已连接的驱动。
    @param right_button_gravity True为重力，False为位置锁定。
    @param remote_force 是否保留远端力许可，重力偏好开启时静默。
    @param timeout 保存响应等待秒数。
    @return 板端保存结果，BUSY表示需要关闭两键并安全失能。
    """
    if type(right_button_gravity) is not bool or type(remote_force) is not bool:
        raise ValueError('两项握把偏好必须是bool')
    if type(timeout) not in (int, float) or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError('配置超时必须为有限正数秒')
    flags = int(right_button_gravity) | (int(remote_force) << 1)
    info = getattr(driver.serial_comm, 'version_info', None) or {}
    require_product_request(info.get('serial_number'), request(1, 0, flags),
                            firmware_version=info.get('firmware_version') or info.get('version'))
    with driver._force_transaction_lock:
        previous = exchange(driver, timeout=min(timeout, 1.0))
        if not previous['completed'] or not previous['force_capable']:
            raise ValueError('固件未确认实际力控及握把配置保存能力，未发送保存')
        return exchange(driver, flags=flags, timeout=timeout)
