from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator
from slugify import slugify


class CategoryCreate(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    slug: str | None = Field(
        default=None,
        min_length=2,
        max_length=120,
        pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$",
        json_schema_extra={"examples": ["my-awesome-category"]},
    )

    @model_validator(mode="after")
    def fill_slug(self):
        if not self.slug:
            self.slug = slugify(self.name)
        if not self.slug:
            raise ValueError("Could not generate a slug from the name; provide one explicitly")
        return self


class CategoryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    slug: str
    created_at: datetime