from __future__ import annotations

import uuid
from pathlib import Path
import os
import threading
import datetime as dt
import traceback
from typing import Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile, Header, Request
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from . import db
from .db import CERT_DIR
from .fiscalization_client import (
    DEFAULT_PROD_SERVICE,
    DEFAULT_PROD_WSDL,
    DEFAULT_TEST_SERVICE,
    DEFAULT_TEST_WSDL,
    fetch_invoices,
    parse_xml_upload_to_exports,
    test_certificate,
)
from .security import decrypt_text, encrypt_bytes, encrypt_text

BASE_DIR = Path(__file__).resolve().parents[1]
STATIC_DIR = BASE_DIR / "app" / "static"
EXPORT_DIR = Path(os.getenv("EXPORT_DIR", str(Path(os.getenv("DATA_DIR", str(BASE_DIR / "data"))) / "exports"))).resolve()

app = FastAPI(title="Qenani SelfCare Invoice Manager", version="6.3-railway-fast-report-only")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

JOBS: dict[str, dict] = {}
JOBS_LOCK = threading.Lock()
JOB_WORKERS = int(os.getenv("JOB_WORKERS", "1"))
JOB_SEMAPHORE = threading.Semaphore(max(1, JOB_WORKERS))


def _bearer_token(authorization: Optional[str]) -> str:
    if not authorization:
        return ""
    parts = authorization.strip().split(" ", 1)
    if len(parts) == 2 and parts[0].lower() == "bearer":
        return parts[1].strip()
    return authorization.strip()


def current_user(request: Request, authorization: Optional[str] = Header(default=None)) -> dict:
    token = _bearer_token(authorization) or request.query_params.get("token") or ""
    user = db.get_user_by_session(token)
    if not user:
        raise HTTPException(status_code=401, detail="Duhet login me username dhe password.")
    return user


def form_bool(value) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in {"1", "true", "yes", "on", "po"}


def form_int(value, default=0) -> int:
    try:
        return int(value)
    except Exception:
        return default


@app.on_event("startup")
def startup() -> None:
    try:
        db.init_db()
        EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    except Exception as exc:
        print(f"STARTUP_WARNING: {exc}", flush=True)


@app.get("/", response_class=HTMLResponse)
def home() -> str:
    return (STATIC_DIR / "index.html").read_text(encoding="utf-8")


@app.get("/favicon.ico")
def favicon_ico():
    # SVG favicon works in modern browsers; this alias prevents 404 in older browser requests.
    return FileResponse(str(STATIC_DIR / "favicon.svg"), media_type="image/svg+xml")


@app.get("/api/health")
def health() -> dict:
    try:
        db.DATA_DIR.mkdir(parents=True, exist_ok=True)
        db.CERT_DIR.mkdir(parents=True, exist_ok=True)
        EXPORT_DIR.mkdir(parents=True, exist_ok=True)
        db_status = "ok"
    except Exception as exc:
        db_status = f"warning: {exc}"
    return {
        "ok": True,
        "service": "qenani-fiscal-accounting-hub-v6-3-railway-fast-report-only",
        "storage": str(db.DATA_DIR),
        "exports": str(EXPORT_DIR),
        "db_status": db_status,
    }


@app.post("/api/auth/login")
def auth_login(username: str = Form(...), password: str = Form(...)) -> dict:
    db.init_db()
    result = db.login_user(username, password)
    if not result:
        raise HTTPException(status_code=401, detail="Username ose password i gabuar.")
    return {"ok": True, **result}


@app.get("/api/auth/me")
def auth_me(request: Request, authorization: Optional[str] = Header(default=None)) -> dict:
    return {"ok": True, "user": current_user(request, authorization)}


@app.post("/api/auth/logout")
def auth_logout(request: Request, authorization: Optional[str] = Header(default=None)) -> dict:
    token = _bearer_token(authorization) or request.query_params.get("token") or ""
    db.logout_session(token)
    return {"ok": True}


@app.get("/api/users")
def api_list_users(request: Request, authorization: Optional[str] = Header(default=None)) -> list[dict]:
    current_user(request, authorization)
    return db.list_users()


