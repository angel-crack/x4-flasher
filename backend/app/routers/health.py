from fastapi import APIRouter, Request

router = APIRouter(tags=["health"])


@router.get("/api/health")
async def health(request: Request) -> dict:
    await request.app.state.db.command("ping")
    return {"ok": True}
