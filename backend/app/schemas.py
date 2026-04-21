from datetime import datetime, timezone
from uuid import uuid4

from pydantic import BaseModel, Field


class ExampleRequest(BaseModel):
    input: str


class ExampleResponse(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    result: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
