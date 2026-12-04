# Copyright (c) 2025 Synria Robotics Co., Ltd.
# Licensed under the MIT License.
#
# Author: Synria Robotics Team
# Website: https://synriarobotics.ai

import os
import json
import time
import threading
from typing import List, Dict, Any, Optional
from datetime import datetime
import numpy as np

from alicia_d_sdk.utils.trajectory_utils import (
    record_waypoints_manual, _demo_has_gripper, _wait_for_replay_target,
)
from alicia_d_sdk.utils import precise_sleep


class DragTeaching:
    """简化的拖动示教类 - 直接记录关节状态"""

    def __init__(self, args, controller):
        self.args = args
        self.controller = controller
        self._recorded_sample_hz = None

    def setup(self):
        """初始化设置"""
        if self.args.save_motion:
            print(f"Motion name: {self.args.save_motion}")
        if self.args.mode == 'auto':
            print(f"Sampling frequency: {getattr(self.args, 'sample_hz', 100.0)} Hz")
        # Display replay/motion speed
        if hasattr(self.args, "speed_deg_s"):
            print(f"Joint speed: {self.args.speed_deg_s} deg/s")
        print("=" * 30)

    def manual_mode(self) -> List[Dict[str, Any]]:
        """手动模式 - 记录关键点"""
        return record_waypoints_manual(self.controller)

    def auto_mode(self) -> List[Dict[str, Any]]:
        """自动模式 - 连续记录"""
        print("\n=== Auto Mode ===")
        print("After disabling torque, drag the robot arm and the system will automatically record the trajectory")

        input("Press Enter to start...")
        if not self.controller.torque_control('off'):
            raise RuntimeError('关闭力矩请求发送失败，停止录制')
        print("[Safety] Torque-disable request sent; support the arm and confirm its state")
        self._recorded_sample_hz = getattr(self.args, 'sample_hz', 100.0)

        # 记录变量
        trajectory = []
        recording = threading.Event()

        def record_loop():
            """后台记录线程"""
            sample_hz = getattr(self.args, 'sample_hz', 100.0)
            interval = 1.0 / sample_hz
            # For high frequency (>= 100 Hz), use smaller spin_threshold for better efficiency
            # For lower frequencies, use larger spin_threshold to reduce CPU usage
            spin_threshold = 0.002 if interval <= 0.010 else 0.010  # 2ms for high freq, 10ms for low freq
            recording_start_time = time.time()

            while recording.is_set():
                loop_start = time.perf_counter()
                try:
                    state = self.controller.get_robot_state("joint_gripper")
                    if state is not None and state.angles is not None:
                        trajectory.append({
                            "t": time.time() - recording_start_time,
                            "q": state.angles,
                            "grip": state.gripper
                        })
                except Exception as e:
                    print(f"[Warning] Recording failed: {e}")

                # Calculate time taken by the sampling operation and use precise_sleep
                precise_sleep(interval - (time.perf_counter() - loop_start), spin_threshold=spin_threshold)

        try:
            input("Start dragging, press Enter to start recording...")
            recording.set()
            thread = threading.Thread(target=record_loop, daemon=True)
            thread.start()

            input("Press Enter to stop recording...")
            recording.clear()
            thread.join(timeout=1.0)

        finally:
            if not self.controller.torque_control('on'):
                raise RuntimeError('恢复力矩请求发送失败，未确认恢复状态')
            print("[Safety] Torque-enable request sent")

        print(f"[Complete] Recorded {len(trajectory)} points")
        return trajectory

    def replay_only_mode(self) -> Optional[List[Dict[str, Any]]]:
        """仅回放模式 - 加载已有数据"""
        print("\n=== Replay Only Mode ===")

        # 加载数据
        save_dir = os.path.join("example_motions", self.args.save_motion)
        traj_path = os.path.join(save_dir, "joint_traj.json")
        meta_path = os.path.join(save_dir, "meta.json")

        # 检查目录和文件是否存在
        if not os.path.exists(save_dir):
            print(f"[Error] Motion directory not found: {save_dir}")
            print("\nAvailable motions:")
            available = list_available_motions()
            if available:
                for motion in available[:5]:  # Show only first 5
                    print(f"  - {motion}")
                if len(available) > 5:
                    print(f"  ... and {len(available)-5} more motions")
                print(f"\nUse --list-motions to view full list")
            else:
                print("  No recorded motions found")
                print("  Please record a motion using auto or manual mode first")
            return None

        if not os.path.exists(traj_path):
            print(f"[Error] Trajectory file not found: {traj_path}")
            print("This motion may be corrupted or incomplete")
            return None

        if not os.path.exists(meta_path):
            print(f"[Warning] Metadata file not found: {meta_path}")
            print("Will continue loading with default settings")

        # 读取数据和元信息
        try:
            with open(traj_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
        except Exception as e:
            print(f"[Error] Failed to read trajectory file: {e}")
            return None

        # 读取元信息
        meta = {}
        if os.path.exists(meta_path):
            try:
                with open(meta_path, 'r', encoding='utf-8') as f:
                    meta = json.load(f)
            except Exception as e:
                print(f"[Warning] Failed to read metadata: {e}")

        # 更新模式为原始记录模式
        original_mode = meta.get('mode', 'auto')
        print(f"[Load] Trajectory: {len(data)} points")
        print(f"[Load] Original mode: {original_mode}")
        print(f"[Load] Created at: {meta.get('created_at', 'Unknown')}")
        print(f"[Load] Sampling frequency: {meta.get('sample_hz', 'Unknown')} Hz")

        # 临时保存原始参数并设置为原始模式
        self._original_mode = self.args.mode
        self.args.mode = original_mode
        self._recorded_sample_hz = meta.get('sample_hz')

        return data

    def save_data(self, data: List[Dict[str, Any]]) -> Optional[str]:
        """保存数据"""
        if not data:
            print("[Save] No data")
            return None

        # 创建保存目录
        save_dir = os.path.join("example_motions", self.args.save_motion)
        os.makedirs(save_dir, exist_ok=True)

        # 保存关节轨迹
        traj_path = os.path.join(save_dir, "joint_traj.json")
        with open(traj_path, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

        # 保存元信息
        meta = {
            "motion": self.args.save_motion,
            "mode": self.args.mode,  # 保存记录时的模式
            "created_at": datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            "count": len(data),
            "description": "拖动示教轨迹"
        }
        # 只有auto模式才保存采样频率
        if self.args.mode == 'auto':
            meta["sample_hz"] = getattr(self.args, 'sample_hz', 100.0)

        meta_path = os.path.join(save_dir, "meta.json")
        with open(meta_path, 'w', encoding='utf-8') as f:
            json.dump(meta, f, ensure_ascii=False, indent=2)

        print(f"[Save] Trajectory: {traj_path}")
        print(f"[Save] Metadata: {meta_path}")

        return save_dir

    def _replay_times(self, data):
        """@brief 还原auto记录的相对节奏；只使用记录时间或实际保存的采样率。"""
        try:
            values = np.asarray([point['t'] for point in data], dtype=float)
            if (np.all(np.isfinite(values)) and values[0] >= 0
                    and np.all(np.diff(values) > 0)):
                return values - values[0]
        except (KeyError, TypeError, ValueError):
            pass
        recorded_hz = self._recorded_sample_hz
        # 直接回放刚录制的auto数据时，args即本次实际采样配置。
        if recorded_hz is None and not hasattr(self, '_original_mode'):
            recorded_hz = getattr(self.args, 'sample_hz', None)
        try:
            recorded_hz = float(recorded_hz)
        except (TypeError, ValueError):
            recorded_hz = 0.0
        if not np.isfinite(recorded_hz) or recorded_hz <= 0:
            raise ValueError('auto记录缺少有效时间和已保存采样率，未发送运动目标')
        print(f"[Warning] Invalid/missing recorded times; using recorded sample_hz={recorded_hz:g}")
        return np.arange(len(data), dtype=float) / recorded_hz

    def replay(self, data: List[Dict[str, Any]]):
        """按原录制用途回放；失败停止续发，只有确认终点后才报告完成。"""
        if not data:
            return
        speed_deg_s = getattr(self.args, 'speed_deg_s', 10)
        mode = self.args.mode
        if mode not in ('manual', 'auto'):
            raise ValueError(f'Unsupported recorded mode: {mode}')
        has_gripper = _demo_has_gripper(self.controller)
        # 身份只在准备阶段读取缓存；旧文件的被动握把字段仍予保留。
        targets = []
        for point in data:
            joints = np.asarray(point['q'], dtype=float)
            if joints.shape != (6,) or not np.all(np.isfinite(joints)):
                raise ValueError('轨迹点必须包含六轴有效弧度，未发送运动目标')
            grip = point.get('grip') if has_gripper else None
            if grip is not None:
                if not np.isfinite(grip) or not 0 <= grip <= 1000:
                    raise ValueError('夹爪目标无效，未发送运动目标')
                grip = int(grip)
            targets.append((point['q'], grip))
        times = self._replay_times(data) if mode == 'auto' else None

        print("\n=== Trajectory Replay ===")
        print(f"Replay mode: {mode}")
        if input(f"Replay trajectory ({len(data)} points)? (y/n): ").strip().lower() != 'y':
            return
        print("[Replay] Starting...")
        print("[Replay] Moving to starting point (speed 30)...")
        try:
            if not self.controller.set_robot_state(
                target_joints=targets[0][0], gripper_value=targets[0][1],
                joint_format='rad', speed_deg_s=30, wait_for_completion=True,
            ):
                print("[Error] Starting point not confirmed; stopped sending targets")
                return
            time.sleep(0.001)
            print("[Replay] Starting trajectory playback...")
            print("[Replay] Using waypoint mode (wait for arrival)" if mode == 'manual'
                  else "[Replay] Using recorded timing (continuous)")
            start_time = time.perf_counter()
            for i, (joints, grip) in enumerate(targets):
                if times is not None:
                    delay = times[i] - (time.perf_counter() - start_time)
                    if delay > 0:
                        time.sleep(delay)
                kwargs = dict(target_joints=joints, gripper_value=grip, joint_format='rad',
                              speed_deg_s=speed_deg_s, wait_for_completion=mode == 'manual')
                if mode == 'auto':
                    kwargs['tolerance'] = 0.3  # 沿用原auto回放容差，仅终点核验使用。
                if not self.controller.set_robot_state(**kwargs):
                    print(f"[Error] Replay point {i+1} failed; stopped sending targets")
                    return
                print(f"[Replay] {i+1}/{len(data)}")
            if mode == 'auto' and not _wait_for_replay_target(
                self.controller, targets[-1][0], targets[-1][1], tolerance=0.3, timeout=10.0,
            ):
                print("[Error] Final target not confirmed; replay incomplete")
                return
        except Exception as error:
            print(f"[Error] Replay failed; stopped sending targets: {error}")
            return
        print("[Replay] Complete")


    def run(self):
        """运行主程序"""
        replay_only = self.args.mode == 'replay_only'
        try:
            # 对于replay_only模式，在setup之前先验证动作是否存在
            if self.args.mode == 'replay_only':
                if not self.args.save_motion:
                    print("[Error] Replay mode requires --save-motion parameter")
                    print("Use --list-motions to view available motions")
                    return

                # 检查动作是否存在
                save_dir = os.path.join("example_motions", self.args.save_motion)
                if not os.path.exists(save_dir):
                    print(f"[Error] Motion '{self.args.save_motion}' does not exist")
                    print("\nHint:")
                    available = list_available_motions()
                    if available:
                        print("Available motions:")
                        for motion in available[:3]:
                            print(f"  {motion}")
                        if len(available) > 3:
                            print(f"  ... and {len(available)-3} more")
                    else:
                        print("No recorded motions found, please record first")
                    return

            self.setup()

            # 根据模式执行不同操作
            if self.args.mode == 'manual':
                data = self.manual_mode()
            elif self.args.mode == 'auto':
                data = self.auto_mode()
            elif self.args.mode == 'replay_only':
                data = self.replay_only_mode()
            else:
                raise ValueError(f"Unsupported mode: {self.args.mode}")

            if data:
                # 只有非replay_only模式才保存数据
                if not replay_only:
                    save_dir = self.save_data(data)

                    if save_dir:
                        print(f"\n[Complete] Drag teaching completed!")
                        print(f"Data saved to: {save_dir}")
                else:
                    print(f"\n[Complete] Trajectory loading completed!")

                # 回放
                self.replay(data)

            else:
                print("[Complete] No data recorded or loading failed")

        except KeyboardInterrupt:
            print("\n[Interrupted] User interrupted")
        except Exception as e:
            print(f"[Error] Run failed: {e}")
        finally:
            if hasattr(self, '_original_mode'):
                self.args.mode = self._original_mode


def list_available_motions() -> List[str]:
    """列出所有可用的动作"""
    motions_dir = "example_motions"
    if not os.path.exists(motions_dir):
        return []

    motions = []
    for item in os.listdir(motions_dir):
        motion_path = os.path.join(motions_dir, item)
        if os.path.isdir(motion_path):
            # 检查是否有轨迹数据
            traj_file = os.path.join(motion_path, "joint_traj.json")
            if os.path.exists(traj_file):
                motions.append(item)

    return sorted(motions)


def print_available_motions():
    """打印所有可用的动作"""
    motions = list_available_motions()

    print("=== Available Motions List ===")
    if not motions:
        print("No recorded motions found")
        print("Please record a motion using auto or manual mode first")
        return

    print(f"Found {len(motions)} motions in example_motions/ directory:")

    for i, motion in enumerate(motions, 1):
        motion_dir = os.path.join("example_motions", motion)
        meta_path = os.path.join(motion_dir, "meta.json")

        # 读取动作信息
        info = f"{i:2d}. {motion}"
        if os.path.exists(meta_path):
            try:
                with open(meta_path, 'r', encoding='utf-8') as f:
                    meta = json.load(f)
                mode = meta.get('mode', 'unknown')
                created = meta.get('created_at', 'unknown')
                count = meta.get('count', 0)
                info += f" (mode: {mode}, points: {count}, created: {created})"
            except:
                pass

        print(info)

    print(f"\nUsage example:")
    print(f"python 08_demo_drag_teaching.py --mode replay_only --save-motion {motions[0]}")
