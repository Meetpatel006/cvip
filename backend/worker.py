from __future__ import annotations

from pathlib import Path

from tasks.segment import process_frames
from tasks.segment_engine import initialize_engine
from tasks.video import extract_frames, stitch_mp4, stitch_transparent_webm


def process_video_job(
    job_id: str,
    input_path: str,
    prompt: str,
    input_bytes: bytes | None = None,
    input_ext: str = ".mp4",
    mode: str = "transparent",
    bg_color: str = "#00FF00",
    bg_image_path: str | None = None,
    fps: int = 24,
    threshold: float = 0.5,
) -> dict[str, str | int]:
    base_dir = Path("/data/jobs") / job_id
    frames_dir = base_dir / "frames"
    masked_frames_dir = base_dir / "masked_frames"
    artifacts_dir = base_dir / "artifacts"

    frames_dir.mkdir(parents=True, exist_ok=True)
    masked_frames_dir.mkdir(parents=True, exist_ok=True)
    artifacts_dir.mkdir(parents=True, exist_ok=True)

    resolved_input_path = Path(input_path)
    if not resolved_input_path.exists():
        if input_bytes is None:
            raise RuntimeError(f"Input video path not found and no bytes provided: {input_path}")

        if not input_ext.startswith("."):
            input_ext = f".{input_ext}"

        resolved_input_path = base_dir / f"input{input_ext}"
        resolved_input_path.write_bytes(input_bytes)

    if not resolved_input_path.exists():
        bytes_len = len(input_bytes) if input_bytes is not None else 0
        raise RuntimeError(
            f"Input video is still missing before ffmpeg: {resolved_input_path}; "
            f"input_bytes_len={bytes_len}; base_dir_exists={base_dir.exists()}"
        )

    input_size = resolved_input_path.stat().st_size
    if input_size <= 0:
        raise RuntimeError(
            f"Input video is empty before ffmpeg: {resolved_input_path}; size={input_size}"
        )

    initialize_engine()

    frame_count = extract_frames(str(resolved_input_path), str(frames_dir), fps=fps, max_seconds=30)
    if frame_count == 0:
        raise RuntimeError("No frames extracted from input video")

    processed_count = process_frames(
        frames_dir=str(frames_dir),
        output_dir=str(masked_frames_dir),
        prompt=prompt,
        mode=mode,
        bg_color=bg_color,
        bg_image_path=bg_image_path,
        threshold=threshold,
    )

    if mode == "transparent":
        output_path = artifacts_dir / "output.webm"
        stitch_transparent_webm(str(masked_frames_dir), str(output_path), fps=fps)
        mime_type = "video/webm"
    else:
        output_path = artifacts_dir / "output.mp4"
        stitch_mp4(str(masked_frames_dir), str(output_path), fps=fps)
        mime_type = "video/mp4"

    return {
        "job_id": job_id,
        "status": "completed",
        "output_path": str(output_path),
        "output_name": output_path.name,
        "mime_type": mime_type,
        "mode": mode,
        "frames_total": processed_count,
    }
