from typing import Optional

from pydantic import BaseModel, Field, model_validator

from app.schemas.user import EmailPattern, UserResponse


class RegisterRequest(BaseModel):
    email: EmailPattern
    password: str = Field(..., min_length=8, max_length=128)
    full_name: Optional[str] = Field(None, max_length=255)
    consent_accepted: bool = False


class LoginRequest(BaseModel):
    email: EmailPattern
    password: str = Field(..., min_length=1, max_length=128)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserResponse


class UpdateMeRequest(BaseModel):
    full_name: Optional[str] = Field(None, max_length=255)
    display_name: Optional[str] = Field(None, max_length=255)

    @model_validator(mode="after")
    def validate_name_non_empty(self) -> "UpdateMeRequest":
        raw = self.full_name if self.full_name is not None else self.display_name
        if raw is None or not raw.strip():
            raise ValueError("Tên hiển thị không được để trống.")
        self.full_name = raw.strip()
        self.display_name = raw.strip()
        return self


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(..., min_length=1, max_length=128)
    new_password: str = Field(..., min_length=8, max_length=128)
