# Copyright (c) 2025 Synria Robotics Co., Ltd.
# Licensed under the MIT License.
#
# Author: Synria Robotics Team
# Website: https://synriarobotics.ai

"""
Demo: Read robot firmware version
"""

import alicia_d_sdk
from alicia_d_sdk.utils.logger import logger

def main(args):
    """Read and print robot firmware version.

    :param args: Command line arguments containing port
    """
    # Initialize robot instance
    robot = alicia_d_sdk.create_robot(port=args.port)
    if not robot.is_connected():
        raise SystemExit(1)

    try:
        robot_version = robot.get_robot_state("version")
        if robot_version:
            logger.info(
                "Version info: "
                f"Unique ID = {robot_version.get('serial_number')}, "
                f"Hardware Version = {robot_version.get('hardware_version')}, "
                f"Firmware Version = {robot_version.get('firmware_version')}"
            )
        
        # 6.2.0起显式读取启动角色；低版本保留原流程，不发送新协议。
        if robot_version:
            parts = str(robot_version.get('firmware_version', '')).split('.')
            if len(parts) == 3 and all(part.isdigit() for part in parts) and tuple(map(int, parts)) >= (6, 2, 0):
                role = robot.get_robot_role()
                names = {'leader': 'Leader', 'follower': 'Follower', 'unknown': 'Unknown'}
                logger.info(f"Declared role: {names[role['declared_role']]}")
                logger.info(f"Firmware-confirmed role: {names[role['confirmed_role']]}")
                if role['query_status'] != 'ok':
                    logger.warning(f"角色查询未确认：{role['query_status']}，{role.get('error', '')}")
                elif role['confirmed_role'] == 'unknown':
                    logger.warning(f"启动角色未确认：{role['confirmation_reason']}，"
                                   f"预期位图={role['expected_servo_mask']:#05x}，实际位图={role['startup_servo_mask']:#05x}")

        gripper_type = robot.get_robot_state("gripper_type")
        if gripper_type:
            logger.info(f"Gripper type: {gripper_type}")

    except KeyboardInterrupt:
        logger.info("\nOperation interrupted by user")

    except Exception as e:
        logger.error(f"An unexpected error occurred: {e}")

    finally:
        robot.disconnect()


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description="Read robot firmware version")

    # Robot configuration
    parser.add_argument('--port', type=str, default="", help="Serial port (e.g. /dev/ttyUSB0 or COM3)")
    args = parser.parse_args()

    main(args)