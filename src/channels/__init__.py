"""Channel registry for notification channels.

Provides a decorator-based registration mechanism and a factory function
to instantiate channels by name.
"""

# 模块说明：通知渠道注册表
# 提供基于装饰器的通知渠道注册机制和工厂函数。
# 核心功能：
# - register_channel(name): 装饰器，将渠道类注册到全局注册表
# - build_channel(name, **kwargs): 工厂函数，按名称实例化渠道
# 使用方式：
#   @register_channel("dingtalk")
#   class DingTalkChannel:
#       ...
#   channel = build_channel("dingtalk", webhook_url="https://...")

from __future__ import annotations

from typing import Dict, Type

# 全局通知渠道注册表 {名称: 类}
_CHANNEL_REGISTRY: Dict[str, Type] = {}


def register_channel(name: str):
    """Decorator to register a notification channel class by name.

    装饰器 - 将通知渠道类注册到全局注册表。

    参数:
        name: 渠道名称（如 "dingtalk", "email"）

    用法:
        @register_channel("dingtalk")
        class DingTalkChannel:
            ...
    """

    def _wrap(cls):
        _CHANNEL_REGISTRY[name] = cls
        return cls

    return _wrap


def build_channel(name: str, **kwargs):
    """Instantiate a registered channel by name.

    按名称构建通知渠道实例。

    参数:
        name: 已注册的渠道名称（如 "dingtalk", "email"）
        **kwargs: 传递给渠道构造函数的参数

    返回:
        渠道实例

    异常:
        ValueError: 渠道名称未注册时抛出
    """
    if name not in _CHANNEL_REGISTRY:
        raise ValueError(f"Unknown channel: {name}")
    return _CHANNEL_REGISTRY[name](**kwargs)


# 自动导入所有内置通知渠道，触发 @register_channel 装饰器注册
import src.channels.dingtalk  # noqa: E402, F401
import src.channels.email  # noqa: E402, F401
