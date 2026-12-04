# Copyright (c) 2025 Synria Robotics Co., Ltd.
# Licensed under the MIT License.
#
# Author: Synria Robotics Team
# Website: https://synriarobotics.ai

"""
Demo: Robot torque control

Warning: 
- Ensure no obstacles around the robot arm before calibration
- When torque is disabled, manually support the robot arm
"""

import alicia_d_sdk
from alicia_d_sdk.utils.logger import logger

def main(args):
    """Execute robot torque control.
    
    :param args: Command line arguments containing port
    """
    # Initialize robot instance
    robot = alicia_d_sdk.create_robot(
        port=args.port,
    )
    if not robot.is_connected():
        raise SystemExit(1)
    
    try:
        logger.warning("Please manually hold the robot arm!!!")
        input("Press Enter to disable torque...")
        if not robot.torque_control('off'):
            logger.warning("Torque-disable request failed; no further commands will be sent.")
            return
        
        input("Press Enter to re-enable torque (Ctrl+C to exit without re-enabling)...")
        if not robot.torque_control('on'):
            logger.warning("Torque-enable request failed; output state is unconfirmed.")
            return
        logger.info("Torque-enable request sent.")
        
    
    except (KeyboardInterrupt, EOFError):
        # 主动取消只断开连接，不补发失能或恢复力矩指令。
        print()
        logger.info("已取消后续操作，不再发送力矩切换指令。")

    except Exception as e:
        print(f"✗ Error: {e}")
        
        import traceback
        traceback.print_exc()
    
    finally:
        robot.disconnect()


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description="Robot torque switch program")
    
    # Robot configuration
    parser.add_argument('--port', type=str, default="", help="Serial port (e.g. /dev/ttyUSB0 or COM3)")
    args = parser.parse_args()

    main(args)
