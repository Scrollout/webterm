"""SAST plant, negative: only the base name of the request value is used. Never imported."""
import os

from fastapi import APIRouter
from fastapi.responses import FileResponse

router = APIRouter()


@router.get("/files/{name}")
async def get_file(name: str):
    return FileResponse(os.path.join("/srv/files", os.path.basename(name)))
