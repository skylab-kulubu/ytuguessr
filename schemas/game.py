from pydantic import BaseModel, EmailStr, Field
from typing import Optional

class StartGameRequest(BaseModel):
    school_mail: Optional[EmailStr] = None
    show_name: bool = True
    again: bool = False

class GuessRequest(BaseModel):
    latitude: float = Field(ge=-90, le=90, allow_inf_nan=False)
    longitude: float = Field(ge=-180, le=180, allow_inf_nan=False)
