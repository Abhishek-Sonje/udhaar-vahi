import asyncio
import base64
import binascii
import hmac
import logging
import os
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from secrets import token_hex, token_urlsafe
from time import monotonic
from typing import Literal

from fastapi import Body, Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from livekit import api
from pydantic import BaseModel

import ledger
from voice_idle import VOICE_IDLE_SECONDS

STATIC = Path(__file__).parent / "static"
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
COOKIE = "udhaar_session"
def load_session_key():
    value = os.getenv("SESSION_KEY")
    if value and value.strip():
        return value.encode()
    logging.getLogger(__name__).warning(
        "SESSION_KEY is unset. Using an ephemeral signing key. Set the same SESSION_KEY on all web workers."
    )
    return token_urlsafe(32).encode()


SESSION_KEY = load_session_key()
AGENT_NAME = "udhaar-vahi"
VOICE_COOLDOWN_SECONDS = 3
VOICE_TOKEN_SECONDS = 15


@dataclass
class VoiceSlot:
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    next_request: float = 0
    join_until: float = 0
    physical_room: str = ""


# For multiple processes, use Redis leases keyed by dashboard room and an atomic
# acquire/check/replace operation, retaining the LiveKit room check before releasing a lease.
voice_slots: dict[str, VoiceSlot] = {}

VOICE_ERRORS = {
    "cooldown": ("काही सेकंद थांबा आणि पुन्हा प्रयत्न करा.", "Wait a few seconds, then try again."),
    "active": ("या खोलीत आवाज सत्र आधीच सुरू आहे किंवा जोडत आहे.",
               "A voice session is already active or connecting for this room."),
    "unavailable": ("आवाज सेवा सध्या उपलब्ध नाही. थोड्या वेळाने पुन्हा प्रयत्न करा.",
                    "Voice is temporarily unavailable. Try again shortly."),
}


@asynccontextmanager
async def lifespan(_app):
    ledger.initialize()
    yield


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.middleware("http")
async def pilot_gate(request, call_next):
    password = os.getenv("PILOT_PASSWORD", "")
    host = request.url.hostname
    if not password and (host not in LOCAL_HOSTS or request.client.host not in LOCAL_HOSTS):
        return PlainTextResponse("फोनवर उघडण्यासाठी PILOT_PASSWORD सेट करा.", 403)
    if password:
        scheme, _, credentials = request.headers.get("authorization", "").partition(" ")
        provided = b""
        if scheme.lower() == "basic":
            try:
                username, _, provided = base64.b64decode(credentials, validate=True).partition(b":")
                if username != b"pilot":
                    provided = b""
            except (ValueError, binascii.Error):
                pass
        if not hmac.compare_digest(provided, password.encode()):
            return PlainTextResponse("प्रवेशासाठी पासवर्ड द्या.", 401,
                                     headers={"WWW-Authenticate": 'Basic realm="Udhaar pilot"'})
    if request.method == "POST" and request.headers.get("content-type", "").split(";")[0] != "application/json":
        return PlainTextResponse("JSON आवश्यक आहे.", 415)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    return response


def sign(room):
    return hmac.digest(SESSION_KEY, room.encode(), "sha256").hex()


def get_room(request: Request):
    value = request.cookies.get(COOKIE, "")
    room, _, signature = value.partition(".")
    if room.startswith("udhaar-") and len(room) == 39 and signature.isascii():
        if hmac.compare_digest(signature, sign(room)):
            return room
    return None


def require_room(request: Request):
    room = get_room(request)
    if not room:
        raise HTTPException(401, "पान पुन्हा उघडा.")
    return room


@app.exception_handler(ledger.LedgerError)
async def invalid_ledger(_request, exc):
    return JSONResponse({"detail": str(exc)}, status_code=409)


@app.get("/")
def home(request: Request):
    response = FileResponse(STATIC / "index.html")
    if not get_room(request):
        room = "udhaar-" + token_hex(16)
        response.set_cookie(COOKIE, room + "." + sign(room), httponly=True, samesite="strict",
                            secure=request.url.hostname not in LOCAL_HOSTS)
    return response


