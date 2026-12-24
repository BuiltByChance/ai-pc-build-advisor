from pydantic import BaseModel, Field


class ProfilePatch(BaseModel):
    budget: int | None = Field(default=None, ge=1, le=1000000, description='本次新购预算，人民币元')
    usage: str | None = Field(default=None, description='用途、游戏或分辨率需求')
    owned_ids: list[str] = Field(default_factory=list, description='已确认拥有的硬件 ID，合并到记忆')
    remove_owned_ids: list[str] = Field(default_factory=list, description='用户明确要求移除的已有硬件 ID')
