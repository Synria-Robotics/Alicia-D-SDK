## @file
## @brief 已确认产品代码的身份、机械构型和产品版本映射。
from dataclasses import dataclass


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



def require_product_request(serial_number, data):
    """@brief 发送前核验力控写入的产品资格；查询、停止及位置模式返回不受此限制。
    @param serial_number 已连接设备的原始序列号。
    @param data 待发送的完整协议帧；不改写帧或产品信息。
    @return 无返回值；不支持力控产品写入时抛出ValueError。
    """
    data = bytes(data)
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
    elif command == 6 and function == 0x27 and len(payload) == 7 and payload[:2] == b'\x01\x01':
        product = get_product_identity(serial_number)
        mount = {0: 'current', 1: 'flipped180'}.get(payload[6])
        if product is None or not product.supports_mount(mount):
            raise ValueError('产品身份未确认或不支持该补偿安装构型')
    if force_write:
        product = get_product_identity(serial_number)
        if product is None or not product.supports_force_requests:
            raise ValueError('产品身份未确认或不支持力控请求；ADLS/ADLX还须通过固件六轴HLS能力核验')