@app.post("/api/users")
def api_save_user(
    request: Request,
    authorization: Optional[str] = Header(default=None),
    username: str = Form(...),
    password: str = Form(...),
    display_name: str = Form(""),
):
    current_user(request, authorization)
    try:
        user_id = db.create_or_update_user(username=username, password=password, display_name=display_name, role="admin")
        return {"ok": True, "id": user_id}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/defaults")
def defaults(request: Request, authorization: Optional[str] = Header(default=None)) -> dict:
    current_user(request, authorization)
    return {
        "test": {"wsdl_url": DEFAULT_TEST_WSDL, "service_url": DEFAULT_TEST_SERVICE},
        "prod": {"wsdl_url": DEFAULT_PROD_WSDL, "service_url": DEFAULT_PROD_SERVICE},
    }


@app.get("/api/profiles")
def api_list_profiles(request: Request, authorization: Optional[str] = Header(default=None)) -> list[dict]:
    user = current_user(request, authorization)
    return db.list_profiles(int(user["id"]))


@app.post("/api/profiles")
async def api_create_profile(
    request: Request,
    authorization: Optional[str] = Header(default=None),
    company_name: str = Form(...),
    nipt: str = Form(...),
    environment: str = Form("test"),
    wsdl_url: str = Form(""),
    service_url: str = Form(""),
    operator_code: str = Form(""),
    business_unit_code: str = Form(""),
    software_code: str = Form(""),
    password: str = Form(""),
    save_password: bool = Form(False),
    certificate: UploadFile = File(...),
):
    user = current_user(request, authorization)
    if not certificate.filename.lower().endswith((".p12", ".pfx")):
        raise HTTPException(status_code=400, detail="Ngarko vetem certifikate .p12 ose .pfx")
    environment = environment if environment in {"test", "prod"} else "test"
    if not wsdl_url:
        wsdl_url = DEFAULT_TEST_WSDL if environment == "test" else DEFAULT_PROD_WSDL
    if not service_url:
        service_url = DEFAULT_TEST_SERVICE if environment == "test" else DEFAULT_PROD_SERVICE

    cert_raw = await certificate.read()
    if not cert_raw:
        raise HTTPException(status_code=400, detail="Certifikata eshte bosh")

    CERT_DIR.mkdir(parents=True, exist_ok=True)
    encrypted = encrypt_bytes(cert_raw)
    safe_name = f"{uuid.uuid4().hex}_{certificate.filename}"
    cert_path = CERT_DIR / safe_name
    cert_path.write_bytes(encrypted)

    encrypted_password = encrypt_text(password) if save_password and password else None

    profile_id = db.create_profile(
        {
            "company_name": company_name.strip(),
            "nipt": nipt.strip().upper(),
            "environment": environment,
            "wsdl_url": wsdl_url.strip(),
            "service_url": service_url.strip(),
            "operator_code": operator_code.strip(),
            "business_unit_code": business_unit_code.strip(),
            "software_code": software_code.strip(),
            "certificate_filename": certificate.filename,
            "certificate_path": str(cert_path),
            "password_encrypted": encrypted_password,
        },
        user_id=int(user["id"]),
    )
    return {"ok": True, "id": profile_id}


@app.delete("/api/profiles/{profile_id}")
def api_delete_profile(profile_id: int, request: Request, authorization: Optional[str] = Header(default=None)):
    user = current_user(request, authorization)
    if not db.delete_profile(profile_id, int(user["id"])):
        raise HTTPException(status_code=404, detail="Profili nuk u gjet")
    return {"ok": True}


@app.post("/api/profiles/{profile_id}/test-cert")
def api_test_cert(profile_id: int, request: Request, authorization: Optional[str] = Header(default=None), password: str = Form("")):
    user = current_user(request, authorization)
    profile = db.get_profile(profile_id, int(user["id"]))
    if not profile:
        raise HTTPException(status_code=404, detail="Profili nuk u gjet")
    if not password:
        password = decrypt_text(profile.get("password_encrypted")) or ""
    if not password:
        raise HTTPException(status_code=400, detail="Vendos password-in e certifikates")
    try:
        return test_certificate(profile["certificate_path"], password)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/profiles/{profile_id}/download-invoices")
