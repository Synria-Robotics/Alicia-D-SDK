## @file
## @brief 15/26的图形界面与事件消费，不直接在Tk线程读写串口。
"""SDK-only current/gravity windows. Importing never opens a port or a window.

The serial worker exclusively owns the driver. Tk only consumes queued events.
"""
from __future__ import annotations
from functools import partial

from collections import deque
import json
import math
import queue
import signal
import time

from .demo_connection import REQUIRED_DEMO_FIRMWARE, open_demo_driver
from .current_recording import SessionRecorder
from .current_session import (CURRENT_STEP_A, DemoConfig, DemoController, SerialWorker,
                              StartCancelled, feedback_fresh)

## @brief 电流来源编号与界面显示名称映射。
SOURCE_NAMES = {0: '固定电流', 1: '重力补偿', 2: '遥操作', 3: 'MIT'}
## @brief 腕部固定安装构型与界面显示名称映射。
MOUNT_NAMES = {'current': '当前安装', 'flipped180': '安装翻转180°'}


def curve_values(f, unit, gains):
    """@brief 按显示单位转换有效测量，过期值输出曲线断点。
    @param f 六轴反馈记录，含实际A电流、计数及采样有效性。
    @param unit 显示单位标识；转换不改变原始A记录。
    @param gains 逐轴未标定的显示系数，单位N·m/A。
    @return 六轴显示值；无效轴为NaN，形成曲线断点。
    """
    if f is None:
        return (math.nan,) * 6
    return tuple((j['measured_ampere'] * (gains[i] if unit == 'nm' else 1.))
                 if j['valid'] and f['sample_age_ms'] <= 20 and not f['fault'] else math.nan
                 for i, j in enumerate(f['joints']))


class PreviewDriver:
    """@brief 显式离线窗口预览替身，不用于正常设备连接。
    """

    def get_current_feedback(self, timeout):
        """@brief 读取六轴电流和计数反馈，保留有效性与采样年龄。
        @param timeout 本次等待上限，单位s；超时不代表设备动作已撤销。
        @return 六轴实际反馈字典；正常通信超时时按接口返回空值。
        """
        t = time.monotonic()
        return dict(physical_mode=0, current_source=0, profile_id=3, fault=0, flags=0,
                    transition=0, feedback_valid_mask=63, sample_age_ms=2,
                    sample_timestamp_ms=int(t * 1000) & 0xffffffff,
                    joints=[dict(valid=True, position=2048, measured_ampere=.12*math.sin(t+i),
                                 requested_ampere=0., output_ampere=0.) for i in range(6)])

    def disconnect(self):
        """@brief 关闭当前连接并更新会话状态，不以断开代替失能确认。
        @return 无返回值；结果通过记录、事件或异常传递。
        """
        pass


