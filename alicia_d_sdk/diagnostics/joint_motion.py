## @file
## @brief 普通运动示例的只读检查和超时诊断，不管理模式、目标或出力。
"""普通运动不使用标定配置、补采电流门槛或静止采样。"""
import math

from alicia_d_sdk.hardware.product_identity import get_product_identity


def inspect_position_motion(driver):
    """@brief 对支持状态查询的示教臂只读检查普通位置运动条件。
    @param driver 已连接的驱动；STS旧固件沿用原使用方式。
    @return 无返回值；不满足条件时抛出RuntimeError，不发控制命令。
    """
    info = getattr(driver.serial_comm, 'version_info', None) or {}
    product = get_product_identity(info.get('serial_number'))
    if product is None or product.series != 'Alicia-D' or product.role != 'leader':
        return
    version = str(info.get('firmware_version', '')).split('.')
    if len(version) != 3 or not all(p.isdigit() for p in version):
        raise RuntimeError('控制板版本未确认，未发送运动目标')
    if tuple(map(int, version)) < (6, 1, 9):
        return
    state = driver.get_force_status(timeout=1.)
    if not state:
        raise RuntimeError('控制状态未确认，未发送运动目标')
    identities = state.get('identity', [])
    if len(identities) != 6 or any(j.get('model_major') not in (9, 10) for j in identities):
        raise RuntimeError('六轴型号尚未确认，未发送运动目标')
    if all(j['model_major'] == 10 for j in identities):
        capabilities = driver.get_native_position_capabilities(timeout=1.)
        if not capabilities or not capabilities.get('supported'):
            raise RuntimeError('请先更新HLS速度修复固件；未发送运动目标')
    feedback = driver.get_current_feedback(timeout=1.)
    if not feedback:
        raise RuntimeError('位置反馈未确认，未发送运动目标')
    if state.get('fault') or feedback.get('fault'):
        raise RuntimeError(f"当前故障：状态={state.get('fault')}，反馈={feedback.get('fault')}")
    if state.get('phase') == 1 or feedback.get('phase') == 1 or feedback.get('transition'):
        raise RuntimeError('已有控制事务或模式切换在执行，未发送运动目标')
    if (state.get('physical_mode') != 0 or state.get('requested_physical_mode') != 0
            or feedback.get('physical_mode') != 0
            or state.get('current_source') != 0 or feedback.get('current_source') != 0):
        raise RuntimeError('请先显式设置普通位置模式；05号不会自动切换模式')
    if (not state.get('torque_requested') or not state.get('torque_enabled')
            or feedback.get('flags', 0) & 6 != 6):
        raise RuntimeError('请先通过01号或torque_control启动力矩；05号不会自动使能')
    if (state.get('position_capable_mask') != 63 or state.get('feedback_valid_mask') != 63
            or feedback.get('feedback_valid_mask') != 63 or feedback.get('flags', 1) & 1
            or not 0 <= feedback.get('sample_age_ms', math.inf) <= 20):
        raise RuntimeError('六轴位置能力或反馈新鲜度不满足要求，未发送运动目标')


def report_motion_failure(driver):
    """@brief 超时后只读输出六轴位置、电流及当前状态，不修改目标。
    @param driver 本次运动的同一已连接驱动。
    @return 无返回值；诊断失败只报告原因，不掩盖原运动失败。
    """
    try:
        state = driver.get_force_status(timeout=1.)
        feedback = driver.get_current_feedback(timeout=1.)
        if not state or not feedback:
            raise RuntimeError('状态或反馈查询超时')
        print(f"运动诊断：mode={state.get('physical_mode')}，fault={state.get('fault')}/"
              f"{feedback.get('fault')}，age={feedback.get('sample_age_ms')}ms，"
              f"上次请求result/phase={state.get('result')}/{state.get('phase')}", flush=True)
        for axis, joint in enumerate(feedback.get('joints', []), 1):
            print(f"J{axis}：raw={joint.get('position')}，current={joint.get('measured_ampere')} A，"
                  f"valid={joint.get('valid')}", flush=True)
    except Exception as error:
        print(f"运动诊断未完成：{error}", flush=True)
