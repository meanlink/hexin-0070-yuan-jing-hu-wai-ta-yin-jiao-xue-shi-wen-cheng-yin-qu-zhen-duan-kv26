from fastapi import APIRouter

from domain import grading_routes, patch_routes, session_routes

router = APIRouter()
router.include_router(session_routes.router)
router.include_router(patch_routes.router)
router.include_router(grading_routes.router)
