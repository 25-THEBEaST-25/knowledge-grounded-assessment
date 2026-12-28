"""The base of every JSON request body."""
from pydantic import BaseModel, model_validator


def _refuse_unstorable(value) -> None:
    if isinstance(value, str):
        if "\x00" in value or any("\ud800" <= ch <= "\udfff" for ch in value):
            raise ValueError("The text contains a character that cannot be stored (NUL, or half of an emoji or symbol). "
                             "Nothing was saved. Remove it and try again.")
    elif isinstance(value, dict):
        for item in value.items():
            _refuse_unstorable(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _refuse_unstorable(item)


class RequestBody(BaseModel):
    """Refuses (422) text that no database column can hold, in any field at any depth. JSON can carry both: PostgreSQL
    has no NUL, and a lone surrogate is not valid UTF-8 anywhere."""

    @model_validator(mode="before")
    @classmethod
    def _storable(cls, data):
        _refuse_unstorable(data)
        return data
