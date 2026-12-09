# SDK电流与重力补偿图形演示

13号用于板端重力补偿，14号用于直接电流控制。两者提供反馈曲线和记录，要求固件6.1.9或6.2.0支持相应接口。

---

## 启动与连接

以下命令从SDK仓库根目录运行：

```bash
python examples/13_demo_gravity_compensation.py
python examples/14_demo_current_control.py
```

默认自动发现D系列串口，或用`--port`指定端口；显式端口失败时不切换其他设备。同一串口一次只开一个窗口。连接时先检查版本和能力，未确认前不启动控制。

| 运行方式 | 行为 |
| --- | --- |
| 默认 | 打开真实设备控制窗口，连接后等待用户确认启动 |
| `--observe` | 只读观察，关闭窗口不改变设备已有出力 |
| `--dry-run` | 打印配置，不创建窗口或连接设备 |
| `--preview` | 显示标记为模拟数据的窗口，不连接设备或启用真实控制 |

## 13号：重力补偿

点击“启动重力补偿”后，程序按已确认的流程选择板端模型并启动补偿。默认使用profile 3；可用模型由产品、安装构型和固件决定，SDK不在本地替换系数。

当前产品模型补偿第2～5轴，第1、6轴不出力。失能轴仍可能受外力或偏心重力带动，不应将“有补偿”理解为整臂锁定。

### 安装构型

独立入口17号默认只查询，显式`--set-mount`才保存。UR显示`current＝标准UR`、`flipped180＝异型UR`。ADVS／ADVX／ADVT由V身份固定异型，真实Flash值不决定其构型，也不因旧值提示重启；旧U及ADLU保留原配置行为。ADUS／ADUX、ADVS／ADVX不开放保存；不支持查询的设备明确报告失败。UR标签只用于已确认的UR产品，ALOHA／ARX保留通用安装构型名称。13号原有参数继续可用，新V产品需配套固件及SDK。

```bash
python examples/17_demo_ur_mount.py
python examples/17_demo_ur_mount.py --set-mount flipped180
python examples/17_demo_ur_mount.py --set-mount current --dry-run
```

`--get-mount`只读查询当前生效与已保存的构型。保存前先托稳整臂、停止补偿并确认POSITION失能，再按提示单次保存并回读。ADUT/ADLU可保存current或flipped180，重启后生效；ADVT只能保存flipped180，其构型始终固定，无需为此重启。ADWT/ADLW、ADLT及实际检测为力控的ADLS/ADLX仅支持保存current。非力控产品不保存补偿安装标志，只读查询仍保留。翻转配置不是把关节角度加180°，也不会执行调零。超时后先查询，不重复保存。窗口依据`reboot_required`阻止未生效配置启动补偿，V的旧Flash值不触发该限制。

```bash
python examples/13_demo_gravity_compensation.py --get-mount
python examples/13_demo_gravity_compensation.py --set-mount flipped180
```

## 14号：直接电流控制

- 确认整臂及腕部托稳并点击“启动电流”后，才改变模式和使能。
- 每次启动预装六轴零电流，随后滑块才生效，不恢复上一次目标。
- `--peak-currents`默认`[0, 5.8, 3, 0.8, 0.8, 0] A`；零峰值轴禁用调节，但仍显示测量。
- 电流方向沿用舵机电气方向，步长6.5 mA。峰值向内取整后，默认实际端点为`±[0, 5.798, 2.9965, 0.7995, 0.7995, 0] A`，实际输出还受固件保护限制。
- 滑块请求合并为最新目标；停止时清除待发目标和启动请求。

零电流不保持位置，也不等于关闭力矩。14号零电流轴与13号明确失能的轴具有不同的出力语义。

---

## 目标、反馈与限流

| 名称 | 含义 |
| --- | --- |
| 目标电流 | 电流模式下请求的出力目标，单位A，可正可负 |
| 实测电流 | 舵机测量值，只读，需同时检查有效性和采样年龄 |
| 位置模式电流上限 | 位置环允许使用的最大电流，不是电流目标，也不等于PID刚度 |
| 补偿输出上限 | 限制当前补偿来源的输出，不替代位置模式限流或硬件保护 |

模式切换由板端状态机完成，不应把电流模式的目标直接当作位置模式的限流。测得电流不等于目标或上限，也不能直接当作准确关节力矩。

## 曲线、单位与记录

窗口显示最近30秒的六轴反馈，可逐轴选择显示。默认查询间隔为50 ms，曲线刷新间隔为100 ms，实际采样率受串口延迟影响。

- 默认显示实测电流A。`--torque-gains`默认每轴2.0398 N·m/A，只用于未经标定的显示估算，不改变控制或原始记录，也不代表准确关节力矩或外力。
- POSITION下也可记录实测电流，CURRENT专用字段在POSITION记录中留空。
- 过期、无效或有故障的反馈显示为断点，不使用0或旧测量填充。
- CSV增量保存原始电流A；JSON保存会话配置、最近样本及最近100条事件。
- 默认输出分别位于仓库`outputs/gravity/`和`outputs/current/`；安装构型记录位于`outputs/mount/`。显式路径优先，已有文件不覆盖。

```bash
python examples/13_demo_gravity_compensation.py --observe --csv outputs/gravity/observe.csv
python examples/14_demo_current_control.py --csv outputs/current/run.csv --output outputs/current/run.json
```

## 停止与异常处理

正常停止或关闭正在控制的窗口时，先确认整臂已可靠托稳，再清除电流输出、关闭出力并读回确认，最后恢复POSITION失能。停止失败会保留窗口、错误和“重试停止”，关闭串口不能代替停止确认。

- 单帧反馈年龄超过20 ms时标记过期并暂停对应调节，不直接卸力。
- 连续约1秒无有效反馈时冻结调节，确认托稳后才失能；取消则保持暂停，不自动恢复写入。
- 外部操作改变模式、来源或使能时，界面同步状态并暂停原控制，不自动抢回控制。
- 真实故障单独显示；清理失败应处理原因后显式重试，不自动重新使能。
- 可接收的退出信号进入同一确认流程；强制结束进程或断电无法保证执行软件停止。

完整参数见[示例说明](examples.md)，API语义见[API参考](api_reference.md)。

力控写入适用于ADLT、ADUT/ADVT/ADWT及别名ADLU/ADLW，以及完整六轴HLS的ADLS/ADLX。ADVT固定UR/flipped180，ADVS/ADVX不开放力控；ADLT使用ALOHA/current。SDK允许ALOHA候选提交请求，固件依据实际六轴能力和运行状态返回成功或拒绝；普通位置、速度及调零按实际舵机协议处理。