class DemoWindow:
    """@brief 15/26的Tk交互窗口，只通过事件队列与控制线程通信。
    """
    def __init__(self, config, factory=open_demo_driver):
        # GUI dependencies stay lazy so dry-run/controller tests need no display.
        import tkinter as tk
        from tkinter import ttk, messagebox
        from matplotlib.figure import Figure
        from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
        from matplotlib import rcParams
        self.tk, self.ttk, self.messagebox = tk, ttk, messagebox
        self.config = config
        self.root = tk.Tk()
        title = '六轴电流控制' if config.mode == 'current' else '实时重力补偿'
        self.root.title(f'Alicia-D · {title}' + (' · 离线预览（模拟数据）' if config.preview else ''))
        width = min(1180, self.root.winfo_screenwidth()-60)
        height = min(760, self.root.winfo_screenheight()-90)
        self.root.geometry(f'{width}x{height}')
        self.root.resizable(False, False)
        self.root.configure(bg='#f4f6fa')
        self.root.protocol('WM_DELETE_WINDOW', self.request_close)
        style = ttk.Style(self.root)
        style.theme_use('clam')
        style.configure('.', font=('Microsoft YaHei UI', 10))
        style.configure('TFrame', background='#f4f6fa')
        style.configure('TLabel', background='#f4f6fa')
        style.configure('Title.TLabel', font=('Microsoft YaHei UI', 17, 'bold'))
        style.configure('State.TLabel', font=('Microsoft YaHei UI', 10), foreground='#174a7e')
        self.events = queue.Queue()
        self.history = deque(maxlen=6000)
        self.last_feedback = None
        self.ui_state = 'DISCONNECTED'
        self.mount_reboot_pending = False
        self.dialog_open = False
        self.closing = False
        self.signal_pending = False
        self.destroyed = False
        self.after_ids = set()
        self.old_signals = {}
        self.steps = [tk.IntVar(value=0) for _ in range(6)]
        self.value_labels, self.measured_labels, self.sliders = [], [], []
        self.visible = [tk.BooleanVar(value=True) for _ in range(6)]
        self.port = tk.StringVar(value=config.port)
        self.unit = tk.StringVar(value='电流 A')
        self.status = tk.StringVar(value='未连接；连接只读取状态，不自动使能')
        self.device_status = tk.StringVar(value='模式 —   来源 —   使能 —   反馈年龄 —')
        self.mount_text = tk.StringVar(value='安装构型 —')
        outer = ttk.Frame(self.root, padding=18)
        outer.pack(fill='both', expand=True)
        header = ttk.Frame(outer)
        header.pack(fill='x')
        ttk.Label(header, text=title, style='Title.TLabel').pack(side='left')
        ttk.Label(header, text='串口').pack(side='left', padx=(28, 6))
        self.port_entry = ttk.Entry(header, textvariable=self.port, width=12)
        self.port_entry.pack(side='left')
        self.connect_button = ttk.Button(header, text='连接', command=self.connect)
        self.connect_button.pack(side='left', padx=8)
        self.start_button = ttk.Button(header, text='启动电流' if config.mode == 'current' else '启动重力补偿', command=self.start_control, state='disabled')
        self.start_button.pack(side='right', padx=(8, 0))
        self.stop_button = ttk.Button(header, text='停止并恢复位置/失能', command=self.stop_control, state='disabled')
        self.stop_button.pack(side='right')
        ttk.Label(outer, textvariable=self.status, style='State.TLabel', wraplength=1100).pack(anchor='w', pady=(12, 3))
        ttk.Label(outer, textvariable=self.device_status).pack(anchor='w', pady=(0, 10))
        ttk.Label(outer, textvariable=self.mount_text).pack(anchor='w', pady=(0, 6))
        body = ttk.Frame(outer)
        body.pack(fill='both', expand=True)
        controls = ttk.Frame(body, width=310)
        controls.pack(side='left', fill='y', padx=(0, 16))
        controls.pack_propagate(False)
        ttk.Label(controls, text='目标电流 · A（运行时滑块生效）' if config.mode == 'current' else '六轴实测电流 · A', font=('Microsoft YaHei UI', 11, 'bold')).pack(anchor='w', pady=(0, 8))
        colors = ['#2274a5', '#e16b32', '#279977', '#ad5fa1', '#b59420', '#5d6ac5']
        for axis, cap in enumerate(config.raw_peaks):
            row = ttk.Frame(controls)
            row.pack(fill='x', pady=6)
            ttk.Checkbutton(row, text=f'J{axis+1}', variable=self.visible[axis], command=self.draw).grid(row=0, column=0, sticky='w')
            value = ttk.Label(row, text='0.0000 A' if config.mode == 'current' else '反馈 —', foreground=colors[axis])
            value.grid(row=0, column=1, sticky='e')
            self.value_labels.append(value)
            if config.mode == 'current':
                slider = tk.Scale(row, from_=-max(cap, 1), to=max(cap, 1), orient='horizontal',
                                  resolution=1, variable=self.steps[axis], showvalue=False,
                                  length=278, highlightthickness=0, bg='#f4f6fa',
                                  troughcolor='#dce3ed', command=lambda _, i=axis: self.slider_changed(i), state='disabled')
                slider.grid(row=1, column=0, columnspan=2, sticky='ew')
                self.sliders.append(slider)
            detail = ttk.Label(row, text=(f'峰值 ±{config.peaks[axis]:g} A' if cap else '峰值0，调节禁用') if config.mode == 'current' else '等待有效反馈', font=('Microsoft YaHei UI', 9))
            detail.grid(row=2, column=0, columnspan=2, sticky='w')
            self.measured_labels.append(detail)
            row.columnconfigure(1, weight=1)
        ttk.Label(controls, text=('零电流不等于失能，请保持承托。' if config.mode == 'current' else '补偿沿用板端模型，随实际姿态更新。') + '\n力矩显示为标称估算，尚未标定。', wraplength=285, foreground='#6b5260').pack(anchor='w', pady=10)
        plot = ttk.Frame(body)
        plot.pack(side='left', fill='both', expand=True)
        toolbar = ttk.Frame(plot)
        toolbar.pack(fill='x')
        ttk.Label(toolbar, text='反馈曲线 · 最近30秒').pack(side='left')
        selector = ttk.Combobox(toolbar, textvariable=self.unit, values=('电流 A', '估算负载 N·m（未标定）'), width=27, state='readonly')
        selector.pack(side='right')
        selector.bind('<<ComboboxSelected>>', lambda _: self.draw())
        rcParams['font.sans-serif'] = ['Microsoft YaHei', 'SimHei', 'DejaVu Sans']
        rcParams['axes.unicode_minus'] = False
        self.figure = Figure(figsize=(7.5, 5.4), dpi=100, facecolor='white')
        self.axes = self.figure.add_subplot(111)
        self.figure.subplots_adjust(left=.10, right=.97, top=.94, bottom=.12)
        self.axes.grid(alpha=.2)
        self.axes.set_xlim(-30, 0)
        self.axes.set_xlabel('时间（秒，距现在）')
        self.axes.set_ylabel('实测电流 A')
        self.lines = [self.axes.plot([], [], color=c, label=f'J{i+1}', linewidth=1.3)[0] for i, c in enumerate(colors)]
        self.axes.legend(loc='upper left', ncol=6, fontsize=9)
        self.canvas = FigureCanvasTkAgg(self.figure, master=plot)
        self.canvas.get_tk_widget().pack(fill='both', expand=True, pady=(8, 0))
        footer = ('离线预览：仅模拟曲线，不打开串口。' if config.preview else
                  '只读观察：关闭窗口不改变已有出力。' if config.observe else
                  '停止/关闭前请托稳；窗口会核对失能后才退出。')
        self.footer = tk.StringVar(value=footer)
        ttk.Label(outer, textvariable=self.footer, foreground='#626b7a', wraplength=1100, font=('Microsoft YaHei UI', 9)).pack(anchor='w', pady=(10, 0))
        try:
            recorder = None if config.preview else SessionRecorder(config)
        except Exception:
            self.root.destroy()
            raise
        if recorder:
            self.footer.set(footer + f'\n记录：{recorder.csv_path}')
        self.worker = SerialWorker(config, self.events, factory=factory, recorder=recorder)
        self.worker.start()
        for name in ('SIGINT', 'SIGTERM', 'SIGBREAK'):
            sig = getattr(signal, name, None)
            if sig is not None:
                try:
                    self.old_signals[sig] = signal.signal(sig, self.handle_signal)
                except ValueError:
                    pass
        if config.preview:
            self.worker.command('connect', 'OFFLINE')
        self.schedule(50, self.drain)
        self.schedule(100, self.redraw)

    def schedule(self, delay, callback):
        """@brief 登记一次Tk延迟回调，并在窗口退出时统一取消。
        @param delay Tk回调延迟，单位ms。
        @param callback 在明确阶段边界调用的业务回调。
        @return 无返回值；结果通过记录、事件或异常传递。
        """
        def invoke():
            """@brief 移除已执行的回调登记后调用窗口更新函数。
            @return 无返回值；结果通过记录、事件或异常传递。
            """
            self.after_ids.discard(token)
            if not self.destroyed:
                callback()
        token = self.root.after(delay, invoke)
        self.after_ids.add(token)

    def handle_signal(self, *_):
        # Signal handlers never open Tk dialogs or touch the serial driver.
        """@brief 把可捕捉退出信号转换为窗口关闭请求。
        @param _ 信号回调传入但本处理器不需要使用的附加参数。
        @return 无返回值；结果通过记录、事件或异常传递。
        """
        self.signal_pending = True

    def connect(self):
        """@brief 连接并核对设备，连接阶段本身不启用新的控制输出。
        @return 无返回值；结果通过记录、事件或异常传递。
        """
        self.connect_button.configure(state='disabled')
        self.port_entry.configure(state='disabled')
        self.worker.command('connect', self.port.get().strip())

    def start_control(self):
        """@brief 要求当前承托确认后向串口工作线程提交启动请求。
        @return 无返回值；结果通过记录、事件或异常传递。
        """
        if self.config.observe or self.config.preview:
            return
        if not self.messagebox.askokcancel('启动前确认', '请托稳整臂和腕部。\n启动将先停止已有出力，再切入本演示。\n确认已托稳并启动？', parent=self.root):
            return
        self.reset_sliders()
        self.start_button.configure(state='disabled')
        self.worker.command('start')

    def slider_changed(self, axis):
        """@brief 读取当前滑块目标并合并提交最新一组六轴目标。
        @param axis 关节轴索引或三维旋转轴，具体含义由当前接口说明确定。
        @return 无返回值；结果通过记录、事件或异常传递。
        """
        raw = tuple(v.get() for v in self.steps)
        self.value_labels[axis].configure(text=f'{raw[axis]*CURRENT_STEP_A:+.4f} A')
        if self.ui_state == 'RUNNING':
            self.worker.targets(raw)

    def reset_sliders(self):
        """@brief 把显示滑块归零；该操作不表示设备已经失能。
        @return 无返回值；结果通过记录、事件或异常传递。
        """
        for axis, value in enumerate(self.steps):
            value.set(0)
            if self.config.mode == 'current':
                self.value_labels[axis].configure(text='0.0000 A')

    def confirm_stop(self, close=False):
        """@brief 要求当前可靠承托后提交停止或关闭请求，取消则保持暂停。
        @param close 停止成功后是否关闭窗口。
        @return 无返回值；结果通过记录、事件或异常传递。
        """
        if self.config.observe or self.config.preview or self.ui_state == 'DISCONNECTED':
            self.worker.command('close' if close else 'stop')
            return
        if self.dialog_open:
            return
        self.dialog_open = True
        try:
            agreed = self.messagebox.askokcancel('停止前请托稳', '请先托稳整臂和腕部。\n确认后清除输出、失能并恢复位置模式。', parent=self.root)
        finally:
            self.dialog_open = False
        if agreed:
            self.closing = close
            self.worker.command('close' if close else 'stop')

    def stop_control(self):
        """@brief 进入承托确认停止流程。
        @return 无返回值；结果通过记录、事件或异常传递。
        """
        self.confirm_stop()

    def request_close(self):
        """@brief 处理窗口关闭请求，观察模式仅断开，控制模式先确认停止。
        @return 无返回值；结果通过记录、事件或异常传递。
        """
        if not self.worker.is_alive():
            self.finish()
        else:
            self.confirm_stop(close=True)

    def finish(self):
        """@brief 撤销窗口定时器、恢复信号处理器并销毁界面。
        @return 无返回值；结果通过记录、事件或异常传递。
        """
        if self.destroyed:
            return
        self.destroyed = True
        for token in self.after_ids:
            self.root.after_cancel(token)
        self.after_ids.clear()
        for name in ('_idle_draw_id', '_event_loop_id'):
            token = getattr(self.canvas, name, None)
            if token is not None:
                self.canvas.get_tk_widget().after_cancel(token)
                setattr(self.canvas, name, None)
        for sig, old in self.old_signals.items():
            signal.signal(sig, old)
        self.root.destroy()

    def drain(self):
        """@brief 在Tk线程消费串口事件并更新状态、反馈和停止重试提示。
        @return 无返回值；结果通过记录、事件或异常传递。
        """
        if self.signal_pending:
            self.signal_pending = False
            self.request_close()
            if self.destroyed:
                return
        try:
            while True:
                kind, payload = self.events.get_nowait()
                if kind == 'closed':
                    self.finish()
                    return
                if kind == 'state':
                    self.ui_state = payload['state']
                    self.status.set(payload['message'])
                    disconnected = self.ui_state == 'DISCONNECTED'
                    self.connect_button.configure(state='normal' if disconnected and not self.config.preview else 'disabled')
                    self.port_entry.configure(state='normal' if disconnected and not self.config.preview else 'disabled')
                    controllable = not (self.config.observe or self.config.preview)
                    self.start_button.configure(state='normal' if controllable and not getattr(self, 'mount_reboot_pending', False) and self.ui_state in ('MONITORING', 'PAUSED') else 'disabled')
                    self.stop_button.configure(state='normal' if controllable and not disconnected and self.ui_state != 'STOPPING' else 'disabled', text='重试停止' if self.ui_state == 'ERROR' else '停止并恢复位置/失能')
                    for slider, cap in zip(self.sliders, self.config.raw_peaks):
                        slider.configure(state='normal' if self.ui_state == 'RUNNING' and cap and controllable else 'disabled')
                elif kind == 'mount':
                    self.mount_reboot_pending = payload['reboot_required']
                    if self.mount_reboot_pending:
                        self.start_button.configure(state='disabled')
                    self.mount_text.set(f"安装构型：本次 {MOUNT_NAMES[payload['active_mount']]} / 已保存 {MOUNT_NAMES[payload['saved_mount']]}"
                                        + ('（需重启生效）' if payload['reboot_required'] else ''))
                elif kind == 'connection':
                    if payload.get('port'):
                        self.port.set(payload['port'])
                elif kind == 'feedback':
                    f = payload['feedback']
                    self.last_feedback = f
                    self.history.append((payload['host_monotonic_s'], f))
                    self.show_feedback(f)
                elif kind == 'problem':
                    self.status.set(payload)
                    if not self.closing:
                        self.confirm_stop()
                elif kind == 'stop_failed':
                    self.closing = False
                    self.status.set(f'停止未确认：{payload}。请保持承托并点击“重试停止”')
                elif kind in ('external', 'notice'):
                    self.status.set(payload)
                elif kind == 'stopped':
                    self.reset_sliders()
        except queue.Empty:
            pass
        self.schedule(50, self.drain)

    def show_feedback(self, f):
        """@brief 显示实际模式、反馈有效性和六轴测量值。
        @param f 六轴反馈记录，含实际A电流、计数及采样有效性。
        @return 无返回值；结果通过记录、事件或异常传递。
        """
        if f is None:
            self.device_status.set('通信中断 · 曲线留空，不以0代替反馈')
            return
        mode = '位置/速度' if f['physical_mode'] == 0 else '电流'
        source = '位置环' if f['physical_mode'] == 0 else SOURCE_NAMES.get(f['current_source'], '?')
        self.device_status.set(f"模式 {mode}   来源 {source}   使能 {'开' if f['flags'] & 4 else '关'}   年龄 {f['sample_age_ms']} ms   故障 {f['fault']}")
        for axis, j in enumerate(f['joints']):
            valid = j['valid'] and f['sample_age_ms'] <= 20 and not f['fault']
            measured = f"{j['measured_ampere']:+.3f} A" if valid else '无效/过期'
            if self.config.mode == 'gravity':
                self.value_labels[axis].configure(text=measured)
                self.measured_labels[axis].configure(text=f"位置计数 {j['position']}")
            else:
                target = f"{j['output_ampere']:+.3f} A" if f['physical_mode'] == 1 else '位置环'
                self.measured_labels[axis].configure(text=f'实测 {measured} · 执行 {target}')

    def draw(self):
        """@brief 绘制最近30秒数据，显示单位切换不修改原始记录。
        @return 无返回值；结果通过记录、事件或异常传递。
        """
        now = time.monotonic()
        while self.history and self.history[0][0] < now-30.:
            self.history.popleft()
        unit = 'nm' if self.unit.get().startswith('估算') else 'a'
        data = [(t-now, curve_values(f, unit, self.config.torque_gains)) for t, f in self.history]
        maximum = .1 if unit == 'a' else .2
        for axis, line in enumerate(self.lines):
            selected = self.visible[axis].get()
            line.set_visible(selected)
            line.set_data([v[0] for v in data], [v[1][axis] for v in data])
            if selected:
                maximum = max(maximum, max((abs(v[1][axis]) for v in data if math.isfinite(v[1][axis])), default=0.))
        self.axes.set_ylabel('估算负载力矩 N·m（未标定，非外力）' if unit == 'nm' else '实测电流 A')
        self.axes.set_ylim(-maximum*1.15, maximum*1.15)
        self.canvas.draw_idle()

    def redraw(self):
        """@brief 刷新曲线并安排下一次绘图回调。
        @return 无返回值；结果通过记录、事件或异常传递。
        """
        self.draw()
        self.schedule(100, self.redraw)

    def run(self):
        """@brief 执行当前模块的主循环或已确认的业务流程。
        @return 无返回值；结果通过记录、事件或异常传递。
        """
        self.root.mainloop()
        self.worker.join(2.)


