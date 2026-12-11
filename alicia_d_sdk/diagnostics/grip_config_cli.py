## @file
## @brief 18号入口的只读查询、人工确认及单次配置保存流程。
from datetime import datetime, timezone
import json
from pathlib import Path

from .demo_connection import open_demo_driver
from .demo_outputs import default_output_path
from .mount_config_cli import require_save_ready


def show_configuration(status):
    """@brief 展示偏好与实际许可，避免把Flash开启误报为电机输出。
    @param status 板端配置查询结果。
    """
    print('右键功能：' + ('重力补偿' if status['right_button_function'] == 'gravity' else '位置锁定'))
    print('远端力偏好：' + ('开启' if status['remote_force'] else '关闭'))
    if not status['force_capable']:
        print('当前非实际力控：仅提供同步和锁定。')
    elif status['remote_force_muted']:
        print('远端力许可：静默（右键重力补偿Flash优先），不叠加两种力。')
    else:
        print('远端力许可：' + ('允许；实际出力仍受锁定及链路状态约束' if status['remote_force_allowed'] else '关闭'))


def run_grip_configuration(args, *, factory=open_demo_driver, prompt=None):
    """@brief 在同一连接内完成查询或保存，不自动关闭输出、恢复模式或重发。
    @param args 已解析的18号参数。
    @param factory 已核验设备连接工厂，测试时使用替身。
    @param prompt 人工确认函数；None使用input。
    @return 正常查询、保存或取消为0，失败1，中断130。
    """
    requested = args.right_button is not None or args.remote_force is not None
    if args.dry_run:
        print(json.dumps(dict(hardware_opened=False, operation='save' if requested else 'query',
                              port=args.port, right_button=args.right_button, remote_force=args.remote_force),
                         ensure_ascii=False, indent=2))
        return 0
    prompt = prompt or input
    output = args.output or default_output_path('grip', f'grip-session-{datetime.now():%Y%m%d-%H%M%S-%f}.json')
    report = dict(started_utc=datetime.now(timezone.utc).isoformat(), save_attempted=False, outcome='incomplete')
    driver, code = None, 0
    with Path(output).open('x', encoding='utf-8') as stream:
        try:
            driver = factory(args.port)
            report['identity'] = dict(driver.serial_comm.version_info)
            initial = driver.get_grip_configuration()
            report['initial'] = initial
            if not initial['completed']:
                raise RuntimeError('固件未确认握把配置查询：' + initial['result_name'])
            show_configuration(initial)
            if not requested:
                report['outcome'] = 'read_only'
            else:
                if not initial['force_capable']:
                    raise ValueError('非实际力控臂不开放个性化保存，未发送保存')
                gravity = initial['right_button_gravity'] if args.right_button is None else args.right_button == 'gravity'
                remote = initial['remote_force'] if args.remote_force is None else args.remote_force == 'on'
                require_save_ready(driver.get_force_status())
                print('请关闭两个按键灯并保持POSITION失能；保存后立即生效，不自动出力。')
                print(f'将保存：右键={"重力补偿" if gravity else "锁定"}，远端力={"开启" if remote else "关闭"}')
                if prompt('按Enter保存一次，其他输入取消：').strip():
                    report['outcome'] = 'cancelled'
                else:
                    require_save_ready(driver.get_force_status())
                    # 设置调用仍会只读确认固件能力；超时不据此重放保存。
                    report['save_attempted'] = True
                    saved = driver.set_grip_configuration(gravity, remote)
                    report['save_result'] = saved
                    flags = int(gravity) | (int(remote) << 1)
                    if not saved['completed']:
                        raise RuntimeError('保存失败：' + saved['result_name'] + '；请核对两键关闭、失能和空闲条件')
                    verified = driver.get_grip_configuration()
                    report['verified'] = verified
                    if not verified['completed'] or verified['saved_flags'] != flags or verified['active_flags'] != flags:
                        raise RuntimeError('保存后的Flash或运行配置未确认，请只读复查')
                    report['outcome'] = 'saved_verified'
                    show_configuration(verified)
                    print('保存与回读已确认；下一次按键使用新设置，无需重启。')
        except (Exception, KeyboardInterrupt) as error:
            code = 130 if isinstance(error, KeyboardInterrupt) else 1
            report.update(outcome='failed', error=f'{type(error).__name__}: {error}')
            print(report['error'])
            if driver is not None and report['save_attempted']:
                try:
                    report['status_after_error'] = driver.get_grip_configuration()
                except Exception as query_error:
                    report['query_error'] = str(query_error)
        finally:
            if driver is not None:
                try:
                    driver.disconnect()
                except Exception as error:
                    report['disconnect_error'] = str(error)
                    code = 1
            report['finished_utc'] = datetime.now(timezone.utc).isoformat()
            json.dump(report, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write('\n')
    print(f'握把配置会话记录：{output}')
    return code
