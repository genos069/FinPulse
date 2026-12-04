"""FinPulse extraction service for Render (one Web Service).

* Starts the EXISTING MongoDB job worker (worker.job_worker.JobWorker) in a background thread. This is how the
  Spring Boot backend and this service talk to each other: Spring Boot writes jobs + GridFS files to MongoDB,
  the worker claims them, runs TransactionPipeline and writes transactions back. No HTTP between them.
* Adds a small HTTP surface so Render has something to health-check and so you can test the pipeline directly:
    GET  /            service info
    GET  /health      liveness (always 200 while the process is up) + worker status
    POST /extract     multipart upload (field name "file": PDF/PNG/JPG) -> extracted transactions as JSON
"""
from __future__ import annotations

import logging
import os
import threading

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

import extraction_service as svc

logger = logging.getLogger("finpulse.app")
STATUS = {"worker": "not_started", "detail": None}
_stop = threading.Event()


def _run_worker() -> None:
    from worker.config import ConfigError, WorkerConfig
    from worker.job_worker import JobWorker
    from worker.logging_utils import configure_logging
    from worker.main import _connect_with_retry
    from worker.mongo_client import ensure_indexes, get_database
    try:
        config = WorkerConfig.from_env()
    except ConfigError as exc:
        STATUS.update(worker="disabled", detail=f"configuration error: {exc}")
        logger.error("worker disabled: %s", exc)
        return
    configure_logging(config.log_level)
    try:
        STATUS.update(worker="connecting", detail=None)
        client = _connect_with_retry(config, _stop)
        if client is None:
            return
        db = get_database(client, config)
        if config.ensure_indexes:
            ensure_indexes(db)
        STATUS.update(worker="running", detail=None)
        JobWorker(config, db).run(_stop)
        client.close()
        STATUS.update(worker="stopped")
    except Exception as exc:                                   # never take the web process down
        STATUS.update(worker="crashed", detail=type(exc).__name__)
        logger.exception("worker crashed")


async def lifespan(_app: FastAPI):
    if os.getenv("RUN_WORKER", "true").strip().lower() in {"1", "true", "yes", "on"}:
        threading.Thread(target=_run_worker, name="finpulse-job-worker", daemon=True).start()
    else:
        STATUS.update(worker="disabled", detail="RUN_WORKER=false")
    yield
    _stop.set()


app = FastAPI(title="FinPulse Extraction Service", version="1.0.0", lifespan=lifespan)


@app.get("/")
def root():
    return {"service": "finpulse-extraction", "endpoints": ["GET /health", "POST /extract", "GET /docs"]}


@app.get("/health")
def health():
    return {"status": "ok", "worker": STATUS["worker"], "worker_detail": STATUS["detail"]}


@app.post("/extract")
async def extract(file: UploadFile = File(...)):
    data = await file.read(svc.MAX_FILE_BYTES + 1)
    try:
        return await run_in_threadpool(svc.extract_from_bytes, data, file.filename or "")
    except svc.ExtractionInputError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc))
    except Exception:
        logger.exception("extraction failed")
        return JSONResponse(status_code=500, content={"detail": "Extraction failed on the server"})

