"""
core/compat.py — pydantic v1 / v2 兼容层

设计意图（spec §4.2）：
  - 默认用 pydantic v1（纯 Python，避开 pydantic-core Rust）
  - 提供 v1/v2 一致的高级接口
  - 业务代码 import `from core.compat import BaseModel, Field, validator`
  - 即使将来切到 v2，业务代码也不变

用法（v1 风格 + v2 风格兼容）：
    from core.compat import BaseModel, Field

    class MyConfig(BaseModel):
        name: str
        count: int = 0
        enabled: bool = True

        # v1 风格（v2 仍兼容但 DeprecationWarning）
        @validator("name")
        def check_name(cls, v):
            if not v:
                raise ValueError("name required")
            return v

        # v2 风格（推荐写法）
        # @field_validator("name")
        # @classmethod
        # def check_name(cls, v): ...
"""
from __future__ import annotations

import pydantic

_PYDANTIC_VERSION = "v1" if pydantic.VERSION.startswith("1.") else "v2"

# BaseModel / Field 两个版本都从 pydantic 主模块导出
from pydantic import BaseModel, Field  # noqa: F401

# validator / root_validator 在 v2 已废弃但仍可导入（带 DeprecationWarning）
# 业务代码应尽量用 v2 的 @field_validator / @model_validator
if _PYDANTIC_VERSION == "v1":
    from pydantic import validator  # noqa: F401
    from pydantic import root_validator  # noqa: F401
else:
    # v2: 不导入，避免污染业务命名空间
    # 需要时业务代码用 `from pydantic import field_validator` 自己拿
    validator = None  # type: ignore
    root_validator = None  # type: ignore


def pydantic_version() -> str:
    """返回当前 pydantic 版本字符串（用于日志）。"""
    return pydantic.VERSION


def ensure_dict(obj: Any) -> dict[str, Any]:
    """统一 BaseModel / dict 的 dict 化（v1/v2 API 不同，需兼容）。"""
    # v1: .dict(); v2: .model_dump()
    if hasattr(obj, "model_dump"):
        return obj.model_dump()
    if hasattr(obj, "dict"):
        return obj.dict()
    if isinstance(obj, dict):
        return obj
    return dict(obj)


def model_to_jsonable(model: Any) -> Any:
    """递归转 BaseModel / list / dict 为 JSON 可序列化对象。"""
    if hasattr(model, "model_dump"):
        return model_to_jsonable(model.model_dump())
    if hasattr(model, "dict"):
        return model_to_jsonable(model.dict())
    if isinstance(model, dict):
        return {k: model_to_jsonable(v) for k, v in model.items()}
    if isinstance(model, (list, tuple)):
        return [model_to_jsonable(v) for v in model]
    return model


# 重新导出（统一入口）
__all__ = [
    "BaseModel",
    "Field",
    "validator",
    "root_validator",
    "pydantic_version",
    "ensure_dict",
    "model_to_jsonable",
]