def describe_demo_config(config):
    """@brief 离线输出窗口配置；不导入Tk、不创建线程或枚举串口。
    @param config 经过本机身份、模型和范围约束的配置；是否已确认由当前阶段校验。
    @return 无返回值；结果通过记录、事件或异常传递。
    """
    print(json.dumps(dict(
        hardware_opened=False, interface='GUI', mode=config.mode, port=config.port,
        profile_id=config.profile_id, initial_currents_A=[0.]*6, peaks_A=config.peaks,
        realizable_peaks_A=[x*CURRENT_STEP_A for x in config.raw_peaks],
        estimated_torque_gains_nm_per_A=config.torque_gains,
        torque_is_calibrated=False, window=[1180, 760],
        stop='STOP -> OFF confirmed -> POSITION/OFF confirmed', position_route=None,
    ), ensure_ascii=False, indent=2))


def create_demo_window(config, *, debug=False):
    """@brief 创建窗口；连接按钮只读识别，启动按钮确认后才启用输出。
    @param config 经过本机身份、模型和范围约束的配置；是否已确认由当前阶段校验。
    @param debug 是否输出详细连接诊断。
    @return 尚未自动连接设备的图形窗口对象。
    """
    factory = (lambda _: PreviewDriver()) if config.preview else partial(open_demo_driver, debug=debug)
    return DemoWindow(config, factory=factory)


