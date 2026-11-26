from typing import Any
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class WeatherRegion(Base):
    __tablename__ = "weather_regions"
    __table_args__ = (
        CheckConstraint("region BETWEEN 0 AND 63", name="weather_region_bounds"),
        CheckConstraint("temperature BETWEEN -100 AND 20", name="weather_temperature_bounds"),
    )
    world_id: Mapped[UUID] = mapped_column(ForeignKey("worlds.id"), primary_key=True)
    region: Mapped[int] = mapped_column(primary_key=True)
    observed_us: Mapped[int] = mapped_column(BigInteger)
    temperature: Mapped[int]
    kind: Mapped[str] = mapped_column(String(20))
    forecast: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)


class WeatherFront(Base):
    __tablename__ = "weather_fronts"
    __table_args__ = (
        CheckConstraint("number BETWEEN 0 AND 3 AND x BETWEEN 0 AND 7 AND y BETWEEN 0 AND 7",
                        name="weather_front_bounds"),
        CheckConstraint("radius BETWEEN 1 AND 2 AND cooling BETWEEN 0 AND 80", name="weather_front_shape"),
    )
    world_id: Mapped[UUID] = mapped_column(ForeignKey("worlds.id"), primary_key=True)
    number: Mapped[int] = mapped_column(primary_key=True)
    valid_from_us: Mapped[int] = mapped_column(BigInteger)
    x: Mapped[int]
    y: Mapped[int]
    radius: Mapped[int]
    cooling: Mapped[int]
