## @file
## @brief 保留的显式位置准备与返回路径工具。
"""本机UR示例的低速位置归零/倒放；路线未实机验收，不保证任意起点避障。

调用者进入时必须确认整臂失能且当前托稳。所有位置为实际反馈单圈计数，
不取模、不写永久零位、不调整位置模式电流MAX或硬件保护。异常不自动OFF。
"""
import math
import time

## @brief 保留位置工具明确配置的原生准备路径，不属于当前GUI自动动作。
ZERO_ROUTE = ((1, 2048, '第1轴回零'), (3, 2048, '第3轴肘部过渡到中位'),
              (2, 2560, '第2轴肩部过渡到−45度'), (2, 2048, '第2轴肩部回零'),
              (4, 2048, '第4轴回零'), (5, 2048, '第5轴回零'), (6, 2048, '第6轴回零'))
## @brief 保留位置路径的原生速度整数值。
SPEED_RAW = 2
## @brief 该位置路径速度所对应的计数变化率，单位raw/s。
COUNTS_PER_SECOND = 100.
## @brief 位置路径到位核验容差，单位计数。
TOLERANCE_RAW = 32
## @brief 固定轴实际位置允许漂移，单位计数。
DRIFT_RAW = 64
## @brief 稳定窗口内允许的位置变化，单位计数。
STILL_RANGE_RAW = 2
## @brief 到位稳定读回窗口时长，单位ms。
STILL_MS = 300


def _require(condition, message):
    if not condition:
        raise RuntimeError(message)


def _degrees(actual_raw, direction=-1):
    return (actual_raw - 2048) * direction * 360. / 4096


def _wire_position(axis_id, actual_raw):
    _require(type(axis_id) is int and 1 <= axis_id <= 6, '轴号必须为1..6')
    _require(type(actual_raw) is int and 0 <= actual_raw <= 4095, '目标必须为0..4095实际计数')
    return 4095 - actual_raw if axis_id == 1 else actual_raw


