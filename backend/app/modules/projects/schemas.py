"""Project request / response models."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    organization_id: uuid.UUID | None = None


class ProjectRename(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    min_effect: float | None = Field(
        default=None, gt=0, lt=1, description="The smallest quality gain worth proving for this project."
    )


class ProjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    name: str
    description: str | None
    created_by: uuid.UUID
    created_at: datetime
    min_effect: float
