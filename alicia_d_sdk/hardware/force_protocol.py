## @file
## @brief 模式、直接电流和实际反馈的纯协议编解码。
"""HLS 力控帧的纯 Python 编解码，不访问串口。

公开反馈以 A 为单位；线协议电流为小端有符号 int16 mA。轴掩码的
bit0~bit5 对应 ID1~ID6。控制状态中的 ACCEPTED 只表示已接收，只有
result=OK 且 phase=COMPLETED 才表示请求完成。
"""

import binascii
import struct

## @brief 板端事务结果码与可读名称映射。
RESULT_NAMES = ("OK", "INVALID", "UNSUPPORTED", "MODE", "BUSY", "STALE", "MODEL", "FAULT")


def frame(function, payload=b""):
    """@brief 构建命令 0x06 的完整帧，返回串口层使用的字节值列表。
    @param function 被调用的业务函数或协议功能编号，具体语义由本接口确定。
    @param payload 协议载荷字节序列。
    @return 包含帧头、功能、载荷、CRC及帧尾的字节序列。

    ``function`` 为单字节功能号，``payload`` 为最多 255 字节的载荷；
    CRC 使用现有协议的标准 CRC32 低 8 位。参数越界时抛出 ValueError。
    """
    body = bytes((6, function, len(payload))) + bytes(payload)
    return list(b"\xaa" + body + bytes((binascii.crc32(body) & 255, 255)))


def payload(data, function):
    """@brief 校验完整帧并取出载荷；功能号、长度或 CRC 不符时抛出 ValueError。
    @param data 本接口接收的完整原始帧或待编码内容。
    @param function 被调用的业务函数或协议功能编号，具体语义由本接口确定。
    @return 经过完整性核验的载荷字节。
    @exception ValueError 当前接口的输入、状态或执行条件不满足时抛出；不据异常自动重放控制。
    """
    data = bytes(data)
    if (len(data) < 6 or data[:3] != bytes((170, 6, function))
            or len(data) != data[3] + 6 or data[-1] != 255
            or data[-2] != binascii.crc32(data[1:-2]) & 255):
        raise ValueError("Invalid force frame or checksum")
    return data[4:-2]


def request(action, request_id, args=b""):
    """@brief 编码版本 1 控制请求。
    @param action 当前协议定义的动作编号；不表示动作已完成。
    @param request_id 无符号16位请求编号，用于关联已应用的控制结果。
    @param args 入口已解析参数或协议规定的参数载荷，结构由本函数所属接口定义。
    @return 可交给串口层发送的完整请求帧。

    ``action`` 为0~5的公开动作或9号清除隔离，8号为保留的退役编号；``request_id`` 为0~65535。
    ``args`` 按动作提供原始字节，电流目标使用 mA。此函数只编码，不检查
    固件能力或动作前置条件；调用方负责校验参数并确认实际完成状态。
    """
    return frame(0x20, struct.pack("<BBH", 1, action, request_id) + bytes(args))


def status(data):
    """@brief 解析 0x06/0x20 状态，返回含六轴身份和请求结果的字典。
    @param data 本接口接收的完整原始帧或待编码内容。
    @return 保留完成、故障及协议字段的状态字典；读取超时按接口返回空值。
    @exception ValueError 当前接口的输入、状态或执行条件不满足时抛出；不据异常自动重放控制。

    ``completed`` 仅在 result=0、phase=0 时为 True；phase=1 表示已接收，
    phase=2 表示失败。字典保留固件的失败码，查询不会覆盖上次应用请求的
    request_id。帧损坏、版本不支持或结果枚举非法时抛出 ValueError。
    """
    p = payload(data, 0x20)
    if len(p) != 40 or p[0] != 1:
        raise ValueError("Unsupported force status")
    keys = (
        "result", "phase", "physical_mode", "requested_physical_mode", "current_source",
        "profile_id", "fault", "current_capable_mask", "position_capable_mask",
        "feedback_valid_mask", "torque_requested", "torque_enabled",
    )
    out = dict(zip(keys, p[4:16]))
    out.update(
        version=1,
        action=p[1],
        request_id=struct.unpack_from("<H", p, 2)[0],
        identity=[
            dict(zip(("model_major", "model_minor", "fw_addr0", "fw_addr1"), p[i:i + 4]))
            for i in range(16, 40, 4)
        ],
    )
    if (out["result"] > 7 or out["phase"] > 2
            or out['physical_mode'] > 1 or out['requested_physical_mode'] > 1
            or out['current_source'] > 3
            or any(out[key] > 63 for key in ('current_capable_mask', 'position_capable_mask', 'feedback_valid_mask'))
            or out['torque_requested'] > 1 or out['torque_enabled'] > 1):
        raise ValueError("Invalid force outcome")
    out["completed"] = out["phase"] == 0 and out["result"] == 0
    return out


