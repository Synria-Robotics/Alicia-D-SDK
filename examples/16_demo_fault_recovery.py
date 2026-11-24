## @file
## @brief J1故障隔离查询与一键恢复，默认发送清除请求。
"""16号故障恢复。默认清除隔离，--status只读查看。"""
import argparse
from pathlib import Path
import sys

PORT = ""  ##< @brief 留空自动发现D系列设备。
TIMEOUT_S = 3.0  ##< @brief 恢复事务等待秒数。

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main(argv=None):
    """@brief 默认提交一次清除请求，--status保留只读行为。
    @param argv 命令行参数，默认取进程参数。
    @return 成功为0，故障或失败为1，取消为130。
    """
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    parser.add_argument('--port', default=PORT, help='留空自动发现D系列串口')
    parser.add_argument('--status', action='store_true', help='只读查看隔离与故障状态')
    parser.add_argument('--timeout', type=float, default=TIMEOUT_S, help='恢复等待秒数')
    parser.add_argument('--debug', action='store_true', help='显示详细诊断与异常堆栈')
    args = parser.parse_args(argv)
    from alicia_d_sdk.hardware.servo_driver import ServoDriver
    driver = ServoDriver(port=args.port, debug_mode=args.debug)
    try:
        if not driver.connect(start_reader=False):
            raise driver.serial_comm.last_connection_error
        if args.status:
            state = driver.get_current_feedback(timeout=args.timeout, version=3)
            if state is None:
                raise RuntimeError('隔离状态查询失败，请核对固件能力')
            print(f"故障码 {state['fault']}，故障轴掩码 {state['fault_axis_mask']:#04x}，隔离轴掩码 {state['isolated_mask']:#04x}，授权出力轴掩码 {state['torque_enable_mask']:#04x}")
            return 0
        # 即使当前无故障，也由固件接收命令并返回明确结果。
        result = driver.clear_fault_isolation(timeout=args.timeout)
        print(result['message'])
        if result['status'] in ('fault_present', 'recovery_failed'):
            print(f"请求编号 {result['request_id']}，原因 {result.get('reason_text', result['reason'])}")
            return 1
        return 0
    except (KeyboardInterrupt, EOFError):
        print('\n操作已取消，可使用--status核对当前状态。')
        return 130
    except Exception as error:
        if args.debug:
            import traceback
            traceback.print_exc()
        else:
            print(f'故障恢复失败，{error}')
        return 1
    finally:
        driver.disconnect()


if __name__ == '__main__':
    raise SystemExit(main())