class _RouteSession:
    """@brief 保留的位置准备和返回路径会话，所有动作均要求对应确认。
    """
    def __init__(self, driver, evidence, *, set_supported, confirm_support, confirm_free,
                 clock, sleep, save, directions=None):
        self.driver, self.evidence = driver, evidence
        self.set_supported, self.confirm_support, self.confirm_free = set_supported, confirm_support, confirm_free
        self.clock, self.sleep, self.save = clock, sleep, save
        self.directions = [-1]*6 if directions is None else list(directions)
        self.profile_id = self.last_sample = self.active_axis = None
        evidence.update(outcome='incomplete', frames=[], commands=[], abort={},
                        route_mechanically_commissioned=False, speed_raw=SPEED_RAW)

    def snapshot(self, *, position=False, enabled=None, current_guard=True, allow_fault=False):
        """@brief 同时获取控制状态与实际反馈并核对模式、使能及有效性。
        @param position 是否要求位置模式反馈。
        @param enabled 期望的扭矩使能读回状态。
        @param current_guard 是否执行当前路径配置的电流拒绝检查。
        @param allow_fault 是否允许在故障状态读取停止阶段证据。
        @return 当前状态与反馈组成的核验结果，内容由所在会话定义。
        """
        s = self.driver.get_force_status(timeout=.8)
        f = self.driver.get_current_feedback(timeout=.8)
        self.evidence['frames'].append(dict(host_monotonic_s=self.clock(), status=s, feedback=f))
        self.save()
        _require(s is not None and f is not None, '状态或反馈查询超时')
        _require(allow_fault or (not s['fault'] and not f['fault']), '板端故障，停止后续路线')
        _require(f['feedback_valid_mask'] == 63 and f['sample_age_ms'] <= 20
                 and len(f['joints']) == 6 and all(j['valid'] for j in f['joints']), '反馈缺轴或超过20ms')
        q = [j['position'] for j in f['joints']]
        _require(all(type(v) is int and 0 <= v <= 4095 for v in q),
                 '反馈必须为0..4095单圈计数；不自动解绕、取模或调零')
        currents = [j['measured_ampere'] for j in f['joints']]
        _require(all(type(v) in (int, float) and math.isfinite(v) for v in currents), '实测电流无效')
        if current_guard:
            _require(all(abs(v) < 6.1 for v in currents), '任一轴实测电流达到6.1A，立即停止后续路线')
        if self.profile_id is None:
            self.profile_id = s['profile_id']
        _require(s['profile_id'] == f['profile_id'] == self.profile_id, '路线期间构型发生变化')
        sample = f['sample_timestamp_ms']
        _require(self.last_sample is None or sample >= self.last_sample, '板端采样时间回退，疑似重启')
        self.last_sample = sample
        if position:
            _require(s['physical_mode'] == s['requested_physical_mode'] == f['physical_mode'] == 0
                     and s['current_source'] == f['current_source'] == 0 and f['transition'] == 0,
                     '路线必须保持稳定POSITION/DIRECT')
        if enabled is not None:
            _require(bool(s['torque_requested']) == enabled and bool(s['torque_enabled']) == enabled
                     and f['flags'] & 6 == (6 if enabled else 0), '路线扭矩状态不符')
        return s, f, q

    def native_hold(self):
        """@brief 以新鲜实际计数建立原生位置保持。
        @return 用于建立当前位置保持的实际计数。
        @exception RuntimeError 当前接口的输入、状态或执行条件不满足时抛出；不据异常自动重放控制。
        """
        s, f, entry = self.snapshot(enabled=False)
        self.evidence['entry_actual_raw'] = list(entry)
        _require(s['physical_mode'] == s['requested_physical_mode'] and s.get('phase') != 1
                 and f['physical_mode'] == s['physical_mode']
                 and f['current_source'] == s['current_source'] and f['transition'] == 0,
                 '起点存在未完成或不一致的模式/来源事务')
        if s['physical_mode'] != 0:
            r = self.driver.set_control_mode('position', timeout=4.)
            self.evidence['commands'].append(dict(action='mode_position', result=r))
            _require(r is not None and r.get('completed') and r.get('result') == 0
                     and r.get('phase') == 0 and not r.get('fault'), 'POSITION切换未确认完成')
        self.snapshot(position=True, enabled=False)
        sent = self.driver.acquire_info('torque_on')
        self.evidence['commands'].append(dict(action='native_position_on', sent=bool(sent)))
        _require(sent, '原生位置保持ON发送失败')
        self.sleep(.2)
        deadline = self.clock() + 3.5
        stable = []
        while self.clock() < deadline:
            s, f, q = self.snapshot(position=True)
            if s['torque_requested'] and s['torque_enabled'] and f['flags'] & 6 == 6:
                _require(all(abs(a-b) <= DRIFT_RAW for a,b in zip(entry,q)), '原生保持建立时姿态明显变化')
                if not stable or any(abs(a-b) > STILL_RANGE_RAW for a,b in zip(stable[0][1],q)):
                    stable = [(f['sample_timestamp_ms'], list(q))]
                elif f['sample_timestamp_ms'] != stable[-1][0]:
                    stable.append((f['sample_timestamp_ms'], list(q)))
                if stable[-1][0] - stable[0][0] >= STILL_MS:
                    self.evidence['native_hold_actual_raw'] = list(q)
                    self.set_supported(False)
                    print('位置保持已建立，可缓慢松手。', flush=True)
                    return q
            self.sleep(.05)
        raise RuntimeError('原生位置保持未确认使能/连续停稳，不能继续路线')

    def describe(self, plan):
        """@brief 显示已规划的位置准备或返回路径。
        @param plan 本次明确审阅的位置准备或返回路线。
        @return 无返回值；结果通过记录、事件或异常传递。
        """
        print('位置路线：', flush=True)
        for axis, target, label in plan:
            _wire_position(axis, target)
            print(f'  第{axis}轴 → {_degrees(target, self.directions[axis-1]):.0f}°', flush=True)

    def confirm_route(self, plan):
        """@brief 要求审阅路线并在执行前重新核验设备及起点。
        @param plan 本次明确审阅的位置准备或返回路线。
        @return 无返回值；结果通过记录、事件或异常传递。
        """
        self.describe(plan)
        confirmed = self.confirm_free('确认路线无障碍、线缆宽松，松手后开始运动')
        self.evidence['swept_path_confirmed_by_operator'] = bool(confirmed)
        self.save()
        _require(confirmed, '未确认无接触及整条扫掠区域，不执行路线；保留当前位置保持')

    def move(self, axis, target, label, records):
        """@brief 下发一段已核对的原生位置目标并观察到位状态。
        @param axis 关节轴索引或三维旋转轴，具体含义由当前接口说明确定。
        @param target 目标原生位置计数。
        @param label 错误或阶段提示的可读标签。
        @param records 本阶段增量保存的路径执行证据列表。
        @return 无返回值；结果通过记录、事件或异常传递。
        @exception RuntimeError 当前接口的输入、状态或执行条件不满足时抛出；不据异常自动重放控制。
        """
        protocol_target = _wire_position(axis, target)
        _, f, start = self.snapshot(position=True, enabled=True)
        segment = dict(axis_id=axis, label=label, target_actual_raw=target,
                       protocol_target_raw=protocol_target, start_actual_raw=list(start),
                       start_sample_timestamp_ms=f['sample_timestamp_ms'], status='incomplete',
                       timeout_s=min(35., abs(target-start[axis-1])/COUNTS_PER_SECOND + 5.))
        records.append(segment)
        self.save()
        if abs(start[axis-1] - target) <= TOLERANCE_RAW:
            segment.update(status='skipped_already_within_tolerance', after_actual_raw=list(start))
            self.save()
            return
        self.active_axis = axis  # 发送失败/超时也可能已接受，异常仍尝试实际位置保持。
        sent = self.driver.set_single_joint_position(axis, protocol_target, speed=SPEED_RAW)
        self.evidence['commands'].append(dict(action='single_position', axis_id=axis,
                                             actual_target_raw=target, wire_target_raw=protocol_target,
                                             speed_raw=SPEED_RAW, sent=bool(sent)))
        _require(sent, f'第{axis}轴位置目标发送失败')
        deadline = self.clock() + segment['timeout_s']
        stable = []
        while self.clock() < deadline:
            _, f, q = self.snapshot(position=True, enabled=True)
            value = q[axis-1]
            _require(min(start[axis-1],target)-DRIFT_RAW <= value <= max(start[axis-1],target)+DRIFT_RAW,
                     f'第{axis}轴明显离开本段移动corridor')
            _require(all(abs(value-original) <= DRIFT_RAW for i,(value,original) in enumerate(zip(q,start))
                         if i != axis-1), '非目标轴偏移超过64raw，停止后续路线')
            if abs(value-target) <= TOLERANCE_RAW:
                if not stable or abs(value-stable[0][1]) > STILL_RANGE_RAW:
                    stable = [(f['sample_timestamp_ms'],value)]
                elif f['sample_timestamp_ms'] != stable[-1][0]:
                    stable.append((f['sample_timestamp_ms'],value))
                if stable[-1][0]-stable[0][0] >= STILL_MS:
                    segment.update(status='arrived_and_settled', after_actual_raw=list(q),
                                   end_sample_timestamp_ms=f['sample_timestamp_ms'],
                                   terminal_error_raw=abs(value-target))
                    self.active_axis = None
                    self.save()
                    print(f'第{axis}轴已到 {_degrees(value, self.directions[axis-1]):.1f}°。', flush=True)
                    return
            else:
                stable = []
            self.sleep(.05)
        raise RuntimeError(f'第{axis}轴到位/停稳超时；未以等待时长冒充完成')

    def execute(self, plan, records):
        """@brief 按既定顺序执行已确认的位置路径。
        @param plan 本次明确审阅的位置准备或返回路线。
        @param records 本阶段增量保存的路径执行证据列表。
        @return 无返回值；结果通过记录、事件或异常传递。
        """
        for axis, target, label in plan:
            self.move(axis,target,label,records)

    def countdown_start(self):
        """@brief 确认确认期间仍保持已核查起点，不把失稳后的新位置重新当正常起点。
        @return 确认结束后重新核验的实际姿态计数。
        """
        q = self.snapshot(position=True,enabled=True)[2]
        held = self.evidence['native_hold_actual_raw']
        _require(all(abs(a-b) <= DRIFT_RAW for a,b in zip(q,held)),
                 '确认期间位置保持偏移超过64raw，不从失稳起点继续路线')
        return q

    def supported_off(self):
        """@brief 重新确认承托后关闭扭矩并核对结果。
        @return 无返回值；结果通过记录、事件或异常传递。
        @exception RuntimeError 当前接口的输入、状态或执行条件不满足时抛出；不据异常自动重放控制。
        """
        self.evidence['before_off_actual_raw'] = self.snapshot(position=True, enabled=True)[2]
        confirmed = self.confirm_support('路线完成，托稳整臂和腕部后继续')
        self.evidence['final_support_confirmed'] = bool(confirmed)
        _require(confirmed, '未取得当前承托确认，保持位置出力，不OFF')
        self.set_supported(True)
        sent = self.driver.acquire_info('torque_off')
        self.evidence['commands'].append(dict(action='torque_off', sent=bool(sent)))
        _require(sent, 'OFF发送失败，失能未确认')
        self.sleep(.2)
        deadline = self.clock() + 3.
        while self.clock() < deadline:
            s = self.driver.get_force_status(timeout=min(.8,deadline-self.clock()))
            if s is not None:
                self.evidence['last_off_query'] = s
                if (not s['torque_requested'] and not s['torque_enabled']
                        and s['physical_mode'] == s['requested_physical_mode'] == 0
                        and s['current_source'] == 0 and s['profile_id'] == self.profile_id):
                    self.evidence['off_status'] = s
                    self.save()
                    return
            self.sleep(.05)
        raise RuntimeError('失能未确认；发送成功不等于实际OFF')

    def abort(self, error):
        """@brief 记录中止原因并停止推进后续路径。
        @param error 本次捕获的异常对象。
        @return 无返回值；结果通过记录、事件或异常传递。
        """
        self.evidence.update(outcome='failed', error=f'{type(error).__name__}: {error}')
        self.set_supported(False)
        if self.active_axis is not None:
            try:
                # 高电流是停止路线的条件；无故障、新鲜且仍POSITION才可锁当前位置。
                _, _, q = self.snapshot(position=True, enabled=True, current_guard=False)
                axis = self.active_axis
                target = _wire_position(axis,q[axis-1])
                sent = self.driver.set_single_joint_position(axis,target,speed=SPEED_RAW)
                self.evidence['abort'].update(action='latch_moving_axis_actual', axis_id=axis,
                                              actual_raw=q[axis-1], wire_raw=target, sent=bool(sent))
            except BaseException as secondary:
                self.evidence['abort']['error'] = f'{type(secondary).__name__}: {secondary}'
        self.save()


