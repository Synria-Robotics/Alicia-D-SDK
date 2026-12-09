## @file
## @brief 安装构型的只读查询和确认后单次永久保存。
"""13／17号共用的安装构型查询与单次保存流程。"""
from datetime import datetime, timezone
import json
from pathlib import Path

from .demo_connection import open_demo_driver
from .demo_outputs import default_output_path
from alicia_d_sdk.hardware.mount_configuration import require_supported_mount
from alicia_d_sdk.hardware.product_identity import get_product_identity

## @brief 安装构型的终端显示名称。
LABELS = {'current': '当前安装构型', 'flipped180': '第3→4连线轴翻转180°构型'}
## @brief 仅用于已确认UR产品的安装构型名称。
UR_LABELS = {'current': '标准UR', 'flipped180': '异型UR'}


def require_save_ready(status):
    """@brief 检查构型永久保存前的POSITION失能和设备就绪条件。
    @param status 板端状态响应，需结合完成标志和失败原因解释。
    @return 无返回值；结果通过记录、事件或异常传递。
    @exception RuntimeError 当前接口的输入、状态或执行条件不满足时抛出；不据异常自动重放控制。
    """
    if not status:
        raise RuntimeError('未读到板端状态，未发送保存')
    reasons = []
    if status['physical_mode'] != 0 or status['requested_physical_mode'] != 0:
        reasons.append('尚未返回POSITION')
    if status['torque_requested'] or status['torque_enabled']:
        reasons.append('扭矩仍开启或仍有开启请求')
    if status['current_source'] != 0:
        reasons.append('电流来源仍未退出')
    if status['fault']:
        reasons.append(f"板端故障 fault={status['fault']}")
    if status['phase'] == 1:
        reasons.append('模式/来源事务尚未完成')
    if status['feedback_valid_mask'] != 63 or status['current_capable_mask'] != 63:
        reasons.append('六轴反馈或电流能力尚未就绪')
    if reasons:
        raise RuntimeError('不能保存：' + '；'.join(reasons) +
                           '。请先停止补偿、返回POSITION并失能；本工具不自动关闭输出，未发送保存')


