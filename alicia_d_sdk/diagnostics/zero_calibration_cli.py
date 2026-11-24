## @file
## @brief 02/17共用的类型识别、两步确认和单次永久调零会话。
"""只读识别先于控制；退出不恢复力矩，记录默认关闭。"""
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import re
import time
import traceback

from alicia_d_sdk.hardware.connection_discovery import ConnectionDiscoveryError
from alicia_d_sdk.hardware.servo_driver import ServoDriver
from alicia_d_sdk.utils.logger import logger

## @brief 开始要求六轴型号查询的最低控制板固件版本。
MODEL_QUERY_VERSION = (6, 1, 9)
## @brief 现行板端永久调零失败原因的中文解释，编号不改变线协议。
ZERO_REASONS = (
    '无失败原因', '外部停止或故障取消', '等待超时', '舵机响应无效',
    '舵机型号不符合调零要求', '未处于位置模式', '扭矩尚未关闭',
    '舵机状态异常或仍在移动', '零位位置核验失败', '解除写保护未确认',
    '恢复写保护未确认',
)
## @brief 只读阶段名称，不把历史完成当成本次完成。
ZERO_PHASES = ('空闲', '正在调零', '正在恢复写保护', '上次调零完成', '上次调零失败')


class ZeroCalibrationCancelled(RuntimeError):
    """@brief 用户取消后续操作，不代表板端已接受的事务被撤销。"""


def classify_zero_device(version, identities=None):
    """@brief 按板端版本和型号寄存器3/4选择路径，不比较舵机固件版本。
    @param version 同一已验证连接返回的控制板点分版本。
    @param identities 现有只读接口的六轴身份列表，缺失时为空。
    @return 含route、legacy和六轴models的判定，未知路径为unsupported。
    @exception ValueError 控制板版本不能解析时拒绝操作。
    """
    if not isinstance(version, str) or not re.fullmatch(r'\d+\.\d+\.\d+', version):
        raise ValueError('固件版本无效，无法判断调零路径')
    numbers = tuple(map(int, version.split('.')))
    if numbers == (0, 0, 0):
        raise ValueError('固件版本无效，无法判断调零路径')
    if numbers < MODEL_QUERY_VERSION:
        return dict(route='standard', legacy=True, models=[(None, None)] * 6)
    models = []
    rows = identities if isinstance(identities, (tuple, list)) else []
    for index in range(6):
        row = rows[index] if index < len(rows) and isinstance(rows[index], dict) else {}
        values = tuple(row.get(key) for key in ('model_major', 'model_minor'))
        values = tuple(value if type(value) is int and 0 <= value <= 255 else None
                       for value in values)
        # 现有固件未初始化槽位为0/0，未取得身份的槽位为255/255。
        models.append((None, None) if values in ((0, 0), (255, 255)) else values)
    route = 'unsupported'
    if (len(rows) == 6 and all(None not in model for model in models)
            and len(set(models)) == 1):
        route = {9: 'standard', 10: 'hls'}.get(models[0][0], 'unsupported')
    return dict(route=route, legacy=False, models=models)


def zero_status_summary(status):
    """@brief 将板端调零摘要转换为中文阶段、关节和原因，不输出原始字典。
    @param status 经协议校验的零位摘要，没有有效响应时为空。
    @return 简短中文状态文本。
    """
    if not status:
        return '未取得有效调零状态'
    phase = status.get('phase')
    name = ZERO_PHASES[phase] if type(phase) is int and 0 <= phase < len(ZERO_PHASES) else f'未知阶段{phase}'
    if phase == 3 and status.get('completed') is False:
        name = '完成核验未通过'
    axis = status.get('current_axis', 0)
    if type(axis) is int and 1 <= axis <= 6:
        name += f'，J{axis}'
    reason = status.get('reason', 0)
    if reason:
        detail = (ZERO_REASONS[reason]
                  if type(reason) is int and 0 <= reason < len(ZERO_REASONS)
                  else f'未知原因码{reason}')
        name += f'：{detail}'
    mask = status.get('lock_unconfirmed_mask', 0)
    if mask:
        axes = '、'.join(f'J{i + 1}' for i in range(6) if mask & (1 << i))
        name += f'；{axes}写保护未确认'
    complete = status.get('complete_mask')
    if phase in (3, 4) and type(complete) is int and complete != 63:
        axes = '、'.join(f'J{i + 1}' for i in range(6) if not complete & (1 << i))
        name += f'；未确认完成：{axes}'
    return name


