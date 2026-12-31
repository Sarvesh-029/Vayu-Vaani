"""Planner task CRUD endpoints with weather suitability enrichment."""

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.chat import get_openmeteo_client
from app.db import get_db
from app.models.db_models import Task
from app.models.schemas import TaskCreateRequest, TaskResponse, TaskUpdateRequest
from app.services.openmeteo_client import OpenMeteoClient
from app.services.task_weather import enrich_tasks_with_weather

router = APIRouter(tags=["tasks"])


@router.get("/tasks", response_model=list[TaskResponse], summary="List planner tasks")
async def list_tasks(
    db: Session = Depends(get_db),  # noqa: B008
    om_client: OpenMeteoClient = Depends(get_openmeteo_client),  # noqa: B008
) -> list[TaskResponse]:
    """Return all tasks ordered by date/time with weather verdicts for open outdoor tasks."""
    rows = db.scalars(
        select(Task).order_by(Task.completed.asc(), Task.task_date.asc(), Task.task_time.asc())
    ).all()
    return await enrich_tasks_with_weather(list(rows), om_client)


@router.post(
    "/tasks",
    response_model=TaskResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a planner task",
)
async def create_task(
    payload: TaskCreateRequest,
    db: Session = Depends(get_db),  # noqa: B008
    om_client: OpenMeteoClient = Depends(get_openmeteo_client),  # noqa: B008
) -> TaskResponse:
    """Persist a new task; always succeeds even if the weather API fails."""
    task = Task(
        title=payload.title.strip(),
        task_date=payload.date,
        task_time=payload.time,
        location_name=payload.location_name.strip(),
        lat=payload.lat,
        lon=payload.lon,
        timezone=payload.timezone,
        is_outdoor=payload.is_outdoor,
        completed=payload.completed,
    )
    db.add(task)
    db.commit()
    db.refresh(task)
    enriched = await enrich_tasks_with_weather([task], om_client)
    return enriched[0]


@router.patch("/tasks/{task_id}", response_model=TaskResponse, summary="Update a planner task")
async def update_task(
    task_id: int,
    payload: TaskUpdateRequest,
    db: Session = Depends(get_db),  # noqa: B008
    om_client: OpenMeteoClient = Depends(get_openmeteo_client),  # noqa: B008
) -> TaskResponse:
    """Update task fields or completion status; always saves even if weather API fails."""
    task = db.get(Task, task_id)
    if task is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Task {task_id} not found.",
        )

    if payload.title is not None:
        task.title = payload.title.strip()
    if payload.date is not None:
        task.task_date = payload.date
    if payload.clear_time:
        task.task_time = None
    elif payload.time is not None:
        task.task_time = payload.time
    if payload.location_name is not None:
        task.location_name = payload.location_name.strip()
    if payload.lat is not None:
        task.lat = payload.lat
    if payload.lon is not None:
        task.lon = payload.lon
    if payload.timezone is not None:
        task.timezone = payload.timezone
    if payload.is_outdoor is not None:
        task.is_outdoor = payload.is_outdoor
    if payload.completed is not None:
        task.completed = payload.completed

    db.commit()
    db.refresh(task)
    enriched = await enrich_tasks_with_weather([task], om_client)
    return enriched[0]


@router.delete(
    "/tasks/{task_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a planner task",
)
async def delete_task(
    task_id: int,
    db: Session = Depends(get_db),  # noqa: B008
) -> Response:
    """Delete a planner task by ID."""
    task = db.get(Task, task_id)
    if task is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Task {task_id} not found.",
        )
    db.delete(task)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
