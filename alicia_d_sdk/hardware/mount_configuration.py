## @file
## @brief 固定腕部安装构型查询和永久保存协议事务。
"""06/27 v1 installation configuration. Save is sent once; queries are read-only."""
import secrets
import struct
import time

from .force_protocol import frame, payload
from .product_identity import get_product_identity, require_product_request

## @brief 永久保存的固定腕部翻转构型标志值。
FLIPPED_FLAG = 0x55524631
## @brief 固定安装构型名称与协议编码映射。
MOUNTS = ('current', 'flipped180')
## @brief 安装构型事务结果码与可读名称映射。
RESULTS = ('OK', 'INVALID', 'UNSUPPORTED', 'BUSY', 'FLASH_ERROR')


def request(action, nonce, mount='current'):
    """@brief 编码当前模块的控制请求，不执行串口读写。
    @param action 当前协议定义的动作编号；不表示动作已完成。
    @param nonce 本次构型事务的无符号随机关联标识。
    @param mount 安装构型标识current或flipped180；翻转使用固定几何变换。
    @return 可交给串口层发送的完整请求帧。
    @exception ValueError 当前接口的输入、状态或执行条件不满足时抛出；不据异常自动重放控制。
    """
    if type(action) is not int or action not in (0, 1) or mount not in MOUNTS:
        raise ValueError('Invalid mounting configuration request')
    return frame(0x27, struct.pack('<BBIB', 1, action, nonce, MOUNTS.index(mount)))


def status(data):
    """@brief 读取或解码当前模块的设备状态，保留协议失败原因。
    @param data 本接口接收的完整原始帧或待编码内容。
    @return 保留完成、故障及协议字段的状态字典；读取超时按接口返回空值。
    @exception ValueError 当前接口的输入、状态或执行条件不满足时抛出；不据异常自动重放控制。
    """
    p = payload(data, 0x27)
    if len(p) != 13:
        raise ValueError('Invalid mounting response length')
    version, action, nonce, result, active, saved, raw = struct.unpack('<BBIBBBI', p)
    if (version != 1 or action > 1 or result >= len(RESULTS) or active > 1 or saved > 1
            or saved != int(raw == FLIPPED_FLAG)):
        raise ValueError('Invalid mounting response fields')
    return dict(version=version, action=action, nonce=nonce, result=result,
                result_name=RESULTS[result], active_mount=MOUNTS[active],
                saved_mount=MOUNTS[saved], raw_saved_flag=raw,
                reboot_required=active != saved, completed=result == 0)


def require_supported_mount(driver, mount):
    """@brief 保存前核验已连接产品身份与安装权限，硬件状态继续由板端检查。
    @param driver 本次已验证设备驱动。
    @param mount 待保存的current或flipped180。
    @return 无返回值；身份未知或产品不支持时抛出ValueError。
    """
    info = getattr(driver.serial_comm, 'version_info', None) or {}
    product = get_product_identity(info.get('serial_number'))
    if product is None or not product.supports_mount(mount):
        raise ValueError('产品身份未确认或不支持该安装构型；U/ADLU力控支持两种安装，V力控固定异型，ALOHA需实际力控能力')
    require_product_request(info.get('serial_number'), request(1, 0, mount),
                            firmware_version=info.get('firmware_version') or info.get('version'))


def exchange(driver, *, mount=None, timeout=1., clock=time.monotonic, sleep=time.sleep):
    """@brief 独占串口执行当前协议事务并等待匹配响应。
    @param driver 本会话独占的已验证设备驱动，连接所有权遵循该阶段的约定。
    @param mount 安装构型标识current或flipped180；翻转使用固定几何变换。
    @param timeout 本次等待上限，单位s；超时不代表设备动作已撤销。
    @param clock 返回单调时间s的可注入时钟。
    @param sleep 按s休眠的可注入函数。
    @return 匹配本次请求的响应字典；不把已接收状态当成动作完成。
    @exception TimeoutError 当前接口的输入、状态或执行条件不满足时抛出；不据异常自动重放控制。
    @exception ValueError 当前接口的输入、状态或执行条件不满足时抛出；不据异常自动重放控制。
    """
    if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or not 0 < timeout < float('inf'):
        raise ValueError('timeout must be finite and positive')
    if mount is not None and mount not in MOUNTS:
        raise ValueError('mount must be current or flipped180')
    if mount is not None:
        require_supported_mount(driver, mount)
    action, nonce = int(mount is not None), secrets.randbits(32)
    with driver._force_transaction_lock:
        running = driver.is_update_thread_running()
        if running:
            driver.stop_update_thread()
        try:
            driver.serial_comm.discard_input()
            # Never retry a save, even when send_data reports failure.
            if not driver.serial_comm.send_data(request(action, nonce, mount or 'current')):
                raise TimeoutError('构型请求发送结果不确定；仅查询确认，不自动重发保存')
            deadline = clock() + timeout
            while clock() < deadline:
                response = driver.serial_comm.read_frame()
                if response is not None and len(response) >= 6 and bytes(response[1:3]) == b'\x06\x27':
                    parsed = status(response)
                    if parsed['nonce'] == nonce and parsed['action'] == action:
                        info = getattr(driver.serial_comm, 'version_info', None) or {}
                        product = get_product_identity(info.get('serial_number'))
                        if parsed['completed'] and product is not None and product.ur_variant_flipped:
                            if parsed['active_mount'] != 'flipped180':
                                raise ValueError('V产品应固定使用异型UR；板端生效构型不符，请核对配套固件')
                            # Flash字段仍保留原值；V重启后也由产品身份决定构型。
                            parsed['reboot_required'] = False
                        return parsed
                sleep(.002)
            raise TimeoutError('构型查询/保存响应超时；固件可能不支持06/27；勿自动重发保存')
        finally:
            if running and driver.serial_comm.is_connected():
                driver.start_update_thread()
