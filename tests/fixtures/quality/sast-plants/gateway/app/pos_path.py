"""SAST plant: file path from request data (FR-003 path). Never imported."""
from fastapi import APIRouter, Request
from fastapi.responses import FileResponse

router = APIRouter()


@router.get("/files/{name}")
async def get_file(name: str):
    return FileResponse("/srv/files/" + name)  # PLANT: py-path-from-request


@router.get("/logs")
async def get_log(request: Request):
    with open(request.query_params["f"]) as fh:  # PLANT: py-path-from-request
        return fh.read()
