from typing import Literal

from pydantic import BaseModel, Field


class BuildConstraints(BaseModel):
    """明确可执行的硬约束及软偏好。0 / any 表示未限制。"""
    min_ram_gb: int = Field(default=0, ge=0, le=256)
    min_ssd_gb: int = Field(default=0, ge=0, le=16000)
    reserve: int = Field(default=0, ge=0, le=1000000)
    cpu_brand: Literal['any', 'AMD', 'Intel'] = 'any'
    gpu_brand: Literal['any', 'AMD', 'NVIDIA'] = 'any'
    memory_type: Literal['any', 'DDR4', 'DDR5'] = 'any'
    case_size: Literal['any', 'compact', 'ATX'] = 'any'
    preferred_cpu_brand: Literal['any', 'AMD', 'Intel'] = 'any'
    preferred_gpu_brand: Literal['any', 'AMD', 'NVIDIA'] = 'any'


class ConstraintsPatch(BaseModel):
    min_ram_gb: int | None = Field(default=None, ge=0, le=256)
    min_ssd_gb: int | None = Field(default=None, ge=0, le=16000)
    reserve: int | None = Field(default=None, ge=0, le=1000000)
    cpu_brand: Literal['any', 'AMD', 'Intel'] | None = None
    gpu_brand: Literal['any', 'AMD', 'NVIDIA'] | None = None
    memory_type: Literal['any', 'DDR4', 'DDR5'] | None = None
    case_size: Literal['any', 'compact', 'ATX'] | None = None
    preferred_cpu_brand: Literal['any', 'AMD', 'Intel'] | None = None
    preferred_gpu_brand: Literal['any', 'AMD', 'NVIDIA'] | None = None


class ProfilePatch(BaseModel):
    budget: int | None = Field(default=None, ge=1, le=1000000, description='本次新购预算，人民币元')
    usage: str | None = Field(default=None, description='用途、游戏或分辨率需求')
    resolution: Literal['1080p', '1440p', '2160p'] | None = Field(default=None, description='用户明确指定的游戏分辨率')
    workload: Literal['gaming', 'esports', 'mixed', 'creator', 'office'] | None = Field(default=None, description='用户明确指定的主要工作负载')
    games: list[str] | None = Field(default=None, description='用户明确指定的游戏列表')
    owned_ids: list[str] = Field(default_factory=list, description='已确认拥有的硬件 ID，合并到记忆')
    remove_owned_ids: list[str] = Field(default_factory=list, description='用户明确要求移除的已有硬件 ID')
    constraints: ConstraintsPatch | None = None
    upgrade_mode: bool | None = None
    replaceable_ids: list[str] | None = Field(default=None, description='已拥有但允许替换的配件 ID；其余锁定')
