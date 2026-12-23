"""Saved locations CRUD endpoints."""

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.chat import get_openmeteo_client
from app.db import get_db
from app.models.db_models import SavedLocation
from app.models.schemas import LocationCreateRequest, LocationResponse
from app.services.geocoding import geocode_location
from app.services.openmeteo_client import OpenMeteoClient, OpenMeteoError

router = APIRouter(tags=["locations"])


@router.get("/locations", response_model=list[LocationResponse], summary="List saved locations")
async def list_locations(db: Session = Depends(get_db)) -> list[LocationResponse]:  # noqa: B008
    """Return all saved favorite locations ordered from newest to oldest."""
    rows = db.scalars(select(SavedLocation).order_by(SavedLocation.created_at.desc())).all()
    return [LocationResponse.model_validate(row) for row in rows]


@router.post(
    "/locations",
    response_model=LocationResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Save a favorite location",
)
async def create_location(
    payload: LocationCreateRequest,
    db: Session = Depends(get_db),  # noqa: B008
    om_client: OpenMeteoClient = Depends(get_openmeteo_client),  # noqa: B008
) -> LocationResponse:
    """Save a location; geocodes automatically if lat/lon are omitted."""
    name = payload.name.strip()
    lat = payload.lat
    lon = payload.lon
    state = payload.state
    country = payload.country
    timezone = payload.timezone or "UTC"

    if lat is None or lon is None:
        try:
            geo = await geocode_location(om_client, name)
        except OpenMeteoError as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=exc.message,
            ) from exc

        candidates = geo.get("candidates") or []
        if not geo.get("found") or not candidates:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Could not find coordinates for '{name}'.",
            )
        chosen = geo.get("location") or candidates[0]
        name = chosen.get("name") or name
        lat = float(chosen["lat"])
        lon = float(chosen["lon"])
        state = state or chosen.get("state")
        country = country or chosen.get("country")
        timezone = payload.timezone or chosen.get("timezone") or "UTC"

    existing = db.scalars(select(SavedLocation)).all()
    for item in existing:
        if round(item.lat, 3) == round(lat, 3) and round(item.lon, 3) == round(lon, 3):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"'{item.name}' is already in saved locations.",
            )

    location = SavedLocation(
        name=name,
        lat=lat,
        lon=lon,
        state=state,
        country=country,
        timezone=timezone,
    )
    db.add(location)
    db.commit()
    db.refresh(location)
    return LocationResponse.model_validate(location)


@router.delete(
    "/locations/{location_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a saved location",
)
async def delete_location(
    location_id: int,
    db: Session = Depends(get_db),  # noqa: B008
) -> Response:
    """Delete a saved location by ID."""
    location = db.get(SavedLocation, location_id)
    if location is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Location {location_id} not found.",
        )
    db.delete(location)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