def gui_main(mode, argv=None, *, port, profile_id=3, peaks=(0., 5.8, 3., .8, .8, 0.), torque_gains=(2.0398,)*6):
    """@brief 保留SDK图形入口兼容调用，参数须由demo预先解析。
    @param mode 当前业务或物理模式，不能仅据模式推断扭矩使能。
    @param argv 命令行参数序列；为空时读取当前进程参数。
    @param port 明确端口名；允许留空的连接接口会按自然数字降序发现D系列设备。
    @param profile_id 板端重力模型编号，模型是否可用由固件判断。
    @param peaks 六轴双向电流峰值，单位A；零值禁用对应滑块。
    @param torque_gains 逐轴未标定的显示估算系数，单位N·m/A。
    @return 进程退出码，成功为0，窗口初始化失败为1。
    @exception TypeError 当前接口的输入、状态或执行条件不满足时抛出；不据异常自动重放控制。
    @exception ValueError 当前接口的输入、状态或执行条件不满足时抛出；不据异常自动重放控制。
    """
    args = argv
    if not hasattr(args, 'port'):
        raise TypeError('请由demo的main解析参数后传入Namespace')
    if args.get_mount or args.set_mount is not None:
        if mode != 'gravity' or args.observe or args.preview or args.csv:
            raise ValueError('构型查询/保存仅用于15号，不能与--observe、--preview或--csv混用')
        from .mount_config_cli import run_mount_configuration
        return run_mount_configuration(args)
    try:
        config = DemoConfig(mode=mode, port=args.port, profile_id=profile_id, peaks=tuple(peaks),
                            torque_gains=tuple(torque_gains), observe=args.observe, interval=args.interval,
                            output=args.output, csv_path=args.csv, preview=args.preview)
    except ValueError as exc:
        raise ValueError(str(exc)) from exc
    if args.dry_run:
        describe_demo_config(config)
        return 0
    try:
        window = create_demo_window(config, debug=getattr(args, 'debug', False))
        window.run()
    except Exception as exc:
        print(f'窗口启动失败：{exc}')
        return 1
    return 0