def api_download_invoices(
    profile_id: int,
    request: Request,
    authorization: Optional[str] = Header(default=None),
    date_from: str = Form(...),
    date_to: str = Form(...),
    direction: str = Form("ALL"),
    password: str = Form(""),
    dry_run: str = Form("false"),
    fetch_details: str = Form("false"),
    max_details: str = Form("0"),
    max_pages: str = Form("0"),
):
    user = current_user(request, authorization)
    profile = db.get_profile(profile_id, int(user["id"]))
    if not profile:
        raise HTTPException(status_code=404, detail="Profili nuk u gjet")
    if not password:
        password = decrypt_text(profile.get("password_encrypted")) or ""
    if not password:
        raise HTTPException(status_code=400, detail="Vendos password-in e certifikates")
    direction = direction.upper()
    if direction not in {"SALES", "PURCHASES", "ALL"}:
        direction = "ALL"
    return _start_download_job(
        user_id=int(user["id"]),
        profile_id=int(profile_id),
        profile=profile,
        password=password,
        date_from=date_from,
        date_to=date_to,
        direction=direction,
        dry_run=form_bool(dry_run),
        fetch_details=form_bool(fetch_details),
        max_details=form_int(max_details, 0),
        max_pages=form_int(max_pages, 0),
    )



def _strip_heavy_rows(obj):
    """Remove raw row arrays before returning job JSON to the browser."""
    if isinstance(obj, dict):
        obj.pop("summary_rows", None)
        obj.pop("item_detail_rows", None)
        for v in list(obj.values()):
            _strip_heavy_rows(v)
    elif isinstance(obj, list):
        for v in obj:
            _strip_heavy_rows(v)
    return obj


def _store_fetch_result(user_id: int, profile_id: int, batch_id: int, result: dict, fallback_direction: str) -> tuple[int, int]:
    """Persist parsed fiscal rows as Invoices/Bills inside the V6 ledger."""
    saved = 0
    item_rows = 0
    if not isinstance(result, dict):
        return 0, 0
    if isinstance(result.get("results"), list):
        for child in result["results"]:
            s, i = _store_fetch_result(user_id, profile_id, batch_id, child, child.get("direction") or fallback_direction)
            saved += s; item_rows += i
        return saved, item_rows
    rows = result.get("summary_rows") or []
    if rows:
        saved += db.upsert_invoice_rows(user_id, profile_id, batch_id, result.get("direction") or fallback_direction, rows)
    item_rows += int(result.get("item_rows") or len(result.get("item_detail_rows") or []) or 0)
    return saved, item_rows


def _set_job(job_id: str, **values) -> None:
    with JOBS_LOCK:
        job = JOBS.setdefault(job_id, {})
        job.update(values)
        job["updated_at"] = dt.datetime.utcnow().isoformat() + "Z"


def _start_download_job(*, user_id: int, profile_id: int, profile: dict, password: str, date_from: str, date_to: str, direction: str, dry_run: bool, fetch_details: bool, max_details: int, max_pages: int) -> dict:
    """Start a background import and return immediately.

    V6.1: every SelfCare import uses background jobs so Railway/browser request
    timeouts never break reporting. One worker by default avoids multiple massive
    imports overloading Tatimet or the Railway container.
    """
    job_id = uuid.uuid4().hex
    with JOBS_LOCK:
        JOBS[job_id] = {
            "job_id": job_id,
            "user_id": int(user_id),
            "status": "queued",
            "stage": "Në radhë – punon në background, pa timeout të browserit",
            "progress": 0,
            "created_at": dt.datetime.utcnow().isoformat() + "Z",
            "updated_at": dt.datetime.utcnow().isoformat() + "Z",
        }
    t = threading.Thread(
        target=_run_download_job,
        kwargs={
            "job_id": job_id,
            "user_id": int(user_id),
            "profile_id": int(profile_id),
            "profile": profile,
            "password": password,
            "date_from": date_from,
            "date_to": date_to,
            "direction": direction,
            "dry_run": dry_run,
            "fetch_details": fetch_details,
            "max_details": max_details,
            "max_pages": max_pages,
        },
        daemon=True,
    )
    t.start()
    return {
        "ok": True,
        "async": True,
        "job_id": job_id,
        "status": "queued",
        "message": "Raporti nisi në background. Kërkesa HTTP mbyllet menjëherë; kështu shmangim 'Përgjigje jo JSON' dhe timeout në Railway/browser.",
    }


