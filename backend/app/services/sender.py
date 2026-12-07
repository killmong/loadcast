"""Sending runs in a background thread per job, one job per user at a time, so people can
close the page while a campaign goes out. Progress is saved to the database as it goes."""
import logging
import threading
import time
from datetime import timedelta

from sqlalchemy import select, update

from ..core.google import AuthError, SendError
from ..db import session_scope
from ..models import SendJob, SendLog, User, now
from ..security import UserError
from . import lists, mailbox
from .campaigns import send_one

log = logging.getLogger("sgrmailer.sender")
MAX_EVENTS = 200
_stop_flags: dict[int, threading.Event] = {}
_lock = threading.Lock()


def running_job(db, user):
    return db.scalar(select(SendJob).where(SendJob.user_id == user.id, SendJob.status == "running"))


def job_json(job: SendJob | None):
    if not job:
        return None
    return {"id": job.id, "campaign": job.campaign, "status": job.status, "total": job.total, "sent": job.sent,
            "failed": job.failed, "left": job.left, "message": job.message, "events": job.events[-50:],
            "created_at": lists.iso(job.created_at), "finished_at": lists.iso(job.finished_at)}


def start(db, user: User, plan, client=None):
    if not plan["batch"]:
        raise UserError("There is nobody left to email in this campaign today.")
    client = client or mailbox.make_client(user)
    with _lock:
        if running_job(db, user):
            raise UserError("A send is already running. Wait for it to finish or stop it first.")
        job = SendJob(user_id=user.id, campaign=plan["campaign"], status="running", total=len(plan["batch"]),
                      left=len(plan["todo"]), events=[])
        db.add(job)
        db.commit()
        _stop_flags[job.id] = threading.Event()
    threading.Thread(target=_run, args=(job.id, user.id, plan, client), daemon=True,
                     name=f"send-job-{job.id}").start()
    return job


def request_stop(db, user: User):
    job = running_job(db, user)
    if not job:
        raise UserError("Nothing is being sent right now.")
    job.stop_requested = True
    db.commit()
    flag = _stop_flags.get(job.id)
    if flag:
        flag.set()
    return job


def _save(job_id, **changes):
    with session_scope() as db:
        job = db.get(SendJob, job_id)
        events = changes.pop("event", None)
        for k, v in changes.items():
            setattr(job, k, v)
        if events:
            job.events = (list(job.events or []) + [events])[-MAX_EVENTS:]


def _run(job_id, user_id, plan, client):
    stop = _stop_flags[job_id]
    batch = plan["batch"]
    sent = failed = streak = 0
    message = ""
    try:
        for i, rec in enumerate(batch, 1):
            if stop.is_set():
                message = "Stopped by you."
                break
            row = {"campaign": plan["campaign"], "port": " / ".join(rec["ports"])[:500],
                   "services": ", ".join(rec["services"])[:500], "email": rec["email"]}
            try:
                send_one(client, plan, rec)
            except AuthError as e:
                message = str(e)
                _log(user_id, job_id, row, "failed", str(e))
                failed += 1
                break
            except (SendError, OSError) as e:
                failed += 1
                streak += 1
                detail = str(e) if isinstance(e, SendError) else f"network error, may or may not have gone out: {e}"
                _log(user_id, job_id, row, "failed", detail)
                _save(job_id, failed=failed, event=f"[{i}/{len(batch)}] FAILED {rec['email']}: {detail[:200]}")
                if streak >= 3:
                    message = ("Stopped: 3 failures in a row. This usually means a Gmail connection, "
                               "permission or sending-limit problem.")
                    break
            else:
                sent += 1
                streak = 0
                _log(user_id, job_id, row, "sent", "")
                _save(job_id, sent=sent, left=len(plan["todo"]) - sent,
                      event=f"[{i}/{len(batch)}] sent {rec['email']}")
            if i < len(batch):
                stop.wait(plan["delay"])
    except Exception:  # never leave a job "running" forever
        log.exception("send job %s crashed", job_id)
        message = "Something went wrong while sending. What was sent is in the history."
    finally:
        status = "stopped" if stop.is_set() else ("failed" if message and sent == 0 and failed else "done")
        if not message:
            message = f"Finished: {sent} sent" + (f", {failed} failed." if failed else ".")
        _save(job_id, status=status, sent=sent, failed=failed, left=len(plan["todo"]) - sent, message=message,
              finished_at=now(), event=message)
        _stop_flags.pop(job_id, None)
        try:  # record addresses that were refused, and take them off the list
            with session_scope() as db:
                lists.check_bad_emails(db, db.get(User, user_id))
        except Exception:
            log.exception("checking failed addresses after job %s", job_id)


def _log(user_id, job_id, row, status, detail):
    with session_scope() as db:
        db.add(SendLog(user_id=user_id, job_id=job_id, status=status, detail=detail[:300], **row))


def recover_after_restart():
    """Jobs that were running when the server stopped cannot continue: mark them stopped.
    Sending the same campaign again continues where it stopped."""
    with session_scope() as db:
        db.execute(update(SendJob).where(SendJob.status == "running").values(
            status="stopped", finished_at=now(),
            message="Stopped because the server restarted. Send the same campaign again to continue."))


def bounce_loop(interval=1200):
    """Every 20 minutes, check bounces for users who allowed it and sent something in the last 30 days."""
    def loop():
        while True:
            time.sleep(interval)
            try:
                with session_scope() as db:
                    since = now() - timedelta(days=30)
                    ids = set(db.scalars(select(SendLog.user_id).where(SendLog.at >= since, SendLog.status == "sent")))
                    users = [u for u in db.scalars(select(User).where(User.id.in_(ids), User.status == "active"))
                             if lists.can_check_bounces(u)]
                for u in users:
                    try:
                        with session_scope() as db:
                            user = db.get(User, u.id)
                            lists.check_bad_emails(db, user, mailbox.make_client(user))
                    except AuthError:
                        pass  # their Gmail connection ended; they see it on the Settings page
                    except Exception:
                        log.exception("bounce check for user %s", u.id)
            except Exception:
                log.exception("bounce loop")
    threading.Thread(target=loop, daemon=True, name="bounce-loop").start()
