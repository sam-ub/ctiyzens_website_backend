"""Authenticated notification API and WebSocket endpoint."""

from fastapi import (
    APIRouter,
    Query,
    Request,
    Response,
    WebSocket,
    WebSocketDisconnect,
    status,
)

from app.core.config import settings
from app.core.deps import CurrentUser, DbSession
from app.core.security import create_websocket_ticket, decode_token
from app.modules.notifications import service
from app.modules.notifications.realtime import connections
from app.modules.notifications.schemas import (
    NotificationOut,
    UnreadCountOut,
    WebSocketTicketOut,
)

router = APIRouter(prefix="/notifications", tags=["notifications"])


@router.get("", response_model=list[NotificationOut])
async def list_notifications(
    db: DbSession,
    current_user: CurrentUser,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
):
    return await service.list_notifications(
        db,
        current_user.id,
        limit=limit,
        offset=offset,
    )


@router.get("/unread-count", response_model=UnreadCountOut)
async def get_unread_count(db: DbSession, current_user: CurrentUser):
    return UnreadCountOut(count=await service.unread_count(db, current_user.id))


@router.post("/socket-ticket", response_model=WebSocketTicketOut)
async def socket_ticket(request: Request, current_user: CurrentUser):
    if settings.WEBSOCKET_PUBLIC_URL:
        base = settings.WEBSOCKET_PUBLIC_URL.rstrip("/")
    else:
        base = str(request.base_url).rstrip("/")
    base = base.replace("https://", "wss://").replace("http://", "ws://")
    url = base + "/notifications/ws"
    return WebSocketTicketOut(
        ticket=create_websocket_ticket(str(current_user.id)),
        url=url,
    )


@router.patch("/{notification_id}/read", response_model=NotificationOut)
async def mark_read(
    notification_id: int,
    db: DbSession,
    current_user: CurrentUser,
):
    return await service.mark_read(db, current_user.id, notification_id)


@router.post("/read-all", status_code=status.HTTP_204_NO_CONTENT)
async def mark_all_read(db: DbSession, current_user: CurrentUser):
    await service.mark_all_read(db, current_user.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.websocket("/ws", name="notification_websocket")
async def notification_websocket(websocket: WebSocket, ticket: str):
    payload = decode_token(ticket)
    if payload is None or payload.get("type") != "websocket":
        await websocket.close(code=4401)
        return
    try:
        user_id = int(payload["sub"])
    except (KeyError, TypeError, ValueError):
        await websocket.close(code=4401)
        return

    await connections.connect(user_id, websocket)
    try:
        await websocket.send_json({"event": "connected"})
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        await connections.disconnect(user_id, websocket)