def run_mount_configuration(args, *, factory=open_demo_driver, prompt=None, ur_only=False):
    """@brief 只读查询或经人工确认后保存一次安装构型，不自动改变出力。
    @param args 入口已解析参数或协议规定的参数载荷，结构由本函数所属接口定义。
    @param factory 已验证驱动或业务对象的创建工厂；不应隐式换到其它设备。
    @param prompt 向操作者获取本次明确确认的输入函数。
    @param ur_only 是否仅接受已确认的UR产品；默认保留共用入口的构型范围。
    @return 操作退出码；成功为0，未确认保存或查询失败时保留对应失败码。
    @exception RuntimeError 当前接口的输入、状态或执行条件不满足时抛出；不据异常自动重放控制。
    """
    prompt = prompt or input
    requested = args.set_mount
    if args.dry_run:
        print(json.dumps(dict(hardware_opened=False, operation='save' if requested else 'query',
                              port=args.port, mount=requested, effective_after_reboot=True),
                         ensure_ascii=False, indent=2))
        return 0
    output = args.output or default_output_path('mount', f'mount-session-{datetime.now():%Y%m%d-%H%M%S-%f}.json')
    report = dict(started_utc=datetime.now(timezone.utc).isoformat(), port=args.port,
                  requested_mount=requested, save_attempted=False, outcome='incomplete')
    driver = None
    code = 0
    with Path(output).open('x', encoding='utf-8') as stream:
        try:
            driver = factory(args.port)
            info = getattr(driver.serial_comm, 'version_info', None) or {}
            product = get_product_identity(info.get('serial_number'))
            report['serial_number'] = info.get('serial_number')
            if ur_only and (product is None or product.configuration != 'UR'):
                raise RuntimeError('本入口仅支持已确认的UR产品（ADUS/ADUX/ADUT、ADVS/ADVX/ADVT及ADLU），未发送构型请求')
            labels = UR_LABELS if product is not None and product.configuration == 'UR' else LABELS
            if requested is not None:
                require_supported_mount(driver, requested)
            report['firmware'] = getattr(driver, 'demo_firmware_info', None)
            initial = driver.get_ur_wrist_mount()
            report['initial_status'] = initial
            if not initial['completed']:
                if initial['result_name'] == 'UNSUPPORTED':
                    raise RuntimeError('设备不支持安装构型查询（UNSUPPORTED），未取得生效及已保存构型')
                raise RuntimeError(f'构型查询失败：{initial}')
            fixed_variant = product is not None and product.ur_variant_flipped
            if fixed_variant:
                print(f"本次生效：{labels[initial['active_mount']]}（序列号固定）；"
                      f"Flash已保存：{labels[initial['saved_mount']]}（不决定V构型）")
            else:
                print(f"本次生效：{labels[initial['active_mount']]}；已保存：{labels[initial['saved_mount']]}")
            if (product is not None and product.configuration == 'UR' and product.edition != 'force'
                    and not fixed_variant and 'flipped180' in (initial['active_mount'], initial['saved_mount'])):
                report['configuration_warning'] = '普通UR目前仅提供标准构型；设备返回异型UR配置，请核对设备身份与配置。'
                print(report['configuration_warning'])
            if initial['reboot_required']:
                print('已保存构型与本次运行不同，需重新上电后生效。')
            if requested is None:
                report['outcome'] = 'read_only'
            else:
                report['initial_force_status'] = driver.get_force_status()
                require_save_ready(report['initial_force_status'])
                effect = 'V由序列号固定为异型，本次仅保存Flash标志。' if fixed_variant else '重启后生效。'
                print(f'即将永久保存：{labels[requested]}。请保持POSITION失能和可靠支撑；'
                      f'本操作不移动关节、不调零，{effect}')
                if prompt('按Enter保存一次，其他输入取消：').strip():
                    report['outcome'] = 'cancelled'
                else:
                    report['force_status_before_save'] = driver.get_force_status()
                    require_save_ready(report['force_status_before_save'])
                    report['save_attempted'] = True
                    result = driver.set_ur_wrist_mount(requested)
                    report['save_result'] = result
                    if result['result_name'] == 'BUSY':
                        report['busy_force_status'] = driver.get_force_status()
                        require_save_ready(report['busy_force_status'])
                        raise RuntimeError('构型保存被拒绝：POSITION/失能已读回，但板端仍有启动、调零或控制写入在途；'
                                           '本次未保存。关闭其他控制程序、等待事务结束后再手动重试；不会自动重发')
                    if not result['completed'] or result['saved_mount'] != requested:
                        raise RuntimeError(f'构型保存失败：{result}')
                    verified = driver.get_ur_wrist_mount()
                    report['verified_status'] = verified
                    if not verified['completed'] or verified['saved_mount'] != requested:
                        raise RuntimeError(f'Flash回读未确认：{verified}')
                    report['outcome'] = 'saved_verified'
                    if fixed_variant:
                        print('Flash标志已保存并回读确认；V构型仍由序列号固定，无需为此重新上电。')
                    else:
                        print('构型已保存并回读确认。请保持承托并重新上电，新构型将在启动时生效。')
        except (Exception, KeyboardInterrupt) as exc:
            code = 130 if isinstance(exc, KeyboardInterrupt) else 1
            report.update(outcome='failed', error=f'{type(exc).__name__}: {exc}')
            print(report['error'])
            if driver is not None and report['save_attempted']:
                try:
                    report['status_after_error'] = driver.get_ur_wrist_mount()
                    print(f"保存未确认，仅只读复查：{report['status_after_error']}")
                except Exception as query_error:
                    report['query_error'] = str(query_error)
        finally:
            if driver is not None:
                try:
                    driver.disconnect()
                except Exception as exc:
                    report['disconnect_error'] = str(exc)
                    code = 1
            report['finished_utc'] = datetime.now(timezone.utc).isoformat()
            json.dump(report, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write('\n')
    print(f'构型会话记录：{output}')
    return code