def _run_download_job(job_id: str, *, user_id: int, profile_id: int, profile: dict, password: str, date_from: str, date_to: str, direction: str, dry_run: bool, fetch_details: bool, max_details: int, max_pages: int) -> None:
    acquired = JOB_SEMAPHORE.acquire(blocking=True)
    try:
        _set_job(job_id, status="running", stage="Duke marrë XML nga Tatimet", progress=5, workers=JOB_WORKERS)

        def _progress(ev: dict) -> None:
            phase = ev.get("phase")
            direction_now = ev.get("direction") or direction
            if phase == "xml_pages":
                page = int(ev.get("page") or 0)
                rows_total = int(ev.get("rows_total") or 0)
                # Nuk premtojmë % të saktë sepse DPT nuk tregon gjithmonë sa faqe ka.
                progress = min(88, 8 + page)
                _set_job(
                    job_id,
                    status="running",
                    stage=f"{direction_now}: faqe XML {page} · {rows_total} fatura deri tani",
                    progress=progress,
                    pages_done=ev.get("pages_done"),
                    rows_so_far=rows_total,
                )
            elif phase == "fic_details":
                checked = int(ev.get("details_checked") or 0)
                total = int(ev.get("details_total") or 0)
                pct = int((checked / total) * 10) if total else 0
                partial_exports = ev.get("partial_exports")
                partial_result = None
                if partial_exports:
                    partial_result = {
                        "ok": True,
                        "partial": True,
                        "direction": direction_now,
                        "rows": ev.get("details_total") or total,
                        "item_rows": ev.get("item_rows_total") or 0,
                        "exports": partial_exports,
                        "message": f"Excel i pjesshëm me artikuj: {checked}/{total} FIC",
                    }
                values = dict(
                    status="running",
                    stage=f"{direction_now}: detaje FIC {checked}/{total} · artikuj {ev.get('item_rows_total') or 0}",
                    progress=min(96, 88 + pct),
                    details_checked=checked,
                    details_total=total,
                    item_rows_so_far=ev.get("item_rows_total"),
                    fic_workers=ev.get("fic_workers"),
                )
                if partial_result:
                    values["partial_result"] = partial_result
                _set_job(job_id, **values)

        result = fetch_invoices(
            profile=profile,
            password=password,
            date_from=date_from,
            date_to=date_to,
            direction=direction,
            dry_run=dry_run,
            fetch_details=fetch_details,
            max_details=max_details,
            max_pages=max_pages,
            include_rows=False,
            progress_cb=_progress,
        )
        # V6.3: report-only. Nuk ruajmë më Invoices/Bills dhe as historik importesh, sepse
        # kjo e ngadalëson Railway-n për 1,000+ fatura dhe ti kërkon raportin final.
        _set_job(job_id, status="running", stage="Duke përgatitur link-et e raportit", progress=98)
        clean = _strip_heavy_rows(result)
        clean["report_only"] = True
        clean["ledger_saved"] = 0
        clean["timeout_safe"] = True
        _set_job(job_id, status="done", stage="Mbaroi", progress=100, result=clean)
    except Exception as exc:
        _set_job(job_id, status="error", stage="Gabim", progress=100, error=str(exc), traceback=traceback.format_exc()[-4000:])
    finally:
        if acquired:
            JOB_SEMAPHORE.release()

@app.post("/api/profiles/{profile_id}/download-invoices-job")
def api_download_invoices_job(
    profile_id: int,
    request: Request,
    authorization: Optional[str] = Header(default=None),
    date_from: str = Form(...),
    date_to: str = Form(...),
    direction: str = Form("ALL"),
    password: str = Form(""),
    dry_run: str = Form("false"),
    fetch_details: str = Form("false"),
    max_details: str = Form("0"),
    max_pages: str = Form("0"),
):
    user = current_user(request, authorization)
    profile = db.get_profile(profile_id, int(user["id"]))
    if not profile:
        raise HTTPException(status_code=404, detail="Profili nuk u gjet")
    if not password:
        password = decrypt_text(profile.get("password_encrypted")) or ""
    if not password:
        raise HTTPException(status_code=400, detail="Vendos password-in e certifikates")
    direction = direction.upper()
    if direction not in {"SALES", "PURCHASES", "ALL"}:
        direction = "ALL"
    return _start_download_job(
        user_id=int(user["id"]),
        profile_id=int(profile_id),
        profile=profile,
        password=password,
        date_from=date_from,
        date_to=date_to,
        direction=direction,
        dry_run=form_bool(dry_run),
        fetch_details=form_bool(fetch_details),
        max_details=form_int(max_details, 0),
        max_pages=form_int(max_pages, 0),
    )

