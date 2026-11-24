## @file
## @brief 永久零位查询与单次写入的纯协议编解码。
"""HLS 整臂永久调零的纯 Python 帧编码和严格状态解析，不访问硬件。"""

import binascii
import struct

## @brief 永久零位事务阶段码与可读名称映射。
PHASE_NAMES = ("IDLE", "ACTIVE", "CLEANUP", "COMPLETED", "FAILED")


def _frame(function, payload):
    body = bytes((3, function, len(payload))) + bytes(payload)
    return list(b"\xaa" + body + bytes((binascii.crc32(body) & 255, 255)))


def query():
    """@brief 03/01 只读查询；校验算法与现有用户帧一致，为 CRC32 的低八位。
    @return 完整的只读查询帧。
    """
    return _frame(1, b"\xfe")


def start():
    """@brief 保留原有 03/00 帧；一次事务只能发送一次，禁止自动重试。
    @return 本协议规定的单次永久零位启动帧。
    """
    return _frame(0, b"\xfe")


def status(data):
    """@brief 解析 39 字节响应；有效掩码为唯一测量有效性依据。
    @param data 本接口接收的完整原始帧或待编码内容。
    @return 保留完成、故障及协议字段的状态字典；读取超时按接口返回空值。
    @exception ValueError 当前接口的输入、状态或执行条件不满足时抛出；不据异常自动重放控制。

    pre_position_raw 按 backup_valid_mask 有效，post_position_raw 按
    complete_mask 有效。无效槽位仍保留原始值，不能当作实测零位置。
    completed 只有六轴全部完成、无未确认锁定且 reason=0 时成立。
    """
    data = bytes(data)
    if (len(data) != 39 or data[:4] != b"\xaa\x03\x01\x21"
            or data[-1] != 255
            or data[-2] != binascii.crc32(data[1:-2]) & 255):
        raise ValueError("Invalid HLS zero calibration frame or checksum")
    p = data[4:-2]
    if p[0] != 1:
        raise ValueError("Firmware does not support HLS zero calibration status version 1")
    if p[1] > 4 or p[3] > 6 or any(mask > 63 for mask in p[4:7]):
        raise ValueError("Invalid HLS zero calibration phase, axis or mask")
    out = dict(zip(("version", "phase", "reason", "current_axis", "complete_mask",
                    "lock_unconfirmed_mask", "backup_valid_mask"), p[:7]))
    out.update(
        generation=struct.unpack_from("<H", p, 7)[0],
        pre_position_raw=list(struct.unpack_from("<6H", p, 9)),
        post_position_raw=list(struct.unpack_from("<6H", p, 21)),
        pre_position_valid=[bool(p[6] & (1 << i)) for i in range(6)],
        post_position_valid=[bool(p[4] & (1 << i)) for i in range(6)],
        phase_name=PHASE_NAMES[p[1]],
        completed=p[1] == 3 and p[2] == 0 and p[4] == 63 and p[5] == 0,
    )
    return out
