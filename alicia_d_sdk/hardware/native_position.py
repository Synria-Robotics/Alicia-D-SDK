## @file
## @brief 06/20动作10的能力查询与原生位置事务，不改变模式和出力。
"""原生速度与普通计数/秒分开；旧固件不静默回退。"""
import struct

from . import force_protocol


def arguments(positions_raw, speeds_raw, valid_mask=63):
    """@brief 校验真实舵机计数与原生速度，并清零未选中轴。
    @param positions_raw 六轴真实计数，0至4095；J1不作协议取反。
    @param speeds_raw 六轴HLS原生速度，0至32767。
    @param valid_mask 待更新轴掩码，1至63。
    @return 操作码1、掩码及六组位置/速度组成的载荷。
    """
    if type(valid_mask) is not int or not 1 <= valid_mask <= 63:
        raise ValueError('原生位置掩码必须为1至63')
    if (not isinstance(positions_raw, (list, tuple)) or len(positions_raw) != 6
            or not isinstance(speeds_raw, (list, tuple)) or len(speeds_raw) != 6
            or any(type(q) is not int or not 0 <= q <= 4095 for q in positions_raw)
            or any(type(s) is not int or not 0 <= s <= 32767 for s in speeds_raw)):
        raise ValueError('需要六轴整数位置0..4095和原生速度0..32767')
    pairs = [struct.pack('<HH', q, s) if valid_mask & (1 << i) else b'\0'*4
             for i, (q, s) in enumerate(zip(positions_raw, speeds_raw))]
    return bytes((1, valid_mask))+b''.join(pairs)


def exchange(driver, args, timeout, trace=None):
    """@brief 单次发送动作10并等待匹配请求终态，不自动重发目标。
    @param driver 已连接的共享驱动。
    @param args 已校验的操作载荷。
    @param timeout 事务等待秒数。
    @param trace 可选原始收发回调，接收方向和真实帧字节列表。
    @return 终态字典；通信未确认时为None，到位须另外核验。
    """
    if trace is not None and not callable(trace):
        raise ValueError('trace必须是回调或None')
    with driver._force_transaction_lock:
        connection = driver.serial_comm.serial_port
        if (not getattr(driver, '_native_request_initialized', False)
                or getattr(driver, '_native_request_connection', None) is not connection):
            status = driver._force_exchange(0x20, force_protocol.request(0, 0), timeout, trace=trace) if trace is not None else driver.get_force_status(timeout=timeout)
            if status is None:
                return None
            driver._force_request_id = status['request_id']
            driver._native_request_connection = connection
            driver._native_request_initialized = True
        driver._force_request_id = (driver._force_request_id+1) & 65535
        request_id = driver._force_request_id
        frame = force_protocol.request(10, request_id, args)
        if trace is None:
            result = driver._force_exchange(0x20, frame, timeout, request_id)
        else:
            result = driver._force_exchange(0x20, frame, timeout, request_id, trace=trace)
        if result is not None and args == b'\0' and result.get('action') != 10:
            raise ValueError('原生能力响应动作不符')
        return result


def query_capabilities(driver, timeout=1., trace=None):
    """@brief 只读查询原生入口及普通速度契约，不切换出力。
    @param driver 已连接的共享驱动。
    @param timeout 查询等待秒数。
    @param trace 可选真实收发帧回调。
    @return 保留结果和身份的字典，含supported及speed_contract_version。
    """
    result = exchange(driver, b'\0', timeout, trace)
    if result is None:
        return None
    supported = (result.get('completed') and result.get('action') == 10
                 and result.get('current_capable_mask') == 63
                 and result.get('position_capable_mask') == 63
                 and len(result.get('identity', [])) == 6
                 and all(j.get('model_major') == 10 for j in result['identity']))
    return dict(result, supported=bool(supported), speed_contract_version=1 if supported else 0)
