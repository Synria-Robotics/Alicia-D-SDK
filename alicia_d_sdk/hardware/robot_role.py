## @file
## @brief 独立07/00启动角色只读查询，不改变既有身份或控制接口。
"""角色查询仅用于更新后的6.2.0及以上固件；不探测舵机、不改变出力。"""
import binascii
import math
import secrets
import struct
import threading
import time

from .product_identity import get_product_identity

ROLES = ('unknown', 'leader', 'follower')  ##< @brief 线协议角色值，分别为未知、示教臂、操作臂。
REASONS = ('not_initialized', 'matched', 'unknown_product', 'topology_mismatch', 'unsupported_product')  ##< @brief 固件启动核验原因。
MIN_FIRMWARE = (6, 2, 0)  ##< @brief 新角色查询最低固件版本，早期内测包需更新。


def request(nonce):
    """@brief 构建版本1角色查询帧，不发送数据。
    @param nonce 无符号32位查询关联值。
    @return 完整07/00字节帧。
    """
    body = bytes((7, 0, 5)) + struct.pack('<BI', 1, nonce)
    return b'\xaa' + body + bytes((binascii.crc32(body) & 255, 255))


def decode(data):
    """@brief 校验并解码角色响应，查询关联值由调用方匹配。
    @param data 含CRC的完整07/00响应帧。
    @return 角色、原因、产品代码及启动位图字典。
    @exception ValueError 帧格式、枚举或核验字段相互矛盾。
    """
    data = bytes(data)
    if (len(data) != 22 or data[:4] != b'\xaa\x07\x00\x10' or data[-1] != 255
            or data[-2] != binascii.crc32(data[1:-2]) & 255):
        raise ValueError('角色响应长度、命令或CRC错误')
    version, nonce, code, declared, confirmed, reason, expected, observed = struct.unpack('<BI4sBBBHH', data[4:-2])
    if version != 1 or declared >= len(ROLES) or confirmed >= len(ROLES) or reason >= len(REASONS):
        raise ValueError('角色响应版本或枚举无效')
    if expected > 1023 or observed > 1023:
        raise ValueError('启动舵机位图超出ID1至10范围')
    if reason == 1:
        if not declared or confirmed != declared or not expected or expected != observed:
            raise ValueError('角色确认与启动位图不一致')
    elif confirmed:
        raise ValueError('未确认的响应不能声明实际角色')
    if reason == 2 and (declared or expected):
        raise ValueError('未知产品不能声明角色或预期位图')
    if reason == 3 and (not declared or not expected or expected == observed):
        raise ValueError('链路不匹配原因与启动位图不一致')
    if reason == 4 and expected:
        raise ValueError('不支持的产品不能带控制位图')
    return dict(nonce=nonce, product_code=code.decode('ascii'), declared_role=ROLES[declared],
                confirmed_role=ROLES[confirmed], confirmation_reason=REASONS[reason],
                expected_servo_mask=expected, startup_servo_mask=observed)


def exchange(driver, timeout=1.0, *, verify_declared_role=True):
    """@brief 显式查询启动角色，低版本不发送新命令，后台读取结束后再独占接收。
    @param driver 已连接且握手身份已确认的ServoDriver。
    @param timeout 等待角色响应上限，单位秒，不包括停止既有读取线程的时间。
    @param verify_declared_role 默认核对旧产品角色映射；固件匹配只读查询可显式关闭此映射核对。
    @return 分别包含声明角色、确认角色、查询状态与核验原因的字典。
    @exception ValueError 超时不是有限正数。
    """
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError('角色查询超时必须为有限正数')
    info = getattr(driver.serial_comm, 'version_info', None) or {}
    serial_number = info.get('serial_number')
    product = get_product_identity(serial_number)
    result = dict(declared_role=product.role if product is not None else 'unknown',
                  confirmed_role='unknown', query_status='identity_unconfirmed',
                  confirmation_reason='not_queried', declared_source='serial_number',
                  confirmed_source='firmware_startup', expected_servo_mask=None, startup_servo_mask=None)
    parts = str(info.get('firmware_version') or info.get('version') or '').split('.')
    if (verify_declared_role and product is None) or not isinstance(serial_number, str) or len(serial_number) < 4 or len(parts) != 3 or not all(part.isdigit() for part in parts):
        return result
    if tuple(map(int, parts)) < MIN_FIRMWARE:
        result['query_status'] = 'version_unsupported'
        return result
    with driver._force_transaction_lock:
        was_running = driver.is_update_thread_running()
        original_thread = getattr(driver, '_update_thread', None)
        stop_attempted = False
        try:
            if original_thread is not None and original_thread.is_alive() and not was_running:
                result['query_status'] = 'reader_busy'
                return result
            if was_running:
                if original_thread is None or original_thread is threading.current_thread():
                    result['query_status'] = 'reader_busy'
                    return result
                stop_attempted = True
                driver.stop_update_thread()
                if original_thread.is_alive():
                    result['query_status'] = 'reader_busy'
                    return result
            if not driver.serial_comm.is_connected():
                raise ConnectionError('角色查询需要已连接设备，不自动重连')
            driver.serial_comm.discard_input()
            nonce = secrets.randbits(32)
            if not driver.serial_comm.send_data(request(nonce)):
                raise ConnectionError('角色查询发送未确认，不自动重发')
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                frame = driver.serial_comm.read_frame()
                if frame is not None and bytes(frame[:3]) == b'\xaa\x07\x00':
                    response = decode(frame)
                    if response['nonce'] != nonce:
                        continue
                    if response['product_code'] != serial_number[:4] or (verify_declared_role and response['declared_role'] != product.role):
                        raise ValueError('角色响应与本次连接的产品身份不一致')
                    result.update(response, query_status='ok')
                    return result
                time.sleep(.002)
            result['query_status'] = 'timeout'
        except (ValueError, struct.error, UnicodeError) as error:
            result.update(query_status='protocol_error', error=str(error))
        except Exception as error:
            result.update(query_status='transport_error', error=f'{type(error).__name__}: {error}')
        finally:
            if stop_attempted and original_thread is not None:
                if original_thread.is_alive():
                    # 旧停止方法可能已清空引用；保留句柄，不允许第二个读取线程。
                    driver._update_thread = original_thread
                else:
                    try:
                        driver.start_update_thread()
                    except Exception as error:
                        result.update(query_status='transport_error', confirmed_role='unknown',
                                      error=f'后台读取恢复失败：{error}')
        return result
