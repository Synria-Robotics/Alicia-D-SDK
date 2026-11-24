## @file
## @brief 当前专项demo；文件头配置与main中的完整参数、业务阶段直接可见。
"""17号力控调零兼容入口：默认只读；--calibrate两步确认后永久写入一次。

执行阶段：连接 → 版本及六轴型号识别 → 查询 → 托稳失能 → 零姿态确认 → 单次写入。
共用02号业务实现；只允许力控型号。默认不生成记录，退出不自动恢复力矩。
"""
import argparse
from pathlib import Path
import sys

# 常改配置；超时单位s。调零超时也不自动重发。
## @brief 默认串口；留空按共享连接规则自动发现。
PORT = ""  # 留空自动发现Windows/Ubuntu串口
## @brief 单次零位只读查询超时，单位s。
READ_TIMEOUT_S = 1.0
## @brief 整次永久调零等待上限，单位s；超时不自动重发。
CALIBRATION_TIMEOUT_S = 30.0
## @brief JSON记录的可选路径；空值由SDK生成时间戳路径。
OUTPUT_PATH = None  # None表示不生成记录
## @brief 仅记录关联的URDF说明，不加载或修改实际模型。
URDF_REFERENCE = None  # 仅写入记录，不加载或改变模型

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main(argv=None):
    """@brief 明确列出查询和单次永久调零阶段；辅助实现留在SDK。
    @param argv 命令行参数序列；为空时读取当前进程参数。
    @return 进程退出码或对应工具的明确结果；正常命令返回0。
    """
    # 1. 参数定义与默认值。
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    connection = parser.add_argument_group('连接')
    connection.add_argument('--port', default=PORT, help='留空自动扫描D系列串口')
    connection.add_argument('--debug', action='store_true', help='显示原始状态及异常回溯')
    operation = parser.add_argument_group('查询与调零')
    operation.add_argument(
        '--calibrate', action='store_true', help='确认URDF机械零姿态后永久写入一次',
    )
    operation.add_argument(
        '--read-timeout', type=float, default=READ_TIMEOUT_S, help='只读查询超时，单位s',
    )
    operation.add_argument(
        '--timeout', type=float, default=CALIBRATION_TIMEOUT_S,
        help='整次调零超时，单位s；超时不重发',
    )
    recording = parser.add_argument_group('记录')
    recording.add_argument(
        '--output', type=Path, default=OUTPUT_PATH, help='指定新JSON文件才记录，例如outputs/zero/session.json',
    )
    recording.add_argument(
        '--urdf-reference', default=URDF_REFERENCE, help='可选URDF引用，仅记录关联',
    )
    args = parser.parse_args(argv)
    args.hls_only = True

    from alicia_d_sdk.diagnostics.zero_calibration_cli import ZeroCalibrationSession, zero_exit_code

    try:
        # 2. 检查参数；退出时断开连接，仅显式指定output时保存记录。
        with ZeroCalibrationSession(args) as session:
            # 3. 版本及型号只读识别；未指定--calibrate时不会改变出力或零点。
            session.connect()
            session.read_status()

            # 4. 本次人工确认后才允许永久写一次；失败或超时不重发。
            if args.calibrate:
                session.confirm_support_and_disable()
                session.confirm_zero_pose()
                session.calibrate_once()
        return 0
    except (Exception, KeyboardInterrupt) as error:
        return zero_exit_code(error, debug=args.debug)


if __name__ == '__main__':
    raise SystemExit(main())
