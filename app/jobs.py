"""Long work, such as an import, runs beside the website. The browser asks every second if it is ready, so no connection has to stay open."""
import logging
import secrets
import threading
import time

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from . import models as m
from .auth import require
from .deps import get_db

router = APIRouter()
JOBS: dict[str, dict] = {}
BUSY = threading.Lock()


def start(s: Session, user: m.User, work) -> dict:
    """`work(session, user)` gives the result. Only one at a time, so two saves cannot cross."""
    if not BUSY.acquire(blocking=False):
        raise HTTPException(409, "Another import is still working. Wait a minute and try again.")
    for k in [k for k, x in JOBS.items() if time.time() - x["at"] > 1800]:
        del JOBS[k]
    id, uid, bind = secrets.token_urlsafe(12), user.id, s.get_bind()
    job = JOBS[id] = {"at": time.time(), "user": uid, "state": "working"}

    def run():
        try:
            with Session(bind, expire_on_commit=False) as own:
                job.update(result=work(own, own.get(m.User, uid)), state="ready")
        except HTTPException as e:
            job.update(state="failed", detail=str(e.detail))
        except Exception as e:
            logging.exception("Import")
            job.update(state="failed", detail=f"The import stopped: {type(e).__name__}. Nothing was saved. Please send this message to support.")
        finally:
            BUSY.release()
    threading.Thread(target=run, daemon=True).start()
    return {"job": id}


@router.get("/admin/jobs/{id}")
def look(id: str, user: m.User = Depends(require("users.manage")), s: Session = Depends(get_db)):
    job = JOBS.get(id)
    if job is None or job["user"] != user.id:
        raise HTTPException(404, "The server started again while it was working. Nothing was saved. Please try again.")
    return {k: job[k] for k in ("state", "result", "detail") if k in job}
