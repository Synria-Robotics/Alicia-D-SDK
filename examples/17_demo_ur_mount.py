## @file
## @brief UR示教臂安装构型：默认只读查询，显式参数确认后保存。
"""17号UR安装构型：current为标准UR，flipped180为异型UR；V需固件>=6.2.1并固定异型，旧U保存后重启生效。"""
import argparse
from pathlib import Path
import sys

PORT = ''          ##< @brief 串口；留空自动发现，指定后失败直接结束。
OUTPUT_PATH = None  ##< @brief JSON记录路径；None保存到仓库outputs/mount/，已有文件不覆盖。

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main(argv=None):
    """@brief 解析参数，默认查询；显式设置时核验、确认、单次保存并回读。
    @param argv 命令行参数序列；为空时读取当前进程参数。
    @return 成功或主动取消为0，失败为1，键盘中断为130。
    """
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    connection = parser.add_argument_group('连接')
    connection.add_argument('--port', default=PORT, help='留空自动扫描D系列串口，连接后核验UR产品身份')
    operation = parser.add_argument_group('构型：默认只读查询')
    operation.add_argument('--set-mount', choices=('current', 'flipped180'), help='确认后永久保存；U/ADLU力控允许两种安装，V力控仅允许flipped180，非力控不允许保存')
    operation.add_argument('--dry-run', action='store_true', help='仅打印操作配置，不连接设备或保存')
    recording = parser.add_argument_group('记录')
    recording.add_argument('--output', type=Path, default=OUTPUT_PATH, help='JSON记录路径，不覆盖；默认放仓库outputs/mount/')
    args = parser.parse_args(argv)

    from alicia_d_sdk.diagnostics.example_runner import demo_exit_code
    from alicia_d_sdk.diagnostics.mount_config_cli import run_mount_configuration

    try:
        # 同一连接内核验UR身份，复用查询、人工确认、单次保存及回读阶段。
        return run_mount_configuration(args, ur_only=True)
    except (Exception, KeyboardInterrupt) as error:
        return demo_exit_code(error)


if __name__ == '__main__':
    raise SystemExit(main())
