## @file
## @brief 15/26的配置、控制状态机与串口独占工作线程。
"""15/26的控制配置、状态机和唯一串口工作线程；导入不连接设备。"""
from __future__ import annotations
from dataclasses import dataclass
import math
from pathlib import Path
import queue
import threading
import time

from .demo_connection import open_demo_driver

## @brief 厂家寄存器电流分辨率，单位A/raw。
CURRENT_STEP_A = 0.0065

@dataclass(frozen=True)
class DemoConfig:
    """@brief 15/26的不可变控制与记录配置，数值单位在字段和接口中明确。
    """
    mode: str
    port: str
    profile_id: int = 3
    peaks: tuple = (0., 5.8, 3., .8, .8, 0.)
    torque_gains: tuple = (2.0398,) * 6
    observe: bool = False
    interval: float = .05
    output: Path | None = None
    csv_path: Path | None = None
    preview: bool = False

    def __post_init__(self):
        if self.mode not in ('current', 'gravity'):
            raise ValueError('mode必须为current或gravity')
        if len(self.peaks) != 6 or any(isinstance(x, bool) or not math.isfinite(x)
                                     or not 0 <= x <= 13.305 for x in self.peaks):
            raise ValueError('峰值必须是六个0..13.305 A有限数值')
        if len(self.torque_gains) != 6 or any(isinstance(x, bool) or not math.isfinite(x)
                                            for x in self.torque_gains):
            raise ValueError('估算力矩系数必须是六个有限数值')
        if not math.isfinite(self.interval) or self.interval <= 0:
            raise ValueError('查询间隔必须为有限正数')

    @property
    def raw_peaks(self):
        """@brief 按6.5 mA/raw向内取整，得到不超过配置峰值的滑块整数范围。
        @return 六轴不超过配置峰值的非负整数raw上限。
        """
        return tuple(math.floor(x / CURRENT_STEP_A + 1e-9) for x in self.peaks)

    def targets(self, raw_steps):
        """@brief 校验六轴滑块整数并转换为A单位的目标。
        @param raw_steps 六轴有符号滑块整数步数，每步0.0065 A。
        @return 六轴目标电流元组，单位A。
        @exception ValueError 当前接口的输入、状态或执行条件不满足时抛出；不据异常自动重放控制。
        """
        if len(raw_steps) != 6:
            raise ValueError('需要六轴滑块值')
        if any(isinstance(v, bool) or not isinstance(v, int) or abs(v) > cap
               for v, cap in zip(raw_steps, self.raw_peaks)):
            raise ValueError('滑块值超过配置峰值或不是整数raw')
        return tuple(v * CURRENT_STEP_A for v in raw_steps)


def feedback_fresh(f):
    """@brief 同时检查六轴有效标志、故障和反馈年龄。
    @param f 六轴反馈记录，含实际A电流、计数及采样有效性。
    @return 六轴反馈全部有效、新鲜且无故障时为True。
    """
    return bool(f is not None and not f['fault'] and f['sample_age_ms'] <= 20
                and f['feedback_valid_mask'] == 63 and len(f['joints']) == 6
                and all(j['valid'] for j in f['joints']))


class StartCancelled(Exception):
    """@brief 优先停止请求取消尚未完成的启动流程。
    """
    pass


