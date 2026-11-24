## @file
## @brief 入口异常报告及进程退出码转换。
"""示例公共退出处理；业务函数在参数解析之后才导入。"""
from alicia_d_sdk.hardware.connection_discovery import ConnectionDiscoveryError
from alicia_d_sdk.utils.logger import logger


def demo_exit_code(error):
    """@brief 把入口已捕获的异常转为退出码；连接层已报告的原因不重复打印。
    @param error 本次捕获的异常对象。
    @return 普通失败为1，人工中断为130。
    """
    if isinstance(error, ConnectionDiscoveryError):
        return 1
    if isinstance(error, KeyboardInterrupt):
        logger.warning('操作已中断；以设备实际状态及会话记录为准')
        return 130
    logger.error(f'{type(error).__name__}: {error}', raise_exception=False)
    return 1


def execute_demo(function, args):
    """@brief 执行已解析参数的示例，统一返回失败退出码，不打印重复连接错误。
    @param function 被调用的业务函数或协议功能编号，具体语义由本接口确定。
    @param args 入口已解析参数或协议规定的参数载荷，结构由本函数所属接口定义。
    @return 业务函数的明确退出码，非整数业务结果映射为0。
    """
    try:
        result = function(args)
        return result if type(result) is int else 0
    except (Exception, KeyboardInterrupt) as error:
        return demo_exit_code(error)