def open_zero_driver(port, *, debug=False):
    """@brief 只读验证D系列并保留原句柄，不限制恰为6.1.9或启动后台线程。
    @param port 可选指定端口，留空使用共享自动发现。
    @param debug 是否显示详细连接诊断。
    @return 本次会话独占的底层驱动。
    """
    driver = ServoDriver(port=port or '', debug_mode=debug)
    try:
        if not driver.serial_comm.connect():
            raise driver.serial_comm.last_connection_error
        return driver
    except BaseException as original:
        try:
            driver.disconnect()
        except Exception as cleanup:
            original.add_note(f'连接失败后的关闭错误：{cleanup}')
        raise


class ZeroCalibrationSession:
    """@brief 02/17共用会话，识别、确认、失能和写入分阶段执行。"""

    def __init__(self, args):
        if any(not math.isfinite(value) or value <= 0
               for value in (args.read_timeout, args.timeout)):
            raise ValueError('调零超时必须为有限正数，单位秒')
        self.args = args
        self.driver = None
        self.stream = None
        self.output = getattr(args, 'output', None)
        self.device = None
        self.report = dict(
            schema_version=2, started_utc=datetime.now(timezone.utc).isoformat(), port=args.port,
            operation='permanent_zero' if args.calibrate else 'status_only', outcome='incomplete',
            permanent_write_attempted=False, support_confirmed=False, prepared=False,
            operator_confirmed_urdf_zero_pose=False,
            urdf_reference=getattr(args, 'urdf_reference', None), mechanical_direction_verified=False,
        )

    def __enter__(self):
        if self.output is not None:
            self.output = Path(self.output)
            self.output.parent.mkdir(parents=True, exist_ok=True)
            self.stream = self.output.open('x', encoding='utf-8')
        return self

    def _detail(self, name, value):
        self.report[name] = value
        if getattr(self.args, 'debug', False):
            logger.info(f'诊断 {name}：{json.dumps(value, ensure_ascii=False)}')

    def connect(self):
        """@brief 建立唯一连接并复用握手版本，不加载运动学模型。
        @return 无返回值。
        """
        self.driver = open_zero_driver(self.args.port, debug=getattr(self.args, 'debug', False))
        self.report['firmware'] = dict(self.driver.serial_comm.version_info)
        self.report['port'] = getattr(self.driver.serial_comm, '_selected_port',
                                      self.driver.serial_comm.port_name)

    def read_status(self):
        """@brief 判断板端版本与六轴型号，再查询适用的力控调零状态。
        @return 力控零位摘要或标准路径判定。
        @exception RuntimeError 型号不一致、未知或板端状态不可读时拒绝。
        """
        version = self.report['firmware'].get('firmware_version') or self.report['firmware'].get('version')
        initial = classify_zero_device(version)
        force = None
        query_error = None
        if not initial['legacy']:
            try:
                force = self.driver.get_force_status(timeout=self.args.read_timeout)
            except Exception as error:
                query_error = error
                self._detail('model_query_error', str(error))
            self._detail('initial_force_status', force)
        self.device = classify_zero_device(version, force.get('identity') if force else None)
        self.report['device'] = self.device
        route = self.device['route']
        if route == 'unsupported':
            for axis, model in enumerate(self.device['models'], 1):
                values = ' / '.join('未知' if value is None else str(value) for value in model)
                logger.info(f'J{axis}：型号 {values}')
            raise RuntimeError('电机型号不一致或未知，当前逻辑无法调零') from query_error
        if self.device['legacy']:
            logger.info(f'固件 {version}：使用旧版本标准调零，未读取舵机型号。')
        else:
            major, minor = self.device['models'][0]
            kind = '力控' if route == 'hls' else '标准'
            logger.info(f"六轴型号均为 {major} / {minor}，使用\033[32m{kind}\033[34m调零。")
        if getattr(self.args, 'hls_only', True) and route != 'hls':
            raise RuntimeError('标准舵机请使用02号调零；17号仅保留力控兼容入口')
        if route == 'hls':
            status = self.driver.hls_zero_calibration_status(timeout=self.args.read_timeout)
            self._detail('initial_status', status)
            if not status:
                raise RuntimeError('未取得有效力控调零状态，未发送控制或调零指令')
            logger.info(f'调零状态：{zero_status_summary(status)}。')
        else:
            status = self.device
        self.report['outcome'] = 'read_only'
        return status

    @staticmethod
    def _off(status):
        return bool(status and status.get('torque_requested') == 0
                    and status.get('torque_enabled') == 0)

    @classmethod
    def _parked(cls, status):
        return (cls._off(status) and status.get('physical_mode') == 0
                and status.get('requested_physical_mode') == 0
                and status.get('current_source') == 0 and status.get('fault') == 0
                and status.get('phase') == 0)

    def _wait(self, predicate, label):
        deadline = time.monotonic() + min(4., self.args.timeout)
        while time.monotonic() < deadline:
            remaining = max(.001, deadline - time.monotonic())
            status = self.driver.get_force_status(timeout=min(self.args.read_timeout, remaining))
            self.report['last_force_status'] = status
            if predicate(status):
                return status
            time.sleep(.025)
        raise RuntimeError(f'{label}未确认；保持支撑，未发送调零写入')

    def confirm_support_and_disable(self):
        """@brief 第一轮确认托稳后才关闭出力，力控分支核验POSITION/OFF。
        @return 无返回值。
        @exception RuntimeError 未识别、板端正忙或控制与失能未确认时拒绝。
        """
        if not self.device or self.device['route'] not in ('standard', 'hls'):
            raise RuntimeError('尚未完成型号识别，拒绝控制')
        status = self.report.get('initial_status') or {}
        if status.get('phase') in (1, 2) or status.get('lock_unconfirmed_mask'):
            raise RuntimeError(f'板端暂不允许新调零：{zero_status_summary(status)}')
        logger.warning('永久调零会改变内部零点，结束后不会自动恢复力矩。')
        if input('请可靠托稳整臂，按Enter关闭出力（其他输入取消）：').strip():
            raise ZeroCalibrationCancelled('已取消，未关闭出力或写零位')
        self.report['support_confirmed'] = True
        if self.device['route'] == 'hls':
            status = self.driver.get_force_status(timeout=self.args.read_timeout)
            if not status:
                raise RuntimeError('力控状态读取失败，未发送调零写入')
            if status.get('physical_mode') == 1 or status.get('current_source') != 0:
                result = self.driver.stop_current_output(timeout=min(4., self.args.timeout))
                self._detail('stop_result', result)
                if not result or not result.get('completed'):
                    raise RuntimeError('清除电流输出未确认，未发送调零写入')
            if not self.driver.acquire_info('torque_off', wait=False):
                raise RuntimeError('失能指令发送失败，未发送调零写入')
            status = self._wait(self._off, '失能')
            if not self._parked(status):
                result = self.driver.set_control_mode('position', timeout=min(4., self.args.timeout))
                self._detail('position_result', result)
                if not result or not result.get('completed'):
                    raise RuntimeError('恢复位置模式未确认，未发送调零写入')
            self._wait(self._parked, 'POSITION/失能及默认限流恢复')
            logger.info('已确认POSITION失能，请继续托稳并摆好机械零姿态。')
        else:
            if not self.driver.acquire_info('torque_off', wait=False):
                raise RuntimeError('失能指令发送失败，未发送调零写入')
            logger.info('已发送失能指令；请确认各关节已失能，再摆好机械零姿态。')
        self.report['prepared'] = True

    def confirm_zero_pose(self):
        """@brief 第二轮确认实物零姿态及当前失能，保留CALIBRATE文本兼容。
        @return 无返回值。
        @exception RuntimeError 尚未完成第一轮支撑和失能准备时拒绝。
        """
        if not self.report['prepared']:
            raise RuntimeError('尚未确认托稳并完成失能准备')
        answer = input('确认整臂已在机械零姿态、可靠支撑且失能，按Enter永久调零一次（q取消）：').strip()
        if answer not in ('', 'CALIBRATE'):
            raise ZeroCalibrationCancelled('已取消，未发送调零写入；不恢复力矩')
        self.report['operator_confirmed_urdf_zero_pose'] = True

    def calibrate_once(self):
        """@brief 最后核验后永久写入一次，标准协议不把发送成功当成完成。
        @return 力控终态或标准协议的发送结果。
        @exception RuntimeError 未确认、重复调用、状态变化或板端拒绝时停止。
        """
        if not self.report['prepared'] or not self.report['operator_confirmed_urdf_zero_pose']:
            raise RuntimeError('尚未确认失能和机械零姿态，未发送调零写入')
        if self.report['permanent_write_attempted']:
            raise RuntimeError('本会话已经尝试写入，不能重发')
        if self.device['route'] == 'hls':
            current = self.driver.get_force_status(timeout=self.args.read_timeout)
            self._detail('before_write_force_status', current)
            if not self._parked(current):
                raise RuntimeError('板端状态发生变化，未发送调零写入；请重新确认支撑和失能')
        self.report['permanent_write_attempted'] = True
        if self.device['route'] == 'hls':
            result = self.driver.hls_zero_calibrate(timeout=self.args.timeout)
            self._detail('result', result)
            if not result or not result.get('completed'):
                raise RuntimeError(f'调零未确认完成：{zero_status_summary(result)}；勿自动重试')
            self.report['outcome'] = 'completed'
            logger.info('六轴调零完成，写保护已确认；不恢复力矩。')
        else:
            sent = self.driver.acquire_info('zero_cali', wait=False)
            result = dict(request_sent=bool(sent), completed=None)
            self._detail('result', result)
            if not sent:
                raise RuntimeError('调零请求发送结果不确定；勿自动重试')
            self.report['outcome'] = 'sent_unconfirmed'
            logger.info('调零请求已发送，旧协议无法确认完成；不恢复力矩。')
        return result

    def __exit__(self, error_type, error, traceback_object):
        if error is not None:
            if isinstance(error, (KeyboardInterrupt, EOFError)):
                print()  # input中断时先换行，避免断开日志接在确认提示末尾。
            cancelled = isinstance(error, (ZeroCalibrationCancelled, KeyboardInterrupt, EOFError))
            outcome = 'cancelled' if cancelled else 'failed'
            if self.report['permanent_write_attempted']:
                outcome = 'uncertain'
                logger.warning('调零写入已尝试，结果可能未确认；保持支撑，勿重发，请先只读查询。')
            self.report.update(outcome=outcome, error=f'{type(error).__name__}: {error}',
                               last_status_on_error=getattr(error, 'last_status', None))
        cleanup_error = None
        try:
            if self.driver is not None:
                self.driver.disconnect()
        except Exception as failure:
            self.report['disconnect_error'] = str(failure)
            cleanup_error = failure
        finally:
            self.report['finished_utc'] = datetime.now(timezone.utc).isoformat()
            if self.stream:
                try:
                    json.dump(self.report, self.stream, ensure_ascii=False, indent=2, allow_nan=False)
                    self.stream.write('\n')
                except Exception as failure:
                    cleanup_error = cleanup_error or failure
                finally:
                    try:
                        self.stream.close()
                    except Exception as failure:
                        cleanup_error = cleanup_error or failure
                if cleanup_error is None:
                    logger.info(f'记录已保存：{self.output}')
        if cleanup_error:
            if self.report['permanent_write_attempted']:
                logger.warning('不要因关闭连接或保存记录失败而重发调零，以设备实际结果为准。')
            if error is not None:
                error.add_note(f'关闭连接或保存记录失败：{cleanup_error}')
                logger.error('关闭连接或保存记录失败，请检查连接与输出目录。', raise_exception=False)
            else:
                raise RuntimeError('关闭连接或保存记录失败') from cleanup_error


