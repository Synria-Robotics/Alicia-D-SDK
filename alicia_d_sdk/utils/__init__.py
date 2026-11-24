## @file
## @brief SDK组件及其明确的业务接口。
# Copyright (c) 2025 Synria Robotics Co., Ltd.
# Licensed under the MIT License.
#
# Author: Synria Robotics Team
# Website: https://synriarobotics.ai

# utils/__init__.py
from alicia_d_sdk.utils.logger import *
from alicia_d_sdk.utils.fps_utils import precise_sleep
def __getattr__(name):
    from importlib import import_module
    module = import_module("alicia_d_sdk.utils.trajectory_utils")
    try:
        return getattr(module, name)
    except AttributeError:
        raise AttributeError(name) from None
