## @file
## @brief 已确认产品代码的身份、机械构型和产品版本映射。
from dataclasses import dataclass
from functools import lru_cache


MIN_UR_V_FIRMWARE = (6, 2, 1)  ##< @brief V产品控制所需最低固件版本，旧U/ADLU不采用此门槛。

## @brief 低版本V允许的固定只读查询与显式停止；其余请求由载荷结构继续核验。
_V_DIAGNOSTIC_REQUESTS = frozenset({
    (1, 0, b'\xfe'), (3, 1, b'\xfe'), (4, 0x0e, b'\xfe'),
    (5, 0, b'\x00'), (5, 1, b'\x00'),
    (6, 0, b'\xfe'), (6, 1, b'\xfe'), (6, 2, b'\xfe'),
    (6, 0x21, b'\x00'), (6, 0x21, b'\x02'), (6, 0x21, b'\x03'),
    (6, 0x24, b''), (6, 0x24, b'\x02'), (6, 0x24, b'\x03'),
    (0xfe, 0, b'\xfe'),
})


@lru_cache(maxsize=32)
def _supports_ur_v_firmware(version):
    """@brief 缓存点分版本的数字比较结果，不查询设备或缓存连接身份。
    @param version 调用方已确认类型为str的固件版本。
    @return 三段ASCII数字且至少为6.2.1时为True。
    """
    parts = version.split('.')
    return (len(parts) == 3 and all(part.isascii() and part.isdecimal() for part in parts)
            and tuple(map(int, parts)) >= MIN_UR_V_FIRMWARE)


def _is_v_diagnostic_request(data):
    """@brief 仅放行完整的诊断或停止请求，避免共享功能号中的写操作绕过检查。
    @param data 不改写的完整用户帧；CRC仍由既有线协议处理。
    @return 属于明确允许的只读、失能、停止或返回位置请求时为True。
    """
    if (len(data) < 6 or data[0] != 0xaa or data[-1] != 0xff
            or len(data) != data[3] + 6):
        return False
    command, function = data[1:3]
    payload = data[4:-2]
    if (command, function, payload) in _V_DIAGNOSTIC_REQUESTS:
        return True
    if command == 7 and function == 0:
        return len(payload) == 5 and payload[0] == 1
    if command != 6:
        return False
    if function == 0x20 and len(payload) >= 4 and payload[0] == 1:
        action = payload[1]
        return ((len(payload) == 4 and action in (0, 3)) or
                (len(payload) == 5 and action in (1, 10) and payload[4] == 0))
    if function == 0x22:
        return len(payload) == 5 and payload[:3] == b'\xa5\x02\x00'
    if function == 0x26:
        return len(payload) == 6 and payload[0] == 1
    if function == 0x29:
        return len(payload) == 7 and payload[:2] == b"\x01\x00" and payload[6] == 0
    if function == 0x27:
        return len(payload) == 7 and payload[:2] == b'\x01\x00' and payload[6] == 0
    return False


@dataclass(frozen=True)
class ProductIdentity:
    """@brief 产品代码确定构型及目录版本；UR/ARX角色沿当前示教出货约定，ALOHA力控由硬件判定。"""
    series: str
    role: str
    configuration: str
    edition: str
    ur_variant_flipped: bool = False  ##< @brief V代码固定异型UR；默认保留既有安装配置行为。

    @property
    def is_force(self):
        """@brief 序列号是否已声明力控版本；ADLS/ADLX的实际力控身份需由固件检测。"""
        return self.series == 'Alicia-D' and self.role == 'leader' and self.edition == 'force'

    @property
    def supports_force_requests(self):
        """@brief 已声明力控或需要实际硬件判定的ALOHA示教产品可提交力控请求。
        @return 只表示可提交；六轴能力、模式及故障由固件核验并返回实际结果。
        """
        return self.is_force or (
            self.series == 'Alicia-D' and self.role == 'leader' and self.configuration == 'regular')

    def supports_mount(self, mount):
        """@brief 判断产品是否支持保存指定安装构型。
        @param mount current或flipped180，实际保存还需通过板端能力与状态检查。
        @return U/ADLU力控允许两种安装，V力控仅允许flipped180，ARX及ALOHA候选仅允许current；实际力控由固件核验。
        """
        if not self.supports_force_requests:
            return False
        if self.ur_variant_flipped:
            return mount == 'flipped180'
        return mount == 'current' or (
            mount == 'flipped180' and self.configuration == 'UR' and self.edition == 'force')


