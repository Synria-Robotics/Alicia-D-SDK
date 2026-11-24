# SDK 电流与重力补偿图形演示

13号和14号默认打开固定大小窗口，共用Tkinter＋Matplotlib界面和串口会话控制。
支持固件 `6.1.9` 和 `6.2.0`。连接及只读观察都先检查固件版本。版本检查失败时关闭该连接并显示原因。

以下命令从 SDK 源码根目录运行。

```powershell
python examples/14_demo_current_control.py
python examples/13_demo_gravity_compensation.py
```

同一串口一次只开一个窗口。默认自动发现D系列串口，显式--port失败直接结束；
可在窗口中编辑或用--port覆盖，不扫描其他串口。

## 14号：六滑块电流控制

- 连接只读；确认整臂及腕部托稳并点击“启动电流”后，才改变模式和使能。
- 每次启动都预装六轴零电流，运行后滑块才生效，不恢复上次滑块目标。
- --peak-currents默认值在main中，默认[0,5.8,3,0.8,0.8,0]A。零峰值轴禁用调节，仍显示测量。
- 正负方向沿用舵机电气电流方向。步长6.5mA，峰值向内取整，默认实际端点为
  ±[0,5.798,2.9965,0.7995,0.7995,0]A；固件保护仍可能进一步限幅。
- 一条串口工作线程合并滑块请求，只发送最新目标；停止会清除待发目标和启动请求。
- 零电流不等于失能，也不保持位置，运行中保持承托。

## 13号：实时重力补偿

“启动重力补偿”选择固件提供的 profile 3，实时补偿由板端计算。图形界面提供启停、反馈曲线和记录。可用模型由产品和固件决定。

修正后的板端重力来源只使能模型允许补偿的轴，当前profile3为第2～5轴，第1/6轴明确失能。这不等同于14号直接电流demo的“零电流目标”；后者保留原使能语义。失能轴仍可能被外力或偏心重力带动。

正常停止和关闭控制窗口，均确认托稳后执行：清除电流来源/输出→OFF及读回确认→POSITION及失能确认。
重力演示也走该流程，不再遗漏恢复位置模式。停止失败保留窗口、错误信息和“重试停止”，
不会以关闭串口冒充停止成功；明确重试时可重连同一个串口，重连不自动恢复输出。

### UR 腕部安装构型

`--get-mount` 只读查询生效和已保存构型。使用 `--set-mount current` 或 `--set-mount flipped180` 时，先托稳整臂、停止补偿并确认 POSITION 失能，再按提示保存。重启后使用已保存值。

```bash
python examples/13_demo_gravity_compensation.py --get-mount
python examples/13_demo_gravity_compensation.py --set-mount flipped180
```

## 曲线和记录

窗口约1180×760，显示最近30秒的六轴实测反馈，逐轴勾选显示。
查询目标间隔50ms，曲线刷新100ms，串口延迟可能降低实际采样率。

默认单位A。--torque-gains默认值在两个示例的main中，默认每轴2.0398；
选择“估算负载N·m（未标定）”只改变显示，不改变控制电流或原始数据。
该估算包含维持重力、摩擦及位置环误差的作用，不能称为准确输出轴力矩或外力。
厂家6.5mA/raw是寄存器电流定义，不是力矩系数，不能拿补偿误差反推它一定错误。

POSITION同样显示、采集实测电流；CURRENT专用目标/输出字段在POSITION记录为空。
过期、无效或故障反馈绘制为断点，不以0或旧测量冒充当前反馈。
CSV增量保存完整原始A值；JSON保存会话配置、最近样本及最近100条事件，不反复重写全部历史。
默认成对记录集中到仓库outputs/current/或outputs/gravity/；构型操作记录放outputs/mount/。显式路径优先，已有文件拒绝覆盖。

```powershell
python examples/14_demo_current_control.py --csv current.csv --output current-session.json
python examples/13_demo_gravity_compensation.py --observe --csv gravity-observe.csv
python examples/14_demo_current_control.py --dry-run
python examples/13_demo_gravity_compensation.py --preview
```

--observe为只读曲线，关闭不会改变已有出力。--dry-run只打印配置，不创建窗口或打开串口。
--preview只显示明确标记的模拟数据，不能启用真实控制，用于离线检查窗口。

## 异常和退出

- 一帧反馈年龄超过20ms只标记过期，暂停该帧后的调节，不直接卸力。
- 连续约1秒无有效反馈时冻结调节并弹窗，确认托稳后才失能；取消则保持暂停，不自动恢复写入。
- 外部按键改变模式、来源或使能后，界面同步状态并暂停原控制，不抢回控制或自动ON。
- 真实设备故障单独显示；清理失败需人工处理后重试，不能自动重新使能。
- 窗口关闭、Ctrl+C及实际可接收的SIGINT/SIGTERM/SIGBREAK信号进入同一关闭确认流程。
  Windows任务管理器硬强杀、断电等无法由SDK捕捉，不能保证弹窗或停止；本轮没有增加固件心跳。

其他操作见[示例说明](examples.md)。