def prepare_zero_route(driver, report, *, set_supported, confirm_support, confirm_free,
                       clock=time.monotonic, sleep=time.sleep, save=lambda: None):
    """@brief 失能且当前托稳进入；完成后返回失能POSITION并保留原实际段起点。
    @param driver 本会话独占的已验证设备驱动，连接所有权遵循该阶段的约定。
    @param report 本次会话或独立对比报告。
    @param set_supported 记录人工承托状态的回调。
    @param confirm_support 要求本次承托确认的回调。
    @param confirm_free 双手无接触且路线净空的人工确认回调。
    @param clock 返回单调时间s的可注入时钟。
    @param sleep 按s休眠的可注入函数。
    @param save 增量保存会话证据的回调。
    @return 包含准备路径及最终状态的原会话证据。
    """
    _require('position_demo_route' not in report, '已有原始路线记录，拒绝覆盖；请使用replay_zero_route')
    evidence = dict(schema_version=1, segments=[], replays=[])
    report['position_demo_route'] = evidence
    session = _RouteSession(driver,evidence,set_supported=set_supported,confirm_support=confirm_support,
                            confirm_free=confirm_free,clock=clock,sleep=sleep,save=save)
    try:
        session.native_hold()
        session.confirm_route(ZERO_ROUTE)
        evidence['start_actual_raw'] = session.countdown_start()
        session.execute(ZERO_ROUTE,evidence['segments'])
        q = session.snapshot(position=True,enabled=True)[2]
        _require(all(abs(v-2048) <= TOLERANCE_RAW for v in q), '最终六轴未全部到零位容差，不能切力控')
        evidence['zero_actual_raw'] = list(q)
        session.supported_off()
        evidence['outcome'] = 'prepared_disabled_position'
        save()
        return evidence
    except BaseException as exc:
        session.abort(exc)
        raise


