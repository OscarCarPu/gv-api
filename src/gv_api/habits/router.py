from collections.abc import Awaitable
from typing import Annotated

from fastapi import Depends
from starlette.requests import Request
from starlette.responses import Response

from gv_api.auth import full_router
from gv_api.core.deps import service
from gv_api.core.encoding import respond
from gv_api.core.http import error, internal_error, parse_body, parse_id, query
from gv_api.habits.errors import InvalidError, NotFoundError
from gv_api.habits.schemas import CreateHabitRequest, LogUpsertRequest, UpdateHabitRequest
from gv_api.habits.service import HabitsService

router = full_router()
Svc = Annotated[HabitsService, Depends(service(HabitsService))]


async def _answer(call: Awaitable[object], failure: str, status: int = 200) -> Response:
    try:
        result = await call
    except NotFoundError as err:
        return error(404, str(err))
    except InvalidError as err:
        return error(400, str(err))
    except Exception as err:
        return internal_error(err, failure)
    if result is None:
        return Response(status_code=204)
    return respond(status, result)


@router.get("/habits")
async def get_daily(request: Request, svc: Svc) -> Response:
    return await _answer(svc.daily_view(query(request, "date")), "Failed to get daily habits")


@router.post("/habits")
async def create_habit(request: Request, svc: Svc) -> Response:
    req = await parse_body(request, CreateHabitRequest, "Invalid Body")
    return await _answer(svc.create_habit(req), "Failed to create habit", 201)


@router.post("/habits/log")
async def upsert_log(request: Request, svc: Svc) -> Response:
    req = await parse_body(request, LogUpsertRequest, "Invalid Body")
    return await _answer(svc.log_habit(req), "Failed to log habit")


@router.put("/habits/{id}")
async def update_habit(id: str, request: Request, svc: Svc) -> Response:
    habit_id = parse_id(id, "habit")
    req = await parse_body(request, UpdateHabitRequest, "Invalid Body")
    return await _answer(svc.update_habit(habit_id, req), "Failed to update habit")


@router.delete("/habits/{id}")
async def delete_habit(id: str, svc: Svc) -> Response:
    return await _answer(svc.delete_habit(parse_id(id, "habit")), "Failed to delete habit")


@router.get("/habits/{id}/history")
async def get_history(id: str, request: Request, svc: Svc) -> Response:
    call = svc.get_history(
        parse_id(id, "habit"),
        query(request, "frequency"),
        query(request, "start_at"),
        query(request, "end_at"),
    )
    return await _answer(call, "Failed to get habit history")