def voice_configured():
    return all(os.getenv(key) for key in ("LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET"))


class VoiceRequest(BaseModel):
    language: Literal["mr", "en"] = "mr"


@app.get("/api/config")
def config(_room: str = Depends(require_room)):
    return {"voice": voice_configured() and (STATIC / "voice.bundle.js").exists(),
            "today": ledger.today().isoformat(), "voiceIdleSeconds": VOICE_IDLE_SECONDS}


async def voice_room_exists(room):
    async with api.LiveKitAPI(url=os.environ["LIVEKIT_URL"], api_key=os.environ["LIVEKIT_API_KEY"],
                            api_secret=os.environ["LIVEKIT_API_SECRET"]) as client:
        result = await client.room.list_rooms(api.ListRoomsRequest(names=[room]))
    return any(entry.name == room for entry in result.rooms)


@app.post("/api/voice")
async def voice_token(request: VoiceRequest, room: str = Depends(require_room)):
    def message(kind):
        return VOICE_ERRORS[kind][request.language == "en"]

    if not voice_configured():
        raise HTTPException(503, message("unavailable"))
    slot = voice_slots.setdefault(room, VoiceSlot())
    async with slot.lock:
        now = monotonic()
        if now < slot.next_request:
            raise HTTPException(429, message("cooldown"), headers={"Retry-After": str(VOICE_COOLDOWN_SECONDS)})
        slot.next_request = now + VOICE_COOLDOWN_SECONDS
        if now < slot.join_until:
            raise HTTPException(409, message("active"))
        if slot.physical_room:
            try:
                active = await asyncio.wait_for(voice_room_exists(slot.physical_room), timeout=4)
            except Exception as error:
                raise HTTPException(503, message("unavailable")) from error
            finally:
                slot.next_request = monotonic() + VOICE_COOLDOWN_SECONDS
            if active:
                raise HTTPException(409, message("active"))
        voice_room = f"{room}-voice"
        token = (
            api.AccessToken()
            .with_identity("shopkeeper")
            .with_ttl(timedelta(seconds=VOICE_TOKEN_SECONDS))
            .with_grants(api.VideoGrants(room_join=True, room=voice_room, can_publish=True,
                                        can_publish_sources=["microphone"], can_subscribe=True))
            .with_room_config(api.RoomConfiguration(empty_timeout=15, departure_timeout=5, agents=[
                api.RoomAgentDispatch(agent_name=AGENT_NAME, metadata=request.language),
            ]))
            .to_jwt()
        )
        slot.physical_room = voice_room
        slot.join_until = monotonic() + VOICE_TOKEN_SECONDS + 2
    return {"serverUrl": os.environ["LIVEKIT_URL"], "token": token}


@app.get("/api/customers")
def customers(q: str = "", _room: str = Depends(require_room)):
    return ledger.customers(q)


@app.get("/api/customers/{customer_id}")
def account(customer_id: int, month: str | None = None, _room: str = Depends(require_room)):
    return ledger.account(customer_id, month)


@app.get("/api/customers/{customer_id}/entries/{entry_id}/history")
def history(customer_id: int, entry_id: str, _room: str = Depends(require_room)):
    return ledger.history(customer_id, entry_id)


@app.get("/api/draft")
def current_draft(room: str = Depends(require_room)):
    return ledger.pending(room)


@app.post("/api/draft")
def manual_draft(request: dict = Body(), room: str = Depends(require_room)):
    return ledger.prepare(room, request)


@app.post("/api/draft/{draft_id}/confirm")
def confirm(draft_id: str, room: str = Depends(require_room)):
    return ledger.confirm(room, draft_id)


@app.get("/api/draft/{draft_id}/receipt")
def saved_receipt(draft_id: str, room: str = Depends(require_room)):
    return ledger.receipt(room, draft_id)


@app.post("/api/draft/{draft_id}/cancel")
def cancel(draft_id: str, room: str = Depends(require_room)):
    ledger.cancel(room, draft_id)
    return {"ok": True}
