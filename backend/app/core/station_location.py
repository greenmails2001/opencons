# DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
"""Station chainage in metres and an optional WGS84 position."""

from typing import Self

from pydantic import BaseModel, Field, model_validator

from app.core.decimal_types import Decimal10_7, Decimal12_3

STATION_CHAINAGE_CHECK = "station_chainage_m >= 0 AND station_chainage_m <= 999999999.999"
STATION_GPS_CHECK = (
    "(latitude IS NULL AND longitude IS NULL) OR "
    "(latitude IS NOT NULL AND longitude IS NOT NULL AND latitude BETWEEN -90 AND 90 AND longitude BETWEEN -180 AND 180)"
)


class StationLocationFields(BaseModel):
    station_chainage_m: Decimal12_3 | None = Field(default=None, ge=0)
    latitude: Decimal10_7 | None = Field(default=None, ge=-90, le=90)
    longitude: Decimal10_7 | None = Field(default=None, ge=-180, le=180)

    @model_validator(mode="after")
    def _validate_coordinate_pair(self) -> Self:
        if len(self.model_fields_set & {"latitude", "longitude"}) == 1 or (
            (self.latitude is None) != (self.longitude is None)
        ):
            raise ValueError("Supply or clear latitude and longitude together")
        return self
