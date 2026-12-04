# Copyright (c) 2025 Synria Robotics Co., Ltd.
# Licensed under the MIT License.
#
# Author: Synria Robotics Team
# Website: https://synriarobotics.ai

## @file
## @brief 按控制板版本与六轴型号选择标准或力控永久调零。
"""02号统一永久调零：旧版本标准路径，新版本先判断六轴型号。

步骤：连接与只读识别 → 确认托稳并失能 → 摆好机械零姿态 → 确认写入一次。
此操作改变永久零点，需要工装或可靠的机械零姿态参考；结束不自动恢复力矩。
--status仅查询，不关闭出力、不写零点。详细诊断和文件记录均需显式开启。
"""
import argparse
from pathlib import Path
import sys

## @brief 留空使用Windows/Ubuntu共享自动发现；指定端口失败不切换设备。
PORT = ''
## @brief 单次只读查询上限，单位s。
READ_TIMEOUT_S = 1.0
## @brief 永久调零事务等待上限，单位s；超时不重发。
CALIBRATION_TIMEOUT_S = 30.0
## @brief 默认不记录；可显式指定outputs/zero/下的新JSON文件。
OUTPUT_PATH = None

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main(argv=None):
    """@brief 解析参数并明确展示统一调零阶段，调用SDK共用调零会话。
    @param argv 命令行参数序列；为空时读取进程参数。
    @return 成功或主动取消为0，失败为1，键盘中断为130。
    """
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    connection = parser.add_argument_group('连接')
    connection.add_argument('--port', default=PORT, help='留空自动扫描D系列串口')
    connection.add_argument('--debug', action='store_true', help='显示原始诊断和异常回溯')
    operation = parser.add_argument_group('查询与调零')
    operation.add_argument('--status', action='store_true', help='只读查看类型及调零状态')
    operation.add_argument('--read-timeout', type=float, default=READ_TIMEOUT_S, help='只读查询超时，单位s')
    operation.add_argument('--timeout', type=float, default=CALIBRATION_TIMEOUT_S, help='调零等待上限，单位s；超时不重发')
    recording = parser.add_argument_group('可选记录')
    recording.add_argument(
        '--output', type=Path, default=OUTPUT_PATH,
        help='指定新JSON文件才记录，例如outputs/zero/session.json',
    )
    args = parser.parse_args(argv)
    args.calibrate = not args.status
    args.hls_only = False

    from alicia_d_sdk.diagnostics.zero_calibration_cli import ZeroCalibrationSession, zero_exit_code

    try:
        with ZeroCalibrationSession(args) as session:
            # 1. 单连接验证版本；新版本先读取六轴型号，未知或混装在控制前拒绝。
            session.connect()
            session.read_status()
            if args.calibrate:
                # 2. 托稳确认后才关闭出力；随后确认机械零姿态并永久写入一次。
                session.confirm_support_and_disable()
                session.confirm_zero_pose()
                session.calibrate_once()
        return 0
    except (Exception, KeyboardInterrupt) as error:
        return zero_exit_code(error, debug=args.debug)


if __name__ == '__main__':
    raise SystemExit(main())
