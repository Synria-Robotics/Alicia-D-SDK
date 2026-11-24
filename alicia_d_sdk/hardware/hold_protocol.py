## @file
## @brief A5/v2电流域PD HOLD的纯协议编解码。
"""06/22 A5/v2 电流域 MIT HOLD 纯编解码；所有公开电流为 A。"""
import math
import struct
from .force_protocol import frame, payload, RESULT_NAMES

## @brief HOLD逐轴就绪和拒绝原因的协议名称映射。
REASON_NAMES = ('READY', 'UNCOMMISSIONED', 'INVALID_CONFIG', 'UNSUPPORTED', 'STALE', 'FAULT')
## @brief A5/v2 HOLD响应头的固定小端结构。
HEADER = struct.Struct('<BBBH7BII')
## @brief A5/v2 HOLD逐轴诊断记录的固定小端结构。
AXIS = struct.Struct('<B8h')


def _array(values, scale, minimum, maximum, name):
    try:
        values = list(values)
        if len(values) != 6:
            raise ValueError()
        result = []
        for value in values:
            if isinstance(value, bool) or not math.isfinite(value) or not minimum / scale <= value <= maximum / scale:
                raise ValueError()
            result.append(int(math.copysign(math.floor(abs(value) * scale + 0.5), value)))
        return result
    except (TypeError, OverflowError, ValueError):
        raise ValueError(name + ' requires six finite representable values') from None


def arguments(positions, velocities, kp, kd, feedforward, valid_mask=63, gravity=True):
    """@brief 校验量化前的物理范围，包括未选中的轴；返回 SET 的参数字节。
    @param positions 六轴HOLD目标位置，单位rad。
    @param velocities 六轴HOLD目标速度，单位rad/s。
    @param kp 六轴比例系数，单位A/rad。
    @param kd 六轴微分系数，单位A·s/rad。
    @param feedforward 六轴前馈电流，单位A。
    @param valid_mask 六轴位掩码，bit0对应J1；只更新被选中的轴。
    @param gravity 是否叠加重力前馈，或模型明确规定的重力向量，按本接口说明使用。
    @return 经过物理范围校验和量化的HOLD参数载荷。
    @exception ValueError 当前接口的输入、状态或执行条件不满足时抛出；不据异常自动重放控制。
    """
    if isinstance(valid_mask, bool) or not isinstance(valid_mask, int) or not 1 <= valid_mask <= 63:
        raise ValueError('valid_mask must be 1..63')
    if not isinstance(gravity, bool):
        raise ValueError('gravity must be bool')
    columns = (
        _array(positions, 1000000, -2147483648, 2147483647, 'positions_rad'),
        _array(velocities, 1000000, -2147483648, 2147483647, 'velocities_rad_s'),
        _array(kp, 1000, 0, 65535, 'kp_ampere_per_rad'),
        _array(kd, 1000, 0, 65535, 'kd_ampere_second_per_rad'),
        _array(feedforward, 1000, -32768, 32767, 'feedforward_ampere'),
    )
    return bytes((valid_mask, int(gravity))) + b''.join(struct.pack('<iiHHh', *axis) for axis in zip(*columns))


def _request_id(value):
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 65535:
        raise ValueError('request_id must be uint16')
    return value


def query(request_id=0):
    """@brief 构建只读查询帧，不启动控制或写入零位。
    @param request_id 无符号16位请求编号，用于关联已应用的控制结果。
    @return 完整的只读查询帧。
    """
    return frame(0x22, struct.pack('<BBBH', 0xA5, 2, 0, _request_id(request_id)))


def set_request(request_id, args):
    """@brief 编码带请求编号及完整六轴参数的A5/v2 HOLD请求。
    @param request_id 无符号16位请求编号，用于关联已应用的控制结果。
    @param args 入口已解析参数或协议规定的参数载荷，结构由本函数所属接口定义。
    @return 完整的HOLD参数设置帧。
    @exception ValueError 当前接口的输入、状态或执行条件不满足时抛出；不据异常自动重放控制。
    """
    if len(args) != 86:
        raise ValueError('SET requires six complete axis records')
    return frame(0x22, struct.pack('<BBBH', 0xA5, 2, 1, _request_id(request_id)) + args)


def status(data):
    """@brief 读取或解码当前模块的设备状态，保留协议失败原因。
    @param data 本接口接收的完整原始帧或待编码内容。
    @return 保留完成、故障及协议字段的状态字典；读取超时按接口返回空值。
    @exception ValueError 当前接口的输入、状态或执行条件不满足时抛出；不据异常自动重放控制。
    """
    p = payload(data, 0x22)
    if len(p) != 122 or p[:2] != b'\xa5\x02':
        raise ValueError('Firmware does not support HOLD A5/v2')
    keys = ('marker', 'version', 'action', 'request_id', 'result', 'phase',
            'current_source', 'fault', 'ready_mask', 'active_mask', 'saturated_mask',
            'sample_timestamp_ms', 'sample_age_ms')
    out = dict(zip(keys, HEADER.unpack_from(p)))
    if (out['action'] > 1 or out['result'] > 7 or out['phase'] > 2
            or out['current_source'] > 3
            or any(out[k] > 63 for k in ('ready_mask', 'active_mask', 'saturated_mask'))):
        raise ValueError('Invalid HOLD outcome')
    out['completed'] = out['result'] == 0 and out['phase'] == 0
    out['result_name'] = RESULT_NAMES[out['result']]
    out['joints'] = []
    for axis, record in enumerate(AXIS.iter_unpack(p[20:])):
        reason, target, actual, velocity, proportional, derivative, gravity, ff, output = record
        code = reason & 127
        if code >= len(REASON_NAMES):
            raise ValueError('Invalid HOLD readiness reason')
        out['joints'].append(dict(axis_id=axis + 1, reason=code, reason_name=REASON_NAMES[code],
            diagnostic_clipped=bool(reason & 128), ready=bool(out['ready_mask'] & (1 << axis)),
            active=bool(out['active_mask'] & (1 << axis)), saturated=bool(out['saturated_mask'] & (1 << axis)),
            target_rad=target / 1000, actual_rad=actual / 1000, velocity_rad_s=velocity / 100,
            p_ampere=proportional / 1000, d_ampere=derivative / 1000,
            gravity_ampere=gravity / 1000, feedforward_ampere=ff / 1000, output_ampere=output / 1000))
    return out
