## @file
## @brief D系列串口自然排序、只读身份探测和句柄复用。
"""D系列串口发现：按自然数字降序，仅凭校验通过的设备版本响应接入。"""
from dataclasses import dataclass
import binascii
import re
import struct
import time

import serial
from serial.tools import list_ports

from alicia_d_sdk.utils.logger import logger
from .product_identity import get_product_identity


class ConnectionDiscoveryError(ConnectionError):
    """@brief 全部候选串口失败，保存每个端口的可读拒绝原因。
    """

    def __init__(self, reasons):
        self.reasons = tuple(reasons)
        super().__init__('；'.join(f'{port}: {reason}' for port, reason in reasons))


@dataclass(frozen=True)
class DiscoveredConnection:
    """@brief 同一次版本探测确认的身份及打开句柄，所有权移交调用者。
    """
    serial_port: object
    port: str
    identity: dict


def normalize_port(port):
    """@brief 规范化COM大小写及Win32长端口前缀；保留Unix设备路径。
    @param port 明确端口名；允许留空的连接接口会按自然数字降序发现D系列设备。
    @return 规范化端口名或保持语义的Unix设备路径。
    """
    name = str(port).strip()
    if name.startswith('\\\\.\\'):
        name = name[4:]
    return name.upper() if re.fullmatch(r'com\d+', name, re.I) else name


def port_sort_key(port):
    """@brief 按数字分段比较，保证COM150排在COM99之前。
    @param port 明确端口名；允许留空的连接接口会按自然数字降序发现D系列设备。
    @return 按数字分段、可用于自然顺序比较的不可变键。
    """
    return tuple((1, int(token)) if token.isdigit() else (0, token.casefold())
                 for token in re.split(r'(\d+)', normalize_port(port)) if token)


def candidate_ports():
    """@brief 枚举全部串口并去重；macOS同一tty/cu别名优先保留cu。
    @return 规范化、去重并按自然数字降序排列的端口列表。
    """
    names = {normalize_port(item.device) for item in list_ports.comports()}
    for name in tuple(names):
        if name.startswith('/dev/tty.') and name.replace('/dev/tty.', '/dev/cu.', 1) in names:
            names.remove(name)
    return sorted(names, key=port_sort_key, reverse=True)


def version_numbers(version):
    """@brief 将点分固件版本转换为数值段，避免6.1.10小于6.1.9的字符串误判。
    @param version 三段非负整数版本字符串。
    @return 三个整数；格式错误时抛出ValueError。
    """
    if not isinstance(version, str) or not re.fullmatch(r'\d+\.\d+\.\d+', version):
        raise ValueError('固件版本必须是三段点分数字')
    return tuple(map(int, version.split('.')))


def _version_text(value):
    digits = str(value)
    if len(digits) == 1:
        return '0.0.'+digits
    if len(digits) == 2:
        return digits[0]+'.'+digits[1]+'.0'
    return digits[0]+'.'+digits[1]+'.'+digits[2:]


def probe_identity(link, timeout, *, clock=time.monotonic, sleep=time.sleep):
    """@brief 只发送版本查询，校验长度、尾字节、CRC及产品标识后返回新鲜身份。
    @param link 当前采集连接或URDF连杆节点，按接口所在模块解释。
    @param timeout 本次等待上限，单位s；超时不代表设备动作已撤销。
    @param clock 返回单调时间s的可注入时钟。
    @param sleep 按s休眠的可注入函数。
    @return 经完整帧、CRC和产品标识验证的版本身份字典。
    @exception OSError 当前接口的输入、状态或执行条件不满足时抛出；不据异常自动重放控制。
    @exception TimeoutError 当前接口的输入、状态或执行条件不满足时抛出；不据异常自动重放控制。
    @exception ValueError 当前接口的输入、状态或执行条件不满足时抛出；不据异常自动重放控制。
    """
    query = bytes((0xAA, 1, 0, 1, 0xFE, 0x23, 0xFF))
    if link.write(query) != len(query):
        raise OSError('版本查询写入不完整')
    deadline = clock() + timeout
    buffer = bytearray()
    rejected = None
    while clock() < deadline:
        chunk = link.read(max(1, min(getattr(link, 'in_waiting', 0), 256)))
        if chunk:
            buffer.extend(chunk)
        else:
            sleep(.002)
        while buffer:
            if buffer[0] != 0xAA:
                del buffer[0]
                continue
            if len(buffer) < 4:
                break
            size = buffer[3] + 6
            if len(buffer) < size:
                break
            frame = bytes(buffer[:size])
            if frame[-1] != 0xFF or (binascii.crc32(frame[1:-2]) & 255) != frame[-2]:
                rejected = '版本响应CRC或帧尾错误'
                del buffer[0]
                continue
            del buffer[:size]
            if frame[1:3] != b'\x01\x00':
                continue
            if frame[3] < 24:
                rejected = '版本响应长度不足24字节'
                continue
            payload = frame[4:-2]
            try:
                product = payload[:16].decode('ascii').rstrip('\x00 ')
            except UnicodeDecodeError as error:
                raise ValueError('版本响应产品标识不是ASCII') from error
            identity = get_product_identity(product)
            if (identity is None or identity.series != 'Alicia-D'
                    or not re.fullmatch(r'[A-Za-z0-9]+', product)):
                raise ValueError(f'不是D系列机械臂（产品标识 {product!r}）')
            hardware, firmware = struct.unpack_from('<II', payload, 16)
            return dict(type='version_data', serial_number=product,
                        hardware_version=_version_text(hardware), firmware_version_raw=firmware,
                        version=_version_text(firmware), firmware_version=_version_text(firmware))
    raise TimeoutError(rejected or '版本查询超时，未收到有效D系列响应')


