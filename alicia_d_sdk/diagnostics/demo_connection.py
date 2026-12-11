## @file
## @brief 13/14号图形示例的D系列设备与固件筛选。
import time

REQUIRED_DEMO_FIRMWARE = '6.1.9'  ##< @brief 兼容提示使用的最低已支持版本。
SUPPORTED_DEMO_FIRMWARE = ('6.1.9', '6.2.0', '6.2.1')  ##< @brief 现有GUI明确支持的版本。


def check_demo_firmware(driver, timeout=1., *, clock=time.monotonic, sleep=time.sleep):
    """@brief 在启动后台读取前只读确认固件版本，不信任历史缓存。
    @param driver 独占串口的驱动，调用前停止后台读取。
    @param timeout 查询等待时间，单位s。
    @param clock 返回单调时间s的可注入时钟。
    @param sleep 按s休眠的可注入函数。
    @return 同次查询确认的固件版本身份字典。
    """
    driver.serial_comm.discard_input()
    if not driver.acquire_info('version'):
        raise RuntimeError(f'固件版本查询发送失败；支持 {SUPPORTED_DEMO_FIRMWARE}，拒绝运行')
    deadline = clock() + timeout
    while clock() < deadline:
        frame = driver.serial_comm.read_frame()
        if frame is not None and len(frame) >= 6 and frame[1] == 0x01:
            info = driver.data_parser.parse_frame(frame)
            if info is not None:
                actual = info['version']
                if actual not in SUPPORTED_DEMO_FIRMWARE:
                    raise RuntimeError(f'固件版本不兼容：实际 {actual}，支持 {SUPPORTED_DEMO_FIRMWARE}；拒绝运行')
                return info
        sleep(.002)
    raise RuntimeError(f'固件版本读取超时或响应无效；支持 {SUPPORTED_DEMO_FIRMWARE}，拒绝运行')


def validate_demo_identity(info):
    """@brief 在自动发现阶段筛选GUI明确支持的固件。
    @param info 本次只读握手身份。
    @return 无返回值，不兼容时抛出ValueError。
    """
    if info.get('version') not in SUPPORTED_DEMO_FIRMWARE:
        raise ValueError(f"固件版本不兼容，实际 {info.get('version')}，支持{SUPPORTED_DEMO_FIRMWARE}")


def open_demo_driver(port=None, *, serial_number=None, debug=False):
    """@brief 打开符合图形示例版本要求的D系列设备。
    @param port 指定端口，留空自动发现。
    @param serial_number 可选的设备序列号。
    @param debug 是否输出详细连接诊断。
    @return 未启动后台读取线程的已验证ServoDriver。
    """
    from alicia_d_sdk.hardware.servo_driver import ServoDriver
    driver = ServoDriver(port=port or '', debug_mode=debug)
    driver.serial_comm.identity_validator = validate_demo_identity
    driver.serial_comm.required_firmware = REQUIRED_DEMO_FIRMWARE
    driver.serial_comm.expected_serial_number = serial_number
    if not driver.connect(start_reader=False):
        raise driver.serial_comm.last_connection_error
    driver.demo_firmware_info = dict(driver.serial_comm.version_info)
    return driver