def model_identity(data):
    """@brief 解码06/26只读模型摘要，保留本次查询nonce。
    @param data 含CRC的完整协议响应。
    @return 模型编号、可用状态、nonce和模型及配置摘要。
    @exception ValueError 响应版本、长度或可用状态无效时拒绝。
    """
    value = payload(data, 0x26)
    if len(value) != 71 or value[0] != 1 or value[2] not in (0, 1):
        raise ValueError('模型身份响应版本、长度或状态无效')
    return dict(version=1, profile_id=value[1], ready=bool(value[2]),
                nonce=struct.unpack_from('<I',value,3)[0],
                model_sha256=value[7:39].hex(), config_sha256=value[39:71].hex())


def feedback(data):
    """@brief 解析显式请求的 0x06/0x24 v2 六轴电流快照，返回状态字典。
    @param data 本接口接收的完整原始帧或待编码内容。
    @return 包含六轴实际测量与有效性字段的反馈字典。
    @exception ValueError 当前接口的输入、状态或执行条件不满足时抛出；不据异常自动重放控制。

    六轴 measured/requested/output 电流从有符号 mA 转为 A。position 为
    解码后的有符号计数，position_encoded 保留符号幅值寄存器字；每圈4096计数。
    sample_timestamp_ms 和 sample_age_ms 的单位为 ms。
    调用方必须结合每轴 valid 和采样年龄判断实测值有效性。此函数不把
    请求值或输出值当作测量值。旧 v1、损坏帧或版本不符时抛出 ValueError。
    """
    p = payload(data, 0x24)
    if not ((len(p) == 68 and p[0] == 2) or (len(p) == 95 and p[0] == 3)):
        raise ValueError("Firmware does not support current feedback v2/v3")
    keys = (
        "version", "physical_mode", "current_source", "profile_id", "fault", "flags",
        "feedback_valid_mask", "transition",
    )
    out = dict(zip(keys, p[:8]))
    out.update(
        request_id=struct.unpack_from("<H", p, 8)[0],
        result=p[10],
        phase=p[11],
        sample_timestamp_ms=struct.unpack_from("<I", p, 12)[0],
        sample_age_ms=struct.unpack_from("<I", p, 16)[0],
    )
    if (out['physical_mode'] > 1 or out['current_source'] > 3
            or out['flags'] > 15 or out['feedback_valid_mask'] > 63
            or out['transition'] > 6 or out['result'] > 7 or out['phase'] > 2):
        raise ValueError('Invalid current feedback state')
    out["joints"] = [
        dict(
            measured_ampere=measured / 1000,
            requested_ampere=requested / 1000,
            output_ampere=output / 1000,
            position=-(position & 0x7FFF) if position & 0x8000 else position,
            position_encoded=position,
            valid=bool(p[6] & (1 << axis)),
        )
        for axis, (measured, requested, output, position)
        in enumerate(struct.iter_unpack("<hhhH", p[20:68]))
    ]
    if p[0] == 3:
        if any(value > 63 for value in p[68:72]) or p[92] > 4 or p[93] > 7 or p[94] > 2:
            raise ValueError('Invalid fault isolation state')
        out.update(isolated_mask=p[68], restore_mask=p[69], torque_enable_mask=p[70],
                   fault_axis_mask=p[71], header_errors=list(p[72:78]),
                   register_status=list(p[78:84]), first_fault_status=list(p[84:90]),
                   clear_request_id=struct.unpack_from('<H', p, 90)[0],
                   clear_result=p[92], clear_reason=p[93], clear_pending=p[94])
    return out