@app.get("/api/jobs/{job_id}")
def api_job_status(job_id: str, request: Request, authorization: Optional[str] = Header(default=None)) -> dict:
    user = current_user(request, authorization)
    with JOBS_LOCK:
        job = dict(JOBS.get(job_id) or {})
    if not job:
        raise HTTPException(status_code=404, detail="Job nuk u gjet ose serveri është rifilluar.")
    if int(job.get("user_id", -1)) != int(user["id"]):
        raise HTTPException(status_code=403, detail="Ky job nuk i përket këtij user-i.")
    return job


@app.post("/api/parse-xml")
async def api_parse_xml(
    request: Request,
    authorization: Optional[str] = Header(default=None),
    direction: str = Form("PURCHASES"),
    profile_id: int = Form(0),
    file: UploadFile = File(...),
):
    user = current_user(request, authorization)
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="File është bosh.")
    try:
        result = parse_xml_upload_to_exports(raw, file.filename or "uploaded.xml", direction=direction, include_rows=True)
        saved = 0
        if profile_id:
            profile = db.get_profile(profile_id, int(user["id"]))
            if not profile:
                raise HTTPException(status_code=404, detail="Profili nuk u gjet")
            batch_id = db.create_import_batch(int(user["id"]), int(profile_id), direction.upper(), source="xml_upload")
            saved, item_rows = _store_fetch_result(int(user["id"]), int(profile_id), batch_id, result, direction.upper())
            db.finish_import_batch(batch_id, status="done", rows_count=saved, item_rows_count=item_rows, exports=result.get("exports") or {}, message=result.get("message", ""))
            result["ledger_saved"] = saved
            result["import_batch_id"] = batch_id
        return _strip_heavy_rows(result)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/dashboard")
def api_dashboard(request: Request, authorization: Optional[str] = Header(default=None), profile_id: int = 0) -> dict:
    user = current_user(request, authorization)
    return {"ok": True, **db.dashboard_summary(int(user["id"]), profile_id or None)}


@app.get("/api/invoices")
def api_invoices(
    request: Request,
    authorization: Optional[str] = Header(default=None),
    profile_id: int = 0,
    direction: str = "",
    q: str = "",
    limit: int = 200,
    offset: int = 0,
) -> dict:
    user = current_user(request, authorization)
    rows = db.list_invoices(int(user["id"]), profile_id or None, direction=direction, q=q, limit=limit, offset=offset)
    return {"ok": True, "rows": rows, "count": len(rows)}


@app.get("/api/invoices/{invoice_id}")
def api_invoice_detail(invoice_id: int, request: Request, authorization: Optional[str] = Header(default=None)) -> dict:
    user = current_user(request, authorization)
    inv = db.get_invoice(invoice_id, int(user["id"]))
    if not inv:
        raise HTTPException(status_code=404, detail="Fatura nuk u gjet")
    return {"ok": True, "invoice": inv}


@app.get("/api/imports")
def api_imports(request: Request, authorization: Optional[str] = Header(default=None), profile_id: int = 0, limit: int = 30) -> dict:
    user = current_user(request, authorization)
    return {"ok": True, "rows": db.list_import_batches(int(user["id"]), profile_id or None, limit=limit)}


@app.get("/api/export")
def api_export(path: str, request: Request, authorization: Optional[str] = Header(default=None)):
    current_user(request, authorization)
    p = Path(path)
    try:
        p = p.resolve()
        allowed = EXPORT_DIR.resolve()
        if allowed not in p.parents and p != allowed:
            raise ValueError("Path jashte exports")
    except Exception:
        raise HTTPException(status_code=400, detail="Path i pavlefshem")
    if not p.exists():
        raise HTTPException(status_code=404, detail="File nuk u gjet")
    return FileResponse(str(p), filename=p.name)