class DemoController:
    """@brief 串口工作线程独占的同步控制状态机，处理启动、暂停和确认停止。
    """

    def __init__(self, config, emit=lambda *_: None, clock=time.monotonic,
                 sleep=time.sleep, cancelled=lambda: False):
        self.config, self.emit = config, emit
        self.clock, self.sleep, self.cancelled = clock, sleep, cancelled
        self.driver = None
        self.state = 'DISCONNECTED'
        self.active = False
        self.paused = False
        self.last_feedback = None
        self.last_good = clock()
        self.loss_reported = False
        self.last_sent = (0.,) * 6
        self.fresh = False
        self.mount_status = None

    def _state(self, state, message):
        self.state = state
        self.emit('state', dict(state=state, message=message))

    def attach(self, driver):
        """@brief 接入已验证驱动并建立只读监视状态。
        @param driver 本会话独占的已验证设备驱动，连接所有权遵循该阶段的约定。
        @return 无返回值；结果通过记录、事件或异常传递。
        @exception RuntimeError 当前接口的输入、状态或执行条件不满足时抛出；不据异常自动重放控制。
        """
        self.driver = driver
        self.last_good = self.clock()
        self.loss_reported = False
        version = getattr(driver, 'demo_firmware_info', {}).get('version')
        prefix = f'固件 {version} 已验证；' if version else ''
        self._state('MONITORING', prefix + '已连接，只读监视；点击启动才改变出力')
        query = getattr(driver, 'get_ur_wrist_mount', None)
        if query is not None:
            try:
                self.mount_status = query(timeout=.5)
                if not self.mount_status['completed']:
                    raise RuntimeError(self.mount_status['result_name'])
                self.emit('mount', self.mount_status)
            except Exception as exc:
                self.mount_status = None
                self.emit('notice', f'安装构型未能查询（旧固件可能不支持）：{exc}')

    def _check_cancel(self):
        if self.cancelled():
            raise StartCancelled()

    @staticmethod
    def _completed(result, label):
        if (not result or not result.get('completed') or result.get('result') != 0
                or result.get('phase') != 0 or result.get('fault')):
            raise RuntimeError(f'{label}未确认完成：{result}')
        return result

    def _call(self, label, callback):
        result = callback()
        self.emit('command', dict(action=label, result=result))
        return result

    def _wait(self, predicate, label, cancel=False, timeout=4.):
        deadline = self.clock() + timeout
        while self.clock() < deadline:
            if cancel:
                self._check_cancel()
            status = self.driver.get_force_status(timeout=min(.2, max(.01, deadline-self.clock())))
            if status is not None and predicate(status):
                return status
            self.sleep(.025)
        raise RuntimeError(label + '：未取得设备确认')

    @staticmethod
    def _off(s):
        return not s['torque_requested'] and not s['torque_enabled']

    @classmethod
    def _parked(cls, s):
        return (cls._off(s) and s['physical_mode'] == s['requested_physical_mode'] == 0
                and s['current_source'] == 0 and s.get('phase') != 1 and not s['fault'])

    def _park(self):
        notes = []
        try:
            status = self.driver.get_force_status(timeout=.2)
        except Exception:
            status = None
        if status is None or status['physical_mode'] == 1:
            try:
                self._completed(self._call('stop_current', lambda: self.driver.stop_current_output(timeout=4.)), '清除电流')
            except Exception as exc:
                notes.append(str(exc))
        try:
            if not self._call('torque_off', lambda: self.driver.acquire_info('torque_off')):
                notes.append('OFF发送失败')
        except Exception as exc:
            notes.append(str(exc))
        status = self._wait(self._off, '失能')
        if not self._parked(status):
            self._completed(self._call('position_mode', lambda: self.driver.set_control_mode('position', timeout=4.)), '恢复位置模式')
        final = self._wait(self._parked, '位置模式/默认限流恢复及失能')
        if notes:
            self.emit('notice', '；'.join(notes) + '；最终已读回POSITION/失能/无电流源')
        return final

    def start(self):
        """@brief 开始本模块的显式控制流程，动作条件仍由当前状态核验。
        @return 无返回值；结果通过记录、事件或异常传递。
        @exception RuntimeError 当前接口的输入、状态或执行条件不满足时抛出；不据异常自动重放控制。
        """
        if self.mount_status and self.mount_status['reboot_required']:
            raise RuntimeError('安装构型已修改，请重新上电后再启动控制')
        if self.driver is None or self.config.observe or self.config.preview:
            raise RuntimeError('未连接，或处于只读/离线预览')
        self.active, self.paused = False, True
        self._state('STARTING', '正在准备，尚未使能…')
        self._check_cancel()
        self._park()
        self._check_cancel()
        status = self.driver.get_force_status(timeout=.2)
        if not status or status['current_capable_mask'] != 63:
            raise RuntimeError('六轴电流能力未确认')
        if status['profile_id'] != self.config.profile_id:
            self._completed(self._call('select_profile', lambda: self.driver.select_gravity_profile(self.config.profile_id, timeout=4.)), '选择构型')
        self._check_cancel()
        self._completed(self._call('current_mode', lambda: self.driver.set_control_mode('current', timeout=4.)), '切换电流模式')
        self._check_cancel()
        source = 0 if self.config.mode == 'current' else 1
        if source == 0:
            self._completed(self._call('zero_direct', lambda: self.driver.set_joint_currents([0.] * 6, valid_mask=63, timeout=4.)), '预装零电流')
        else:
            result = self._call('gravity_enable', lambda: self.driver.set_gravity_compensation(True, timeout=1.))
            if not result or result.get('fault') or result.get('state') not in (1, 2):
                raise RuntimeError(f'重力来源请求失败：{result}')
        self._wait(lambda s: not s['fault'] and s['physical_mode'] == 1 and s['current_source'] == source
                   and self._off(s) and s.get('phase') != 1, '失能状态下来源接管', cancel=True)
        self._check_cancel()
        # The only ON: never retried automatically, and never sent after cancellation.
        if not self._call('torque_on', lambda: self.driver.acquire_info('torque_on')):
            raise RuntimeError('ON发送失败')
        self._wait(lambda s: not s['fault'] and s['physical_mode'] == 1 and s['current_source'] == source
                   and s['torque_requested'] and s['torque_enabled'], '使能', cancel=True)
        self.active, self.paused = True, False
        self.last_sent = (0.,) * 6
        self.last_good = self.clock()
        self.loss_reported = False
        self.fresh = False
        self._state('RUNNING', '固定电流已启动；零电流不等于失能，请保持承托' if source == 0 else '实时重力补偿运行中')

    def pause(self, reason, kind='problem'):
        """@brief 暂停原控制并报告原因，不自动重新使能或切回模式。
        @param reason 暂停、拒绝或阶段边界的可读原因。
        @param kind 事件或采集会话类别。
        @return 无返回值；结果通过记录、事件或异常传递。
        """
        first = not self.paused or self.state == 'STARTING'
        self.paused = True
        self.fresh = False
        if self.state != 'ERROR' and (first or self.state != 'PAUSED'):
            self._state('PAUSED', reason)
        if first:
            self.emit(kind, reason)

    def poll(self):
        """@brief 读取反馈并检查模式变化、持续过期及板端故障。
        @return 本次实际反馈；不满足新鲜度或通信条件时为空。
        """
        try:
            f = self.driver.get_current_feedback(timeout=.2)
        except Exception as exc:
            self.emit('read_error', str(exc))
            f = None
        now = self.clock()
        self.last_feedback = f
        self.emit('feedback', dict(host_monotonic_s=now, feedback=f, hold=None))
        self.fresh = feedback_fresh(f)
        if f is not None and f['fault']:
            self.pause(f"设备故障 {f['fault']}；未自动重新使能")
            return f
        if self.fresh:
            self.last_good = now
            if self.active and not self.paused:
                source = 0 if self.config.mode == 'current' else 1
                if (f['physical_mode'] != 1 or f['current_source'] != source
                        or f['profile_id'] != self.config.profile_id or f['flags'] & 6 != 6):
                    self.pause('设备模式、来源或使能已在外部改变；控制已暂停', 'external')
        elif now - self.last_good >= 1. and not self.loss_reported:
            self.loss_reported = True
            self.pause('连续约1秒没有有效反馈；已冻结调节，请托稳后确认停止')
        return f

    def set_targets(self, raw_steps):
        """@brief 仅在控制条件有效时发送最新六轴电流目标。
        @param raw_steps 六轴有符号滑块整数步数，每步0.0065 A。
        @return 已发送或无需改变目标时为True，当前禁止写入时为False。
        """
        values = self.config.targets(raw_steps)
        if (not self.active or self.paused or not self.fresh or self.config.mode != 'current'
                or self.config.observe or self.cancelled()):
            return False
        if values == self.last_sent:
            return True
        try:
            self._completed(self._call('set_current', lambda: self.driver.set_joint_currents(values, valid_mask=63, timeout=.5)), '更新电流')
        except Exception as exc:
            self.pause(str(exc))
            return False
        self.last_sent = values
        return True

    def stop(self):
        """@brief 清除输出并核验POSITION失能；失败时保留可重试状态。
        @return 停止流程确认成功为True，保留错误重试状态时为False。
        """
        if self.driver is None or self.config.observe or self.config.preview:
            return True
        self.paused = True
        self._state('STOPPING', '正在停止、恢复位置模式并核对失能…')
        try:
            self._park()
        except Exception as exc:
            self._state('ERROR', f'停止未确认：{exc}。请保持承托并重试停止')
            self.emit('stop_failed', str(exc))
            return False
        self.active = False
        self.last_sent = (0.,) * 6
        self._state('MONITORING', '已停止：POSITION，默认限流恢复，保持失能')
        self.emit('stopped', None)
        return True

    def disconnect(self):
        """@brief 关闭当前连接并更新会话状态，不以断开代替失能确认。
        @return 无返回值；结果通过记录、事件或异常传递。
        """
        if self.driver is not None:
            self.driver.disconnect()
            self.driver = None
        self._state('DISCONNECTED', '串口已关闭')


