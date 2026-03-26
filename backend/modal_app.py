from __future__ import annotations

import os

import modal

app = modal.App("sam3-bg-remover")

image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("git", "ffmpeg", "libgl1", "libglib2.0-0")
    .pip_install_from_requirements("requirements.txt")
    .add_local_dir(".", remote_path="/root/backend")
)

data_volume = modal.Volume.from_name("sam3-bg-remover-data", create_if_missing=True)


@app.function(
    image=image,
    gpu="L4",
    volumes={"/data": data_volume},
    secrets=[modal.Secret.from_dotenv()],
    timeout=60 * 30,
    container_idle_timeout=300,
)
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
) -> dict:
    import sys

    if "/root/backend" not in sys.path:
        sys.path.insert(0, "/root/backend")

    os.environ.setdefault("SAM3_CHECKPOINT_PATH", "facebook/sam3")
    os.environ.setdefault("HF_HOME", "/data/hf")
    os.environ.setdefault("TRANSFORMERS_CACHE", "/data/hf")

    # Ensure worker sees latest uploaded files committed by API container.
    data_volume.reload()

    from worker import process_video_job as run_job

    result = run_job(
        job_id=job_id,
        input_path=input_path,
        input_bytes=input_bytes,
        input_ext=input_ext,
        prompt=prompt,
        mode=mode,
        bg_color=bg_color,
        bg_image_path=bg_image_path,
        fps=fps,
        threshold=threshold,
    )
    data_volume.commit()
    return result


@app.function(
    image=image,
    gpu="L4",
    volumes={"/data": data_volume},
    secrets=[modal.Secret.from_dotenv()],
    timeout=60 * 30,
    container_idle_timeout=300,
)
@modal.asgi_app()
def fastapi_app():
    import sys

    if "/root/backend" not in sys.path:
        sys.path.insert(0, "/root/backend")

    os.environ.setdefault("MODAL_APP_NAME", "sam3-bg-remover")
    os.environ.setdefault("SAM3_CHECKPOINT_PATH", "facebook/sam3")
    os.environ.setdefault("HF_HOME", "/data/hf")
    os.environ.setdefault("TRANSFORMERS_CACHE", "/data/hf")

    from main import app as web_app

    return web_app


@app.local_entrypoint()
def main() -> None:
    print("Use 'modal serve modal_app.py' for dev and 'modal deploy modal_app.py' for deployment.")
