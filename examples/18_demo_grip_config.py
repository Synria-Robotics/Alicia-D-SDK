## @file
## @brief 握把Flash个性化设置：默认查询，显式参数确认后保存并立即生效。
"""配置右键重力补偿／锁定及远端力许可；双击、长按不配置任何功能。"""
import argparse
from pathlib import Path
import sys

PORT = ''  ##< @brief 串口；留空自动发现，指定后不回退其它设备。
OUTPUT_PATH = None  ##< @brief JSON记录；None集中写到outputs/grip/，不覆盖已有文件。

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main(argv=None):
    """@brief 参数解析后依次执行查询、状态核验、确认、单次保存及回读。
    @param argv 参数列表；None使用命令行。
    @return 查询或确认保存成功为0，失败1，中断130。
    """
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    connection = parser.add_argument_group('连接')
    connection.add_argument('--port', default=PORT, help='留空自动发现D系列示教臂')
    operation = parser.add_argument_group('偏好：默认只读查询，未指定项保持原值')
    operation.add_argument('--right-button', choices=('gravity', 'lock'), help='设置右键灯亮时的功能；保存仅允许实际力控臂')
    operation.add_argument('--remote-force', choices=('on', 'off'), help='设置远端力许可；右键重力偏好开启时远端力静默')
    operation.add_argument('--dry-run', action='store_true', help='仅打印请求，不连接设备')
    recording = parser.add_argument_group('记录')
    recording.add_argument('--output', type=Path, default=OUTPUT_PATH, help='JSON会话记录，不覆盖已有文件')
    args = parser.parse_args(argv)
    from alicia_d_sdk.diagnostics.grip_config_cli import run_grip_configuration
    from alicia_d_sdk.diagnostics.example_runner import demo_exit_code
    try:
        return run_grip_configuration(args)
    except (Exception, KeyboardInterrupt) as error:
        return demo_exit_code(error)


if __name__ == '__main__':
    raise SystemExit(main())
