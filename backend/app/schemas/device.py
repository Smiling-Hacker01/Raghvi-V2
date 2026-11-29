"""Schemas for device token registration."""

from pydantic import BaseModel, Field


class DeviceRegisterRequest(BaseModel):
    token: str = Field(min_length=1, max_length=512)
    platform: str = "android"


class DeviceResponse(BaseModel):
    id: str
    platform: str
    created_at: str