def zero_exit_code(error, *, debug=False):
    """@brief 显示简短退出原因，原始状态和堆栈只在debug下输出。
    @param error 已捕获的异常或主动取消对象。
    @param debug 是否打印完整异常回溯。
    @return 主动取消为0，键盘中断为130，其余失败为1。
    """
    cancelled = isinstance(error, (ZeroCalibrationCancelled, KeyboardInterrupt, EOFError))
    if cancelled:
        logger.info('已取消后续操作，不再发送力矩切换或调零指令。')
    elif not isinstance(error, ConnectionDiscoveryError):
        if hasattr(error, 'last_status'):
            message = f'力控调零未完成：{zero_status_summary(error.last_status)}；保持支撑，勿自动重试'
        else:
            message = str(error)
        logger.error(message, raise_exception=False)
    if debug:
        traceback.print_exception(type(error), error, error.__traceback__)
    return 130 if isinstance(error, KeyboardInterrupt) else (0 if cancelled else 1)


def run_zero_calibration(args=None):
    """@brief 保留SDK会话调用方式，两个demo在main直接展示相同阶段。
    @param args 已解析的连接、运行和记录参数。
    @return 无返回值，失败或取消交由入口转换退出码。
    @exception TypeError 未传入已经解析的参数时拒绝。
    """
    if not hasattr(args, 'calibrate'):
        raise TypeError('请由demo的main解析参数后传入Namespace')
    with ZeroCalibrationSession(args) as session:
        session.connect()
        session.read_status()
        if args.calibrate:
            session.confirm_support_and_disable()
            session.confirm_zero_pose()
            session.calibrate_once()
