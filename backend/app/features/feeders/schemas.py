from pydantic import BaseModel, ConfigDict, Field


class FeederCreate(BaseModel):
    grid_id: int
    code: str = Field(min_length=1, max_length=32)
    name: str = Field(min_length=1, max_length=200)


class FeederUpdate(BaseModel):
    # grid_id is immutable: moving a feeder between grids would rewrite Grid report history.
    code: str | None = Field(default=None, min_length=1, max_length=32)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    is_active: bool | None = None


class FeederOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    grid_id: int
    code: str
    name: str
    is_active: bool
