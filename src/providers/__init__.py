"""LLM Provider registry.

Provides a decorator-based registration mechanism and a factory function
to build provider instances by name.
"""

# 模块说明：LLM Provider 注册表
# 提供基于装饰器的 Provider 注册机制和工厂函数。
# 核心功能：
# - register(name): 装饰器，将 Provider 类注册到全局注册表
# - build_provider(name, **kwargs): 工厂函数，按名称实例化 Provider
# - list_providers(): 列出所有已注册的 Provider 名称
# 使用方式：
#   @register("qwen")
#   class QwenProvider:
#       ...
#   provider = build_provider("qwen", api_key="xxx")

from __future__ import annotations

# 全局 Provider 注册表 {名称: 类}
_REGISTRY: dict[str, type] = {}


def register(name: str):
    """Decorator to register an LLM provider implementation.

    装饰器 - 将 LLM Provider 类注册到全局注册表。

    参数:
        name: Provider 名称（如 "qwen"）

    用法:
        @register("qwen")
        class QwenProvider:
            ...
    """
    def _wrap(cls):
        _REGISTRY[name] = cls
        return cls
    return _wrap


def build_provider(name: str, **init_kwargs):
    """Build a provider instance by name.

    按名称构建 Provider 实例。

    参数:
        name: 已注册的 Provider 名称（如 "qwen"）
        **init_kwargs: 传递给 Provider 构造函数的参数

    返回:
        Provider 实例

    异常:
        ConfigError: Provider 名称未注册时抛出
    """
    from src.exceptions import ConfigError
    if name not in _REGISTRY:
        raise ConfigError(f"unknown llm_provider={name}, available={list(_REGISTRY.keys())}")
    return _REGISTRY[name](**init_kwargs)


def list_providers() -> list[str]:
    """Return a list of all registered provider names.

    返回所有已注册的 Provider 名称列表。

    返回:
        Provider 名称字符串列表
    """
    return list(_REGISTRY.keys())


# 自动导入所有内置 Provider，触发 @register 装饰器注册
import src.providers.qwen  # noqa: E402, F401
