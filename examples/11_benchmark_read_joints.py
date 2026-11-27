# Copyright (c) 2025 Synria Robotics Co., Ltd.
# Licensed under the MIT License.
#
# Author: Synria Robotics Team
# Website: https://synriarobotics.ai

"""
Benchmark: Read joint angles frequency

Features:
- Benchmark API query frequency (includes request and response waiting)
- Benchmark valid joint frames independently of joint movement
"""

import time
import argparse
import alicia_d_sdk
import numpy as np

def main(args):
    """@brief 测量关节查询和新帧频率，不改变模式、目标或出力。
    @param args 原有串口、夹爪、时长和fast参数。
    @return 无返回值；输出测量结果并关闭本次连接。
    """
    if not np.isfinite(args.duration) or args.duration <= 0:
        raise ValueError("Duration must be a finite positive number of seconds")

    robot = alicia_d_sdk.create_robot(
        port=args.port,
        gripper_type=args.gripper_type
    )
    if not robot.is_connected():
        raise SystemExit(1)

    driver = robot.servo_driver
    original_interval = driver.thread_update_interval
    try:
        print(f"\nBenchmark started (Duration: {args.duration}s)")
        print("-" * 50)
        print(f"Default update interval: {original_interval:.4f} s")

        if args.fast:
            if original_interval == 0.001:
                print("Update interval is already 0.001s; --fast does not lower it further")
            else:
                print("Enabling fast mode: setting update interval to 0.001s")
            driver.thread_update_interval = 0.001

        print("Collecting data...")
        count_api_calls = 0
        count_value_changes = 0
        last_joints = None
        collection_error = None
        # 以测试前快照排除初始化及旧缓存；统计读取不发送额外查询。
        initial_joint_stats = driver.get_joint_update_stats()
        initial_serial_stats = driver.serial_comm.get_processing_stats()
        reader_started = driver.get_update_thread_status()["running"]
        start_time = time.perf_counter()
        end_time = start_time + args.duration

        while time.perf_counter() < end_time:
            try:
                joints = robot.get_robot_state("joint")
            except Exception as error:
                collection_error = str(error)
                break
            count_api_calls += 1
            if joints is not None:
                if last_joints is not None and joints != last_joints:
                    count_value_changes += 1
                last_joints = list(joints)

        final_joint_stats = driver.get_joint_update_stats()
        final_serial_stats = driver.serial_comm.get_processing_stats()
        actual_duration = time.perf_counter() - start_time
        count_data_updates = final_joint_stats["frames_received"] - initial_joint_stats["frames_received"]
        processed = final_serial_stats["frames_processed"] - initial_serial_stats["frames_processed"]
        dropped = final_serial_stats["frames_dropped"] - initial_serial_stats["frames_dropped"]
        reader_running = driver.get_update_thread_status()["running"]
        last_received = final_joint_stats["last_received_monotonic_s"]
        age = time.monotonic() - last_received if last_received is not None else None

        if actual_duration <= 0 or min(count_data_updates, processed, dropped) < 0:
            raise RuntimeError("Measurement interval or counter lifetime changed; rates are invalid")

        print("-" * 50)
        print(f"Results ({actual_duration:.2f}s):")
        print(f"1. API Read Frequency:  {count_api_calls / actual_duration:10.2f} Hz")
        print("   (Completed API queries, including request and response waiting)")
        print(f"2. Data Update Frequency: {count_data_updates / actual_duration:9.2f} Hz")
        print("   (Valid joint frames parsed during this test, including identical angles)")
        print(f"   Joint Value Changes: {count_value_changes}")
        age_text = f"{age:.3f} s" if age is not None else "N/A"
        print(f"   Last Joint Frame Age: {age_text} (host parse time)")
        print(f"   Reader Running: start={reader_started}, end={reader_running}")

        print("\nSerial Stats:")
        print(f"  - Frames Processed: {processed}")
        print(f"  - Frames Dropped:   {dropped} (Invalid candidates; not device packet loss)")
        print(f"  - Buffer Size:      {final_serial_stats['buffer_size']}")
        print("-" * 50)
        print("Note: Rates are host observations; query mode and transport affect the result.")
        print("      --fast changes SDK reader sleep only, not the device reporting rate.")

        if collection_error is not None:
            print(f"Warning: Joint query failed: {collection_error}")
        if not reader_started or not reader_running:
            print("Warning: State update thread was not running throughout the test.")
        if count_data_updates == 0:
            if processed == 0:
                print("Warning: No valid frames were received during the test.")
            else:
                print("Warning: Frames arrived, but no new joint frame was parsed.")
        if age is not None and age > 1.0:
            print("Warning: Latest joint frame is older than 1.0s (host observation).")

    except KeyboardInterrupt:
        print("\n✗ Benchmark interrupted")
    except Exception as e:
        print(f"✗ Error: {e}")
        import traceback
        traceback.print_exc()
    finally:
        driver.thread_update_interval = original_interval
        robot.disconnect()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description="Benchmark robot joint reading frequency")
    
    # Serial port settings
    parser.add_argument('--port', type=str, default="", help="Serial port (e.g. /dev/ttyUSB0 or COM3)")
    parser.add_argument('--gripper_type', type=str, default=None, help="Gripper type (50mm or 100mm)")
    
    # Benchmark settings
    parser.add_argument('--duration', type=float, default=5.0, help="Benchmark duration in seconds (default: 5.0)")
    parser.add_argument('--fast', action='store_true', help="Set SDK reader sleep to 1ms; does not change the device reporting rate")
    
    args = parser.parse_args()
    
    main(args)
