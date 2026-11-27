from typing import Literal

from pydantic import Field

from app.exploration.mission_schemas import DispatchScout, MissionQuote

OutpostKind = Literal["mining", "oil", "military", "logistics", "research", "thermal"]


class FoundOutpost(DispatchScout):
    kind: OutpostKind
    name: str = Field(min_length=3, max_length=64, pattern=r"\S")


class FoundQuote(MissionQuote):
    kit_milli: dict[str, int]
    startup_milli: dict[str, int]
    personnel: int
    personnel_bulk_milli: int
    used_slots: int
    maximum_slots: int
