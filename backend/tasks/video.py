from __future__ import annotations

import subprocess
from pathlib import Path


def _run(cmd: list[str]) -> str:
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"Command failed: {' '.join(cmd)}\n{proc.stderr.strip()}")
    return proc.stdout.strip()


def probe_duration_seconds(video_path: str) -> float:
    out = _run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            video_path,
        ]
    )
    try:
        return float(out)
    except ValueError as exc:
        raise RuntimeError(f"Unable to parse video duration from ffprobe output: {out}") from exc


def extract_frames(video_path: str, output_dir: str, fps: int = 24, max_seconds: int = 30) -> int:
    Path(output_dir).mkdir(parents=True, exist_ok=True)
    output_pattern = str(Path(output_dir) / "frame_%05d.png")

    _run(
        [
            "ffmpeg",
            "-y",
            "-i",
            video_path,
            "-t",
            str(max_seconds),
            "-vf",
            f"fps={fps}",
            output_pattern,
        ]
    )

    return len(list(Path(output_dir).glob("*.png")))


def stitch_transparent_webm(frames_dir: str, output_path: str, fps: int = 24) -> None:
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    input_pattern = str(Path(frames_dir) / "frame_%05d.png")

    _run(
        [
            "ffmpeg",
            "-y",
            "-framerate",
            str(fps),
            "-i",
            input_pattern,
            "-c:v",
            "libvpx-vp9",
            "-pix_fmt",
            "yuva420p",
            output_path,
        ]
    )


def stitch_mp4(frames_dir: str, output_path: str, fps: int = 24) -> None:
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    input_pattern = str(Path(frames_dir) / "frame_%05d.png")

    _run(
        [
            "ffmpeg",
            "-y",
            "-framerate",
            str(fps),
            "-i",
            input_pattern,
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            output_path,
        ]
    )
