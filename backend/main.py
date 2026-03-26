from __future__ import annotations

import asyncio
import json
import os
import tempfile
from pathlib import Path
from uuid import uuid4

import modal
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from tasks.segment_engine import scan_objects
from tasks.video import probe_duration_seconds

APP_NAME = os.getenv("MODAL_APP_NAME", "sam3-bg-remover")
MAX_VIDEO_SECONDS = 30.0
ALLOWED_VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".avi"}
ALLOWED_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
ALLOWED_FRAME_EXTS = ALLOWED_IMAGE_EXTS

_default_data_dir = "/data/jobs" if Path("/data").exists() else "./data/jobs"
DATA_ROOT = Path(os.getenv("BG_REMOVER_DATA_DIR", _default_data_dir))
JOB_STORE = modal.Dict.from_name("sam3-bg-remover-jobs", create_if_missing=True)
DATA_VOLUME = modal.Volume.from_name("sam3-bg-remover-data", create_if_missing=True)

app = FastAPI(title="SAM3 Video Background Removal API", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

_jobs_lock = asyncio.Lock()


def _job_dir(job_id: str) -> Path:
    return DATA_ROOT / job_id


def _meta_path(job_id: str) -> Path:
    return _job_dir(job_id) / "meta.json"


def _write_meta(job_id: str, data: dict) -> None:
    JOB_STORE[job_id] = data
    path = _meta_path(job_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _read_meta(job_id: str) -> dict | None:
    if job_id in JOB_STORE:
        return JOB_STORE[job_id]

    path = _meta_path(job_id)
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    JOB_STORE[job_id] = data
    return data


async def _save_upload_file(upload: UploadFile, output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("wb") as f:
        while True:
            chunk = await upload.read(1024 * 1024)
            if not chunk:
                break
            f.write(chunk)


def _validate_video_extension(filename: str | None) -> str:
    ext = Path(filename or "").suffix.lower()
    if ext not in ALLOWED_VIDEO_EXTS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported video extension. Allowed: {', '.join(sorted(ALLOWED_VIDEO_EXTS))}",
        )
    return ext


def _validate_image_extension(filename: str | None) -> str:
    ext = Path(filename or "").suffix.lower()
    if ext not in ALLOWED_IMAGE_EXTS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported image extension. Allowed: {', '.join(sorted(ALLOWED_IMAGE_EXTS))}",
        )
    return ext


def _parse_object_labels(raw: str) -> list[str]:
    labels: list[str] = []
    for chunk in raw.split(","):
        clean = chunk.strip().lower()
        if clean and clean not in labels:
            labels.append(clean)
    return labels


def _refresh_status(meta: dict) -> dict:
    if meta.get("status") in {"completed", "failed"}:
        return meta

    call_id = meta.get("call_id")
    if not call_id:
        meta["status"] = "failed"
        meta["error"] = "Missing modal call id"
        _write_meta(meta["job_id"], meta)
        return meta

    call = modal.FunctionCall.from_id(call_id)
    try:
        result = call.get(timeout=0)
        meta["status"] = "completed"
        meta["result"] = result
        _write_meta(meta["job_id"], meta)
        return meta
    except TimeoutError:
        meta["status"] = "processing"
        return meta
    except Exception as exc:
        meta["status"] = "failed"
        meta["error"] = str(exc)
        _write_meta(meta["job_id"], meta)
        return meta


@app.on_event("startup")
async def startup_event() -> None:
    DATA_ROOT.mkdir(parents=True, exist_ok=True)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/live/frame")
async def process_live_frame(
    frame: UploadFile = File(...),
    objects: str = Form("person"),
    threshold: float = Form(0.5),
) -> dict:
    labels = _parse_object_labels(objects)
    if not labels:
        raise HTTPException(status_code=400, detail="At least one object label is required")

    if threshold <= 0 or threshold >= 1:
        raise HTTPException(status_code=400, detail="threshold must be in range (0, 1)")

    ext = Path(frame.filename or "frame.jpg").suffix.lower()
    if ext not in ALLOWED_FRAME_EXTS:
        ext = ".jpg"

    with tempfile.TemporaryDirectory(prefix="live_frame_") as temp_dir:
        frame_path = Path(temp_dir) / f"frame{ext}"
        await _save_upload_file(frame, frame_path)

        if not frame_path.exists() or frame_path.stat().st_size == 0:
            raise HTTPException(status_code=400, detail="Uploaded frame is empty")

        try:
            full_data = await asyncio.to_thread(scan_objects, str(frame_path), labels, threshold)
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Live frame inference failed: {exc}") from exc

    inventory: dict[str, int] = {}
    for label, data in full_data.items():
        inventory[label] = int(data.get("count", 0))

    return {
        "status": "completed",
        "inventory": inventory,
        "full_data": full_data,
    }


@app.post("/process")
async def process_video(
    file: UploadFile = File(...),
    prompt: str = Form(...),
    mode: str = Form("transparent"),
    bg_color: str = Form("#00FF00"),
    fps: int = Form(24),
    threshold: float = Form(0.5),
    bg_image: UploadFile | None = File(None),
) -> dict:
    clean_prompt = prompt.strip()
    if not clean_prompt:
        raise HTTPException(status_code=400, detail="Prompt cannot be empty")

    clean_mode = mode.strip().lower()
    if clean_mode not in {"transparent", "solid", "image"}:
        raise HTTPException(status_code=400, detail="mode must be one of: transparent, solid, image")

    if fps < 8 or fps > 30:
        raise HTTPException(status_code=400, detail="fps must be between 8 and 30")

    if threshold <= 0 or threshold >= 1:
        raise HTTPException(status_code=400, detail="threshold must be in range (0, 1)")

    job_id = uuid4().hex
    job_dir = _job_dir(job_id)

    ext = _validate_video_extension(file.filename)
    input_path = job_dir / f"input{ext}"
    await _save_upload_file(file, input_path)

    try:
        duration = probe_duration_seconds(str(input_path))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Unable to read input video: {exc}") from exc

    if duration > MAX_VIDEO_SECONDS:
        raise HTTPException(status_code=400, detail=f"Video too long. Max supported length is {MAX_VIDEO_SECONDS:.0f}s")

    bg_image_path: str | None = None
    if clean_mode == "image":
        if bg_image is None:
            raise HTTPException(status_code=400, detail="bg_image is required when mode=image")
        bg_ext = _validate_image_extension(bg_image.filename)
        bg_path = job_dir / f"background{bg_ext}"
        await _save_upload_file(bg_image, bg_path)
        bg_image_path = str(bg_path)

    # Persist uploaded assets to the shared Modal volume before worker pickup.
    DATA_VOLUME.commit()

    meta = {
        "job_id": job_id,
        "status": "queued",
        "prompt": clean_prompt,
        "mode": clean_mode,
        "fps": fps,
        "threshold": threshold,
        "input_path": str(input_path),
    }
    if bg_image_path:
        meta["bg_image_path"] = bg_image_path

    async with _jobs_lock:
        _write_meta(job_id, meta)

    try:
        fn = modal.Function.from_name(APP_NAME, "process_video_job")
        input_bytes = input_path.read_bytes()
        call = fn.spawn(
            job_id=job_id,
            input_path=str(input_path),
            input_bytes=input_bytes,
            input_ext=ext,
            prompt=clean_prompt,
            mode=clean_mode,
            bg_color=bg_color,
            bg_image_path=bg_image_path,
            fps=fps,
            threshold=threshold,
        )
    except Exception as exc:
        meta["status"] = "failed"
        meta["error"] = f"Failed to submit modal job: {exc}"
        _write_meta(job_id, meta)
        raise HTTPException(status_code=500, detail="Failed to submit processing job") from exc

    meta["status"] = "processing"
    meta["call_id"] = call.object_id

    async with _jobs_lock:
        _write_meta(job_id, meta)

    return {"job_id": job_id, "status": "processing"}


@app.get("/status/{job_id}")
def get_status(job_id: str) -> dict:
    meta = _read_meta(job_id)
    if not meta:
        raise HTTPException(status_code=404, detail="Job not found")

    refreshed = _refresh_status(meta)
    response = {
        "job_id": job_id,
        "status": refreshed.get("status", "unknown"),
        "prompt": refreshed.get("prompt"),
        "mode": refreshed.get("mode"),
    }

    if refreshed.get("status") == "completed":
        result = refreshed.get("result", {})
        response["result"] = {
            "frames_total": result.get("frames_total"),
            "mime_type": result.get("mime_type"),
            "download_url": f"/download/{job_id}",
        }
    if refreshed.get("status") == "failed":
        response["error"] = refreshed.get("error", "Unknown error")

    return response


@app.get("/download/{job_id}")
def download_result(job_id: str) -> FileResponse:
    meta = _read_meta(job_id)
    if not meta:
        raise HTTPException(status_code=404, detail="Job not found")

    DATA_VOLUME.reload()

    refreshed = _refresh_status(meta)
    if refreshed.get("status") != "completed":
        raise HTTPException(status_code=409, detail="Job is not completed yet")

    result = refreshed.get("result", {})
    output_path = result.get("output_path")
    if not output_path:
        raise HTTPException(status_code=500, detail="Missing output path")

    path = Path(output_path)
    if not path.exists():
        raise HTTPException(status_code=404, detail="Output file not found")

    filename = result.get("output_name", path.name)
    media_type = result.get("mime_type", "application/octet-stream")
    return FileResponse(path=str(path), filename=filename, media_type=media_type)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=False)
