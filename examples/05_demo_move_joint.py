# Copyright (c) 2025 Synria Robotics Co., Ltd.
# Licensed under the MIT License.
#
# Author: Synria Robotics Team
# Website: https://synriarobotics.ai

"""
Demo: Control robot to move to target joint positions using move_to_joint_state

Features:
- Support degree and radian input
- Automatic joint angle interpolation
- Adjustable motion speed
"""

import alicia_d_sdk
import time
from alicia_d_sdk.diagnostics.joint_motion import inspect_position_motion, report_motion_failure

def main(args):
    """Control robot joint movements.
    
    :param args: Command line arguments
    """
    # Initialize robot instance
    robot = alicia_d_sdk.create_robot(port=args.port)
    if not robot.is_connected():
        raise SystemExit(1)


    motion_started = False
    try:
        inspect_position_motion(robot.servo_driver)
        # Set target joint positions in degrees
        target_joints_deg = [-30, -30.0, 30.0, 20.0, -20.0, 10.0]
        motion_started = True
        robot.set_home(speed_deg_s=args.speed_deg_s)
        current = robot.get_robot_state("joint")
        if current is None or len(current) != 6 or not all(abs(value) <= 0.1 for value in current):
            raise RuntimeError('首次回零未到位，停止后续目标')
        time.sleep(1)
        # Use unified joint and gripper target interface
        reached = robot.set_robot_state(
            target_joints=target_joints_deg,
            joint_format='deg',
            speed_deg_s=args.speed_deg_s,
            wait_for_completion=True
        )
        if not reached:
            raise RuntimeError('目标姿态未到位，停止后续目标')
        time.sleep(1)
        robot.set_home(speed_deg_s=args.speed_deg_s)
        current = robot.get_robot_state("joint")
        if current is None or len(current) != 6 or not all(abs(value) <= 0.1 for value in current):
            raise RuntimeError('最终回零未到位')

    except KeyboardInterrupt:
        print("\n✗ Processing interrupted")
    except Exception as error:
        print(f"运动已暂停：{error}")
        print("停止发送后续目标；当前目标和出力未自动更改。", flush=True)
        if motion_started:
            report_motion_failure(robot.servo_driver)
    finally:
        robot.disconnect()


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="机械臂运动控制示例")
    
    parser.add_argument('--port', type=str, default="", help="串口端口 (例如: /dev/ttyUSB0 或 COM3)")
    parser.add_argument('--speed_deg_s', type=int, default=10,  help="关节运动速度 (单位: 度/秒，默认: 10，范围: 10-400度/秒)")
    args = parser.parse_args()
    main(args)