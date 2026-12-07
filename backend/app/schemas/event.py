import uuid
from datetime import datetime, timezone

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator

MAX_SEATS_PER_EVENT = 2000


#input 

class CategoryIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    
    name:str = Field(min_length=1, max_length=50)
    price_paise: int = Field(ge=0, le=10_000_000)  # 0 = free
    rows: int = Field(ge=1, le=100)
    seats_per_row: int = Field(ge=1, le=100)
    
    
def _must_be_future(v: datetime | None) -> datetime | None :
    if v is not None and v <= datetime.now(timezone.utc):
        raise ValueError("starts_at must be in the future")
    return v


def _check_banner(v: str | None) -> str | None:
    if v is not None and not v.startswith(("https://", "https://")):
        raise ValueError("banner_url must start with http:// or https://")
    return v


def _check_categories(cats: list[CategoryIn] | None) -> list[CategoryIn] | None:
    if cats is None:
        return cats 
    names = [c.name.lower() for c in cats]
    
    if len(set(names)) != len(names):
        raise ValueError("Category names must be unique within an event")
    
    total = sum(c.rows * c.seats_per_row for c in cats)
    if total > MAX_SEATS_PER_EVENT:
        raise ValueError(f"An event can have at most {MAX_SEATS_PER_EVENT} seats (you asked for {total})")
    return cats 


class EventCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True) 
    
    title: str = Field(min_length=3, max_length=200)
    description: str = Field(default="", max_length=5000)
    venue: str = Field(min_length=1, max_length=200)
    starts_at: AwareDatetime 
    banner_url : str | None = Field(default=None, max_length=500)
    categories: list[CategoryIn] = Field(min_length=1, max_length=10)
    
    @field_validator("starts_at")
    @classmethod
    def _future(cls, v):
        return _must_be_future(v)

    @field_validator("banner_url")
    @classmethod
    def _banner(cls, v):
        return _check_banner(v)

    @field_validator("categories")
    @classmethod
    def _cats(cls, v):
        return _check_categories(v)
    
    
class EventUpdate(BaseModel):
    """PATCH body: send only what you want to change."""
    model_config = ConfigDict(str_strip_whitespace=True)
    
    title: str | None = Field(default=None, min_length=3, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    venue: str | None = Field(default=None, min_length=1, max_length=200)
    starts_at: AwareDatetime | None = None
    banner_url: str | None = Field(default=None, max_length=500)  # null clears it
    categories: list[CategoryIn] | None = Field(default=None, min_length=1, max_length=10)

    @field_validator("starts_at")
    @classmethod
    def _future(cls, v):
        return _must_be_future(v)

    @field_validator("banner_url")
    @classmethod
    def _banner(cls, v):
        return _check_banner(v)

    @field_validator("categories")
    @classmethod
    def _cats(cls, v):
        return _check_categories(v)
    
    @model_validator(mode="after")
    def _no_explicit_nulls(self):
        for f in ("title", "description", "venue", "starts_at", "categories"):
            if f in self.model_fields_set and getattr(self, f) is None:
                raise ValueError(f"{f} cannot be null")
        return self 
    
    
#output 
class CategoryOut(BaseModel):
    id: uuid.UUID
    name: str
    price_paise: int
    rows: int
    seats_per_row: int
    total: int
    available: int
    held: int
    sold: int
    
    
class EventBase(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organizer_id: uuid.UUID
    title: str
    description: str
    venue: str
    banner_url: str | None
    starts_at: datetime
    status: str
    created_at: datetime
    
    
class EventSummary(EventBase):
    price_from_paise: int | None 
    total_seats : int 
    available_seats: int 
    
    
class EventDetail(EventBase):  # event page
    categories: list[CategoryOut]
    total_seats: int
    available_seats: int


class EventPage(BaseModel):
    items: list[EventSummary]
    page: int
    page_size: int
    total: int


class SeatOut(BaseModel):
    id: uuid.UUID
    category_id: uuid.UUID
    row_label: str
    seat_number: int
    status: str  # available | held | sold