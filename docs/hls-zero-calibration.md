# HLS整臂永久调零

此操作修改舵机内部永久零点。必须人工将整臂可靠支撑在URDF的q=0实物姿态，
底层API要求调用前显式设置POSITION并关闭输出；02/17交互入口在第一次托稳确认后准备失能，第二次零姿态确认后才写入。SDK不代替工装或人工确认，不自动使能扭矩。固件最终检查六轴能力和硬件前置条件，并按单轴事务逐轴处理整臂请求。

## Python入口

- `ServoDriver.hls_zero_calibration_status(timeout=1.0)`：只读查询，返回字典。
- `ServoDriver.hls_zero_calibrate(timeout=30.0)`：先查询能力/非忙/锁定状态，03/00只发一次，
  等待generation递增一（16位回绕）对应的新终态。只有phase=COMPLETED、reason=0、
  complete_mask=0x3f、lock_unconfirmed_mask=0才返回completed=True。
- `SynriaRobotAPI`提供同名安全入口，返回相同字典，不执行额外硬件初始化动作。

FAILED终态返回字典，`completed=False`，保留`reason`和所有掩码。忙、未确认锁定、发送结果
不确定或异常完成抛`zero_calibration_transaction.ZeroCalibrationError`。查询或事务超时抛
`ZeroCalibrationTimeout`，两种异常均有`last_status`属性。超时不代表已取消，也不能重发写入。
若固件拒绝开始且generation没有变化，SDK不会将旧终态误认成新事务，而是超时并附最后状态。
旧固件不支持03/01时，在任何03/00写入前退出；不会降级到盲写。

事务与现有力控接口共用互斥锁，暂停后台读线程，结束/异常后在仍连接时恢复原线程。
只读查询可重发，03/00永久写入绝不自动重发，也不调用`acquire_info(wait=True)`。

## 线协议

CRC为现有用户帧CRC32的低8位，覆盖命令字到载荷，不含AA/CRC/FF。

| 帧 | 字节（十六进制） |
| --- | --- |
| 开始（原帧不变） | `AA 03 00 01 FE A8 FF` |
| 只读查询 | `AA 03 01 01 FE CRC FF` |
| 查询响应 | `AA 03 01 21 <33字节载荷> CRC FF`，共39字节 |

长度字段`21`为十六进制，即十进制33。载荷布局：

| 字节偏移 | 内容 |
| --- | --- |
| 0 | version=1 |
| 1 | phase：0 IDLE、1 ACTIVE、2 CLEANUP、3 COMPLETED、4 FAILED |
| 2 | reason，固件原因码原值 |
| 3 | current_axis，0或ID1..6 |
| 4 | complete_mask，完成且post位置有效的轴 |
| 5 | lock_unconfirmed_mask，EEPROM锁定未确认的轴 |
| 6 | backup_valid_mask，pre位置备份有效的轴 |
| 7..8 | generation，小端uint16 |
| 9..20 | pre_position_raw，六个小端uint16 |
| 21..32 | post_position_raw，六个小端uint16 |

SDK保留全部原始槽位，并额外给出`pre_position_valid`/`post_position_valid`布尔数组。
有效性只由对应掩码决定，填零槽位不能解释为真实测量零。`completed`是派生完成标志，
串口发送成功、ACTIVE、CLEANUP和上一代的COMPLETED都不能证明本次调零完成。

## 统一入口与兼容入口

从SDK仓库根目录运行，Windows及Ubuntu参数一致：

```sh
python examples/02_demo_set_new_zero.py --status
python examples/02_demo_set_new_zero.py
python examples/17_hls_zero_calibration.py
python examples/17_hls_zero_calibration.py --calibrate
```

02号是统一入口，默认交互调零；`--status`仅查询。17号保留力控兼容入口，默认只读，`--calibrate`执行同一两步确认流程；标准舵机提示使用02号。两者共用SDK会话，不加载运动学模型，只建立一次已验证连接。其他历史demo不随之重构。

按数字比较控制板版本：低于6.1.9默认走标准协议，并显示未读取舵机型号；大于或等于6.1.9，使用现有`get_force_status()`读取六轴型号寄存器3/4。六轴两字节型号完全一致，主型号9走标准路径、10走力控路径；内部固件寄存器0/1不同不影响此判定。新版本不再要求恰为6.1.9，9.9.9同样必须取得真实型号。

混装、型号不同、缺轴、未支持型号、坏响应或超时均列出J1～J6的型号数字，缺失项显示“未知”，然后拒绝调零，不发送失能或调零指令。现有固件0/0、255/255空身份不当作有效型号。部分新版本标准臂没有完整身份响应时也会拒绝，本轮不扩展固件或协议，不按序列号猜测或在查询失败后降级。

交互流程先识别，再确认托稳并关闭出力。力控路径必要时STOP清除电流、发送OFF并核验、恢复POSITION及原默认限流并核验；标准路径保留旧失能指令，由用户确认实际已失能。然后人工摆好机械零姿态并再次确认，永久写入只尝试一次。旧`CALIBRATE`确认文本仍在第二次确认中接受。

正常只显示版本/型号所选路径、中文状态和结果，不输出JSON、掩码和长数组。失败显示中文原因、相关关节；未知原因码保留数字。`--debug`才显示原始状态及堆栈。标准协议没有完成反馈，只能报告“请求已发送，旧协议无法确认完成”，不得据此自动重发。

完成、取消、Ctrl+C或EOF退出均不自动恢复力矩；主动取消不打印堆栈。永久写入已尝试后中断或超时，设备可能仍在执行，应保持支撑、勿重发，先用只读模式查询。断开串口不代表板端事务已停止。

## 可选记录与默认输出

02/17默认不创建会话JSON。需要排查时明确指定新路径，已有文件拒绝覆盖：

```sh
python examples/02_demo_set_new_zero.py --status --output outputs/zero/status.json
python examples/17_hls_zero_calibration.py --calibrate --output outputs/zero/calibration.json
```

记录保留握手身份、型号判定、人工确认、是否尝试永久写入、真实结果及异常最后状态。`--urdf-reference`继续仅作为17号可选记录元数据，不加载URDF或声称机械方向已验收。

13/14自动记录分别放到仓库`outputs/gravity/`、`outputs/current/`，构型会话放到`outputs/mount/`；显式输出路径优先。根目录已有demo会话归档到`outputs/legacy/`，不删除或覆盖，整个`outputs/`被Git忽略。历史标定输出保持原位，新标定输出由GravComp管理。SDK原有文本logger仍使用被忽略的`logs/`，不是调零会话JSON。

## 底层与弃用API

底层`hls_zero_calibrate()`的算法、线协议、单次写入及终态核验保持不变，不替代交互层的托稳确认。高层旧`zero_calibration()`仍为弃用兼容API，本次02/17不再依赖它按序列号分流；直接调用旧API的用户应查阅其现有说明。所有路径都不自动恢复力矩。