## @brief 完整四位代码表；UR/ARX的leader为当前出货约定。ADLU/ADLW保留力控身份。
_PRODUCTS = {
    'ADFS': ProductIdentity('Alicia-D', 'follower', 'regular', 'standard'),
    'ADFX': ProductIdentity('Alicia-D', 'follower', 'regular', 'power'),
    'ADLS': ProductIdentity('Alicia-D', 'leader', 'regular', 'standard'),
    'ADLX': ProductIdentity('Alicia-D', 'leader', 'regular', 'power'),
    'ADLT': ProductIdentity('Alicia-D', 'leader', 'regular', 'force'),
    'ADUS': ProductIdentity('Alicia-D', 'leader', 'UR', 'standard'),
    'ADUX': ProductIdentity('Alicia-D', 'leader', 'UR', 'power'),
    'ADUT': ProductIdentity('Alicia-D', 'leader', 'UR', 'force'),
    'ADVS': ProductIdentity('Alicia-D', 'leader', 'UR', 'standard', ur_variant_flipped=True),
    'ADVX': ProductIdentity('Alicia-D', 'leader', 'UR', 'power', ur_variant_flipped=True),
    'ADVT': ProductIdentity('Alicia-D', 'leader', 'UR', 'force', ur_variant_flipped=True),
    'ADLU': ProductIdentity('Alicia-D', 'leader', 'UR', 'force'),
    'ADWS': ProductIdentity('Alicia-D', 'leader', 'ARX', 'standard'),
    'ADAS': ProductIdentity('Alicia-D', 'leader', 'ARX', 'standard'),
    'ADWX': ProductIdentity('Alicia-D', 'leader', 'ARX', 'power'),
    'ADAX': ProductIdentity('Alicia-D', 'leader', 'ARX', 'power'),
    'ADWT': ProductIdentity('Alicia-D', 'leader', 'ARX', 'force'),
    'ADLW': ProductIdentity('Alicia-D', 'leader', 'ARX', 'force'),
    'AMFS': ProductIdentity('Alicia-M', 'follower', 'regular', 'standard'),
}


def get_product_identity(serial_number):
    """@brief 从产品代码或序列号的前四位查询身份，原始序列号由调用方保留。
    @param serial_number 原始产品代码或完整序列号，大小写敏感。
    @return 已知产品的只读身份；输入无效或代码未知时返回None。
    """
    if not isinstance(serial_number, str):
        return None
    return _PRODUCTS.get(serial_number[:4])


def product_has_gripper(serial_number):
    """@brief 仅已确认的ADF型号具有夹爪；不查询设备或按系列／角色推定。
    @param serial_number 已有连接快照中的产品代码或序列号。
    @return ADF前缀且完整产品代码已知时为True，其余为False。
    """
    return (isinstance(serial_number, str) and serial_number.startswith('ADF')
            and get_product_identity(serial_number) is not None)



def require_product_request(serial_number, data, *, firmware_version=None):
    """@brief 核验产品权限；低版本V仅允许明确的诊断、停止及位置模式返回。
    @param serial_number 已连接设备的原始序列号。
    @param data 待发送的完整协议帧；不改写帧或产品信息。
    @param firmware_version 同次连接握手的点分版本；仅V控制要求至少6.2.1，未知版本保留诊断。
    @return 无返回值；不支持力控产品写入时抛出ValueError。
    """
    data = bytes(data)
    product = get_product_identity(serial_number)
    if (product is not None and product.ur_variant_flipped
            and not (isinstance(firmware_version, str) and _supports_ur_v_firmware(firmware_version))
            and not _is_v_diagnostic_request(data)):
        actual = firmware_version if isinstance(firmware_version, str) and firmware_version else '未确认'
        raise ValueError(f'V产品需要固件6.2.1及以上；实际版本：{actual}，当前仅允许诊断与停止')
    if len(data) < 7 or data[0] != 0xAA or len(data) != data[3] + 6:
        return
    command, function = data[1:3]
    payload = data[4:-2]
    force_write = False
    if command == 6 and function == 0x20 and len(payload) >= 4 and payload[0] == 1:
        action = payload[1]
        force_write = (action in (2, 5, 6) or
                       (action in (1, 4, 8) and len(payload) >= 5 and payload[4] != 0))
    elif command == 6 and function == 0x21:
        force_write = payload == b'\x01'
    elif command == 6 and function == 0x22:
        force_write = len(payload) >= 5 and payload[:3] == b'\xa5\x02\x01'
    elif command == 5 and function == 1:
        force_write = payload == b'\x01'
    elif command == 6 and function == 0x29 and len(payload) == 7 and payload[:2] == b'\x01\x01':
        force_write = True
    elif command == 6 and function == 0x27 and len(payload) == 7 and payload[:2] == b'\x01\x01':
        mount = {0: 'current', 1: 'flipped180'}.get(payload[6])
        if product is None or not product.supports_mount(mount):
            raise ValueError('产品身份未确认或不支持该补偿安装构型')
    if force_write:
        if product is None or not product.supports_force_requests:
            raise ValueError('产品身份未确认或不支持力控请求；ADLS/ADLX还须通过固件六轴HLS能力核验')
