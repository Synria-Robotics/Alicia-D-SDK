## @file
## @brief 独立固件的已识别重力模型查询与显式带载接管事务。
"""单连接核对冻结摘要，并复用现有请求关联和终态等待。"""
import math
import re
import secrets
import struct
import time

from . import force_protocol


def query_model_identity(driver, profile_id=3, timeout=1.):
    """@brief 以独立nonce查询板端编译模型，复用当前串口及后台读取生命周期。
    @param driver 已验证连接的底层驱动。
    @param profile_id 待查询模型编号，默认3。
    @param timeout 正数响应等待秒数。
    @return 与本次nonce及模型编号匹配的摘要响应。
    @exception ValueError 参数或响应格式无效时拒绝。
    @exception TimeoutError 查询超时，未发送控制指令。
    """
    if type(profile_id) is not int or not 0 <= profile_id <= 255:
        raise ValueError('模型编号必须为0～255的整数')
    if type(timeout) not in (float,int) or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError('模型查询超时必须为正数秒')
    nonce = secrets.randbits(32)
    outgoing = force_protocol.frame(0x26,struct.pack('<BBI',1,profile_id,nonce))
    with driver._force_transaction_lock:
        running = driver.is_update_thread_running()
        if running:
            driver.stop_update_thread()
        try:
            driver.serial_comm.discard_input()
            if not driver.serial_comm.send_data(outgoing):
                raise OSError('模型查询发送失败')
            deadline = time.monotonic()+timeout
            while time.monotonic() < deadline:
                response = driver.serial_comm.read_frame()
                if response and bytes(response[1:3]) == b'\x06\x26':
                    result = force_protocol.model_identity(response)
                    if result['nonce'] == nonce and result['profile_id'] == profile_id:
                        return result
                time.sleep(.002)
            raise TimeoutError('模型身份查询超时')
        finally:
            if running and driver.serial_comm.is_connected():
                driver.start_update_thread()


def handover_gravity(driver, enabled, expected_model_sha256, expected_config_sha256, timeout=1.,
                     *, expected_mount='current'):
    """@brief 核对冻结模型后单次请求位置与重力接管，等待原请求实际终态。
    @param driver 已验证连接的底层驱动。
    @param enabled 为真从位置保持进入重力，为假从重力返回位置保持。
    @param expected_model_sha256 操作者已冻结候选的64位十六进制摘要。
    @param expected_config_sha256 与候选配套的逐台配置摘要。
    @param timeout 请求终态等待秒数。
    @param expected_mount 候选绑定的current或flipped180安装标志。
    @return 控制器终态或超时空值；失败响应保留结果码。
    @exception ValueError 模型摘要或当前状态与接管条件不符时拒绝。

    使用独立构建的06/20动作8，切换包含OFF、模式写入及六轴读回。
    调用前应筛查当前姿态的接管路径和位移包络。板端检查100ms进入稳定窗、
    20ms新鲜度及补偿限流，进入重力时核验最大32计数位移，返回位置采用
    模式核验后的最新实际位置。超时或中断后先读状态
    核对原事务结果，调用方负责后续恢复及实测输出验证。
    """
    if type(enabled) is not bool:
        raise ValueError('接管方向必须为布尔值')
    if expected_mount not in ('current','flipped180'):
        raise ValueError('接管安装标志无效')
    if type(timeout) not in (float,int) or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError('接管超时必须为正数秒')
    for value in (expected_model_sha256,expected_config_sha256):
        if not isinstance(value,str) or not re.fullmatch('[0-9a-fA-F]{64}',value):
            raise ValueError('需要冻结候选及配置的64位十六进制摘要')
    expected_model_sha256 = expected_model_sha256.lower()
    expected_config_sha256 = expected_config_sha256.lower()
    with driver._force_transaction_lock:
        identity = query_model_identity(driver,timeout=timeout)
        if (not identity['ready'] or identity['model_sha256'] != expected_model_sha256
                or identity['config_sha256'] != expected_config_sha256):
            raise ValueError('板端模型与冻结候选或配置不一致')
        mount = driver.get_ur_wrist_mount(timeout=timeout)
        if (not mount or not mount['completed'] or mount['reboot_required']
                or mount['active_mount'] != expected_mount or mount['saved_mount'] != expected_mount):
            raise ValueError('实际或保存的安装标志与冻结候选不一致')
        state = driver.get_force_status(timeout=timeout)
        if (not state or state['fault'] or state['phase'] == 1
                or state['profile_id'] != 3 or state['current_capable_mask'] != 63
                or state['position_capable_mask'] != 63
                or state['feedback_valid_mask'] != 63
                or not state['torque_requested'] or not state['torque_enabled']
                or state['physical_mode'] != (0 if enabled else 1)
                or state['requested_physical_mode'] != state['physical_mode']
                or state['current_source'] != (0 if enabled else 1)):
            raise ValueError('当前模式、出力或反馈不满足带载接管条件')
        result = driver._force_command(8,bytes((int(enabled),)),timeout)
        if result and result['completed']:
            if (result['physical_mode'] != int(enabled)
                    or result['requested_physical_mode'] != int(enabled)
                    or result['current_source'] != int(enabled)
                    or not result['torque_requested'] or not result['torque_enabled']):
                raise ValueError('接管终态的模式、来源或出力不一致')
        return result
