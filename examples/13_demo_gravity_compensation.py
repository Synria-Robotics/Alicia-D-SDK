## @file
## @brief 板端重力补偿、六轴反馈和构型设置。
"""13号板端重力补偿与六轴反馈曲线，支持固件6.1.9与6.2.0。"""
import argparse
from pathlib import Path
import sys

# 逐轴配置按J1～J6排列。
PORT = ""                                         ##< @brief 串口；留空自动发现，指定后失败直接结束。
FEEDBACK_INTERVAL_S = 0.05                        ##< @brief 图形界面串口反馈查询间隔，单位s。
PEAK_CURRENTS_A = [0.0, 5.8, 3.0, 0.8, 0.8, 0.0]  ##< @brief 六轴双向电流峰值，单位A；零峰值禁用该轴滑块。
TORQUE_GAINS_NM_PER_A = [2.0398] * 6              ##< @brief 仅影响显示的未标定逐轴估算系数，单位N·m/A。
PROFILE_ID = 3                                    ##< @brief 板端重力模型编号；可用性由固件确认。
OUTPUT_PATH = None                                ##< @brief JSON路径；None自动保存到outputs下的对应分类。
CSV_PATH = None                                   ##< @brief 原始A反馈CSV的可选路径；空值按JSON会话路径生成。

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main(argv=None):
    """@brief 解析当前入口的参数，并依次执行配置、预览和窗口阶段。
    @param argv 命令行参数序列；为空时读取当前进程参数。
    @return 进程退出码或对应工具的明确结果；正常命令返回0。
    """
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    connection = parser.add_argument_group('连接')
    connection.add_argument('--port', default=PORT, help='留空自动扫描D系列串口')
    connection.add_argument('--debug', action='store_true', help='详细连接诊断')

    operation = parser.add_argument_group('运行与显示')
    mode = operation.add_mutually_exclusive_group()
    mode.add_argument('--dry-run', action='store_true', help='仅打印配置，不创建窗口或连接')
    mode.add_argument('--observe', action='store_true', help='只读观察；退出不改变设备出力')
    mode.add_argument('--preview', action='store_true', help='模拟数据窗口，不连接设备')
    operation.add_argument('--interval', type=float, default=FEEDBACK_INTERVAL_S, help='反馈查询间隔，单位s')
    operation.add_argument('--peak-currents', type=float, nargs=6, default=PEAK_CURRENTS_A, metavar='A', help='六轴双向电流峰值，单位A；零峰值轴禁用滑块')
    operation.add_argument('--torque-gains', type=float, nargs=6, default=TORQUE_GAINS_NM_PER_A, metavar='NM_PER_A', help='未标定的显示估算系数，单位N·m/A')
    operation.add_argument('--profile-id', type=int, default=PROFILE_ID, help='板端重力模型编号')
    mounting = parser.add_argument_group('安装构型：独立查询或保存后退出')
    mounting_mode = mounting.add_mutually_exclusive_group()
    mounting_mode.add_argument('--get-mount', action='store_true', help='只读查询安装构型')
    mounting_mode.add_argument('--set-mount', choices=('current', 'flipped180'), help='确认后永久保存安装构型，重启生效')
    recording = parser.add_argument_group('记录')
    recording.add_argument('--output', type=Path, default=OUTPUT_PATH, help='JSON会话路径，不覆盖；默认放仓库outputs/gravity/')
    recording.add_argument('--csv', type=Path, default=CSV_PATH, help='原始电流A的CSV路径，不覆盖')

    # 已有调用的兼容参数，不影响当前窗口行为，也不占用正常帮助。
    parser.add_argument('--current-pose', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    # 2. 构型命令独立执行，不创建GUI，也不自动改变已有出力。
    if (args.get_mount or args.set_mount is not None) and (
            args.observe or args.preview or args.csv):
        parser.error('构型操作不能与--observe、--preview或--csv混用')

    from alicia_d_sdk.diagnostics.example_runner import demo_exit_code

    try:
        if args.get_mount or args.set_mount is not None:
            from alicia_d_sdk.diagnostics.mount_config_cli import run_mount_configuration
            return run_mount_configuration(args)

        # 3. 建立并验证配置；此时不连接设备，不改变出力。
        from alicia_d_sdk.diagnostics.current_demo_gui import (
            DemoConfig, create_demo_window, describe_demo_config,
        )
        config = DemoConfig(
            mode='gravity', port=args.port, profile_id=args.profile_id,
            peaks=tuple(args.peak_currents), torque_gains=tuple(args.torque_gains),
            interval=args.interval, observe=args.observe, preview=args.preview,
            output=args.output, csv_path=args.csv,
        )

        # 4. 离线参数预览到此结束；不导入Tk，也不枚举串口。
        if args.dry_run:
            describe_demo_config(config)
            return 0

        # 5. 创建窗口，进入事件循环。连接/启动/停止由按钮分别触发。
        window = create_demo_window(config, debug=args.debug)
        window.run()
        return 0
    except (Exception, KeyboardInterrupt) as error:
        return demo_exit_code(error)


if __name__ == '__main__':
    raise SystemExit(main())