class SerialWorker(threading.Thread):
    """@brief 唯一串口I/O线程，优先STOP并合并滑块目标，Tk线程不直接读写设备。
    """

    def __init__(self, config, events, factory=open_demo_driver, recorder=None):
        super().__init__(name='current-demo-serial', daemon=True)
        self.config, self.events, self.factory, self.recorder = config, events, factory, recorder
        self.commands = queue.Queue()
        self.stop_requested = threading.Event()
        self.wake = threading.Event()
        self.target_lock = threading.Lock()
        self.latest_target = None
        self.close_requested = False
        self.finished = False
        self.connection_port = config.port
        self.controller = DemoController(config, emit=self.emit, cancelled=self.stop_requested.is_set)

    def emit(self, kind, payload):
        """@brief 把工作线程事件送入记录器及Tk事件队列。
        @param kind 事件或采集会话类别。
        @param payload 协议载荷字节序列。
        @return 无返回值；结果通过记录、事件或异常传递。
        """
        if self.recorder is not None:
            try:
                self.recorder.record(kind, payload)
            except Exception as exc:
                self.events.put(('notice', f'日志写入失败：{exc}；界面仍继续监视'))
                try:
                    self.recorder.close()
                except Exception:
                    pass
                self.recorder = None
        self.events.put((kind, payload))

    def command(self, name, payload=None):
        """@brief 提交窗口命令；STOP优先并清除积压目标。
        @param name 本接口要查询、显示或验证的符号名称。
        @param payload 协议载荷字节序列。
        @return 无返回值；结果通过记录、事件或异常传递。
        """
        if name == 'start':
            # A paused session can still have an unsent high target; a fresh start is always zero.
            with self.target_lock:
                self.latest_target = None
        if name in ('stop', 'close'):
            with self.target_lock:
                self.latest_target = None
            self.close_requested = self.close_requested or name == 'close'
            self.stop_requested.set()
        else:
            self.commands.put((name, payload))
        self.wake.set()

    def targets(self, raw_steps):
        """@brief 校验六轴滑块整数并转换为A单位的目标。
        @param raw_steps 六轴有符号滑块整数步数，每步0.0065 A。
        @return 无返回值；结果通过记录、事件或异常传递。
        """
        if self.stop_requested.is_set():
            return
        with self.target_lock:
            self.latest_target = tuple(raw_steps)
        self.wake.set()

    def run(self):
        """@brief 执行当前模块的主循环或已确认的业务流程。
        @return 无返回值；结果通过记录、事件或异常传递。
        """
        try:
            self._loop()
        finally:
            if self.recorder is not None:
                try:
                    self.recorder.close()
                except Exception as exc:
                    self.events.put(('notice', f'日志关闭失败：{exc}'))
            if self.finished:
                self.events.put(('closed', None))

    def _reconnect_for_stop_if_needed(self):
        if self.controller.state != 'ERROR' or self.controller.driver is None:
            return True
        try:
            if self.controller.driver.get_force_status(timeout=.2) is not None:
                return True
        except Exception:
            pass
        try:
            previous_serial = getattr(self.controller.driver, 'demo_firmware_info', {}).get('serial_number')
            self.controller.driver.disconnect()
            replacement = self.factory(self.connection_port)
            actual_serial = getattr(replacement, 'demo_firmware_info', {}).get('serial_number')
            if previous_serial and actual_serial != previous_serial:
                replacement.disconnect()
                raise RuntimeError('该端口的设备身份已改变，拒绝向另一只臂执行停止')
            self.controller.attach(replacement)
            return True
        except Exception as exc:
            self.controller._state('ERROR', f'重连后停止失败：{exc}')
            self.emit('stop_failed', str(exc))
            return False

    def _loop(self):
        next_poll = 0.
        while not self.finished:
            if self.stop_requested.is_set():
                # A queued START or slider command must not survive STOP.
                while True:
                    try:
                        self.commands.get_nowait()
                    except queue.Empty:
                        break
                success = self._reconnect_for_stop_if_needed() and self.controller.stop()
                if success and self.close_requested:
                    try:
                        self.controller.disconnect()
                    except Exception as exc:
                        self.emit('stop_failed', f'已确认失能，但串口关闭失败：{exc}')
                        self.close_requested = False
                    else:
                        self.finished = True
                self.stop_requested.clear()
                if not success:
                    self.close_requested = False
                elif self.close_requested and not self.finished:
                    self.stop_requested.set()
                continue
            try:
                name, payload = self.commands.get_nowait()
            except queue.Empty:
                name = None
            if name == 'connect' and self.controller.driver is None:
                try:
                    self.connection_port = payload
                    self.controller.attach(self.factory(payload))
                    communication = getattr(self.controller.driver, 'serial_comm', None)
                    self.connection_port = getattr(communication, '_selected_port', payload)
                    self.emit('connection', dict(port=self.connection_port, firmware=getattr(self.controller.driver, 'demo_firmware_info', None)))
                except Exception as exc:
                    self.controller._state('DISCONNECTED', f'连接失败：{exc}')
            elif name == 'start':
                try:
                    self.controller.start()
                except StartCancelled:
                    pass
                except Exception as exc:
                    self.controller.pause(f'启动失败：{exc}；请托稳后停止')
            if self.stop_requested.is_set():
                continue
            if self.controller.driver is not None and time.monotonic() >= next_poll:
                self.controller.poll()
                next_poll = time.monotonic() + self.config.interval
                if self.controller.fresh:
                    with self.target_lock:
                        target = self.latest_target
                        self.latest_target = None
                    if target is not None and not self.stop_requested.is_set():
                        self.controller.set_targets(target)
            self.wake.wait(min(self.config.interval, .05))
            self.wake.clear()
