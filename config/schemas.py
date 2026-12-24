from typing import Literal

from pydantic import BaseModel, Field


class ProfilePatch(BaseModel):
    budget: int | None = Field(default=None, ge=1, le=1000000, description='本次新购预算，人民币元')
    usage: str | None = Field(default=None, description='用途、游戏或分辨率需求')
    resolution: Literal['1080p', '1440p', '2160p'] | None = Field(default=None, description='用户明确指定的游戏分辨率')
    workload: Literal['gaming', 'esports', 'mixed', 'creator', 'office'] | None = Field(default=None, description='用户明确指定的主要工作负载')
    games: list[str] | None = Field(default=None, description='用户明确指定的游戏列表')
    owned_ids: list[str] = Field(default_factory=list, description='已确认拥有的硬件 ID，合并到记忆')
    remove_owned_ids: list[str] = Field(default_factory=list, description='用户明确要求移除的已有硬件 ID')
