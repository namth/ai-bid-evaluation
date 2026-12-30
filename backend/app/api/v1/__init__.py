from fastapi import APIRouter

from app.api.v1 import (
    audit_logs,
    auth,
    chat,
    criteria_sets,
    documents,
    evaluations,
    exports,
    health,
    kb,
    packages,
    summary,
    users,
)

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(audit_logs.router)
api_router.include_router(packages.router)
api_router.include_router(criteria_sets.router)
api_router.include_router(documents.router)
api_router.include_router(evaluations.router)
api_router.include_router(chat.router)
api_router.include_router(exports.router)
api_router.include_router(kb.router)
api_router.include_router(summary.router)
