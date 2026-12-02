from collections.abc import Awaitable
from typing import Annotated

from fastapi import Depends
from starlette.requests import Request
from starlette.responses import Response

from gv_api.auth import full_router
from gv_api.core.deps import service
from gv_api.core.encoding import respond
from gv_api.core.http import error, internal_error, parse_body, parse_id
from gv_api.fitness.errors import InvalidError, NotFoundError
from gv_api.fitness.schemas import CreateWeightRequest, CreateWorkoutRequest, UpdateSettingsRequest
from gv_api.fitness.service import FitnessService

router = full_router()
Svc = Annotated[FitnessService, Depends(service(FitnessService))]


async def _answer(call: Awaitable[object], failure: str, status: int = 200) -> Response:
    try:
        result = await call
    except NotFoundError:
        return error(404, "not found")
    except InvalidError as err:
        return error(400, str(err))
    except Exception as err:
        return internal_error(err, failure)
    if result is None:
        return Response(status_code=204)
    return respond(status, result)


@router.get("/fitness")
async def overview(svc: Svc) -> Response:
    return await _answer(svc.overview(), "Failed to load fitness overview")


@router.post("/fitness/weights")
async def add_weight(request: Request, svc: Svc) -> Response:
    req = await parse_body(request, CreateWeightRequest, "invalid body")
    return await _answer(svc.add_weight(req), "Failed to log weight", 201)


@router.delete("/fitness/weights/{id}")
async def delete_weight(id: str, svc: Svc) -> Response:
    return await _answer(svc.delete_weight(parse_id(id, "weight")), "Failed to delete weight")


@router.post("/fitness/workouts")
async def add_workout(request: Request, svc: Svc) -> Response:
    req = await parse_body(request, CreateWorkoutRequest, "invalid body")
    return await _answer(svc.add_workout(req), "Failed to log workout", 201)


@router.delete("/fitness/workouts/{id}")
async def delete_workout(id: str, svc: Svc) -> Response:
    return await _answer(svc.delete_workout(parse_id(id, "workout")), "Failed to delete workout")


@router.get("/fitness/settings")
async def get_settings(svc: Svc) -> Response:
    return await _answer(svc.settings(), "Failed to load fitness settings")


@router.put("/fitness/settings")
async def update_settings(request: Request, svc: Svc) -> Response:
    req = await parse_body(request, UpdateSettingsRequest, "invalid body")
    return await _answer(svc.update_settings(req), "Failed to update fitness settings")