def open_d_series(port=None, *, baudrate=1000000, timeout=.02, probe_timeout=1.,
                  required_firmware=None, serial_number=None, debug=False,
                  serial_factory=None, identity_validator=None):
    """@brief 自动遍历或锁定显式端口；失败关闭句柄，成功返回原句柄及身份。
    @param port 明确端口名；允许留空的连接接口会按自然数字降序发现D系列设备。
    @param baudrate 串口波特率，单位bit/s。
    @param timeout 本次等待上限，单位s；超时不代表设备动作已撤销。
    @param probe_timeout 单个候选身份查询的等待上限，单位s。
    @param required_firmware 允许接入的固件版本；为空时沿用调用方的兼容条件。
    @param serial_number 要求匹配的设备序列号；为空时按连接策略选择首个有效设备。
    @param debug 是否输出详细连接诊断。
    @param serial_factory 创建串口对象的工厂，离线测试时提供替身。
    @param identity_validator 可选只读身份校验器；抛出异常则关闭候选并继续发现。
    @return 含原串口句柄、规范化端口及同次查询身份的连接对象。
    @exception ConnectionDiscoveryError 当前接口的输入、状态或执行条件不满足时抛出；不据异常自动重放控制。
    @exception ValueError 当前接口的输入、状态或执行条件不满足时抛出；不据异常自动重放控制。

    required_firmware与serial_number是调用入口的筛选条件，扫描中不写模式或扭矩。
    """
    if probe_timeout <= 0 or timeout < 0:
        raise ValueError('查询超时须为正数，串口读取超时不得为负数')
    explicit = bool(port and str(port).strip())
    try:
        candidates = [normalize_port(port)] if explicit else candidate_ports()
    except Exception as error:
        logger.error(f'串口枚举失败：{error}', raise_exception=False)
        raise ConnectionDiscoveryError([('枚举', str(error))]) from error
    if not explicit:
        logger.info('扫描D系列机械臂串口：' + ('、'.join(candidates) or '未发现串口'))
    failures = []
    factory = serial_factory or serial.Serial
    for candidate in candidates:
        link = None
        try:
            link = factory(port=None, baudrate=baudrate, timeout=min(timeout, .02),
                           write_timeout=.2, xonxoff=False, rtscts=False, dsrdtr=False)
            link.dtr = False
            link.rts = False
            link.port = candidate
            link.open()
            link.reset_input_buffer()
            link.reset_output_buffer()
            info = probe_identity(link, probe_timeout)
            if identity_validator is not None:
                identity_validator(info)
            if required_firmware and version_numbers(info['version']) < version_numbers(required_firmware):
                raise ValueError(f"固件版本不兼容：实际 {info['version']}，要求 {required_firmware}")
            if serial_number and info['serial_number'] != serial_number:
                raise ValueError(f"设备身份不匹配：实际 {info['serial_number']}，要求 {serial_number}")
            link.timeout = timeout
            logger.info(f"已连接 {candidate}：{info['serial_number']}，固件 {info['version']}")
            return DiscoveredConnection(link, candidate, info)
        except Exception as error:
            if link is not None:
                link.close()
            reason = str(error) or type(error).__name__
            failures.append((candidate, reason))
            logger.warning(f'串口 {candidate} 不可用：{reason}')
            if debug:
                logger.debug(f'{candidate}: {type(error).__name__}: {error}')
    if not failures:
        failures.append(('自动扫描', '未发现串口'))
    logger.error('没有可用的D系列机械臂串口', raise_exception=False)
    raise ConnectionDiscoveryError(failures)