def replay_zero_route(driver, report, *, set_supported, confirm_support, confirm_free,
                      clock=time.monotonic, sleep=time.sleep, save=lambda: None):
    """@brief CURRENT已结束且失能托稳进入；必要时先归零，再倒放原实际段起点。
    @param driver 本会话独占的已验证设备驱动，连接所有权遵循该阶段的约定。
    @param report 本次会话或独立对比报告。
    @param set_supported 记录人工承托状态的回调。
    @param confirm_support 要求本次承托确认的回调。
    @param confirm_free 双手无接触且路线净空的人工确认回调。
    @param clock 返回单调时间s的可注入时钟。
    @param sleep 按s休眠的可注入函数。
    @param save 增量保存会话证据的回调。
    @return 包含返回路径及最终状态的原会话证据。
    """
    original = report.get('position_demo_route')
    _require(original is not None and original.get('outcome') == 'prepared_disabled_position', '缺少已完成的原始路线记录，不能倒放')
    segments = original.get('segments',[])
    _require(len(segments) == len(ZERO_ROUTE), '原始段记录不完整，不能猜测倒放路线')
    reverse = []
    for segment in reversed(segments):
        axis = segment['axis_id']
        _require(segment['status'] in ('arrived_and_settled','skipped_already_within_tolerance'), '原始段未完成')
        start = segment['start_actual_raw']
        _require(len(start) == 6, '原始实际段起点不完整')
        target = start[axis-1]
        _wire_position(axis,target)
        reverse.append((axis,target,f'倒放第{axis}轴到原实际段起点'))
    evidence = dict(return_to_zero_segments=[], reverse_segments=[])
    original.setdefault('replays',[]).append(evidence)
    session = _RouteSession(driver,evidence,set_supported=set_supported,confirm_support=confirm_support,
                            confirm_free=confirm_free,clock=clock,sleep=sleep,save=save)
    try:
        q = session.native_hold()
        return_to_zero = any(abs(v-2048) > TOLERANCE_RAW for v in q)
        plan = list(ZERO_ROUTE) + reverse if return_to_zero else reverse
        session.confirm_route(plan)
        # 确认期间可能被人工移动；以最新实际反馈决定是否必须先归零。
        q = session.countdown_start()
        if any(abs(v-2048) > TOLERANCE_RAW for v in q):
            _require(return_to_zero, '确认期间已离开零位，未确认额外归零扫掠路线，停止倒放')
            session.execute(ZERO_ROUTE,evidence['return_to_zero_segments'])
            q = session.snapshot(position=True,enabled=True)[2]
            _require(all(abs(v-2048) <= TOLERANCE_RAW for v in q), '倒放前尚未全部到零位容差')
        session.execute(reverse,evidence['reverse_segments'])
        expected = list(q)
        for axis, target, _ in reverse:
            expected[axis-1] = target
        actual = session.snapshot(position=True,enabled=True)[2]
        evidence.update(expected_return_raw=expected, return_actual_raw=list(actual))
        _require(all(abs(a-b) <= TOLERANCE_RAW for a,b in zip(expected,actual)),
                 '倒放结束仍有轴未到原实际段起点容差，不能宣告返回完成')
        session.supported_off()
        evidence['outcome'] = 'replayed_disabled_position'
        save()
        return evidence
    except BaseException as exc:
        session.abort(exc)
        raise
