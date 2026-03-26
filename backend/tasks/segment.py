from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from tasks.segment_engine import decode_mask_rle, scan_objects


_ENGINE_LOCK = threading.Lock()


def _hex_to_bgr(color_hex: str) -> tuple[int, int, int]:
    clean = color_hex.strip().lstrip("#")
    if len(clean) != 6:
        raise ValueError("bg_color must be a 6-char hex value like #00FFAA")

    red = int(clean[0:2], 16)
    green = int(clean[2:4], 16)
    blue = int(clean[4:6], 16)
    return blue, green, red


def _build_subject_mask(inventory: dict[str, Any], label: str) -> np.ndarray | None:
    label_data = inventory.get(label)
    if not label_data:
        return None

    mask_size = label_data.get("mask_size")
    if not mask_size or len(mask_size) != 2:
        return None

    height = int(mask_size[0])
    width = int(mask_size[1])
    masks = label_data.get("masks", [])
    if not masks:
        return None

    combined = np.zeros((height, width), dtype=np.uint8)
    for rle in masks:
        decoded = decode_mask_rle(rle, height=height, width=width)
        combined = np.maximum(combined, decoded)

    return combined


def _alpha_blend(fg_bgr: np.ndarray, alpha_mask: np.ndarray, bg_bgr: np.ndarray) -> np.ndarray:
    alpha = (alpha_mask.astype(np.float32) / 255.0)[:, :, None]
    out = fg_bgr.astype(np.float32) * alpha + bg_bgr.astype(np.float32) * (1.0 - alpha)
    return out.astype(np.uint8)


def process_frames(
    frames_dir: str,
    output_dir: str,
    prompt: str,
    mode: str,
    bg_color: str = "#00FF00",
    bg_image_path: str | None = None,
    threshold: float = 0.5,
) -> int:
    in_dir = Path(frames_dir)
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    frame_paths = sorted(in_dir.glob("*.png"))
    if not frame_paths:
        raise RuntimeError("No frames were extracted from the video")

    prompt_label = prompt.strip().lower()
    if not prompt_label:
        raise ValueError("Prompt cannot be empty")

    prepared_bg_image: np.ndarray | None = None
    if mode == "image":
        if not bg_image_path:
            raise ValueError("bg_image is required when mode=image")
        prepared_bg_image = cv2.imread(bg_image_path, cv2.IMREAD_COLOR)
        if prepared_bg_image is None:
            raise RuntimeError("Unable to read bg_image")

    color_bgr: tuple[int, int, int] | None = None
    if mode == "solid":
        color_bgr = _hex_to_bgr(bg_color)

    index = 0
    for frame_path in frame_paths:
        image = cv2.imread(str(frame_path), cv2.IMREAD_COLOR)
        if image is None:
            raise RuntimeError(f"Unable to read frame: {frame_path}")

        inventory = scan_objects(str(frame_path), [prompt_label], threshold=threshold)
        subject_mask = _build_subject_mask(inventory, prompt_label)

        if subject_mask is None:
            subject_mask = np.zeros((image.shape[0], image.shape[1]), dtype=np.uint8)
        subject_mask = (subject_mask > 0).astype(np.uint8) * 255

        if mode == "transparent":
            rgba = cv2.cvtColor(image, cv2.COLOR_BGR2BGRA)
            rgba[:, :, 3] = subject_mask
            cv2.imwrite(str(out_dir / f"frame_{index:05d}.png"), rgba)
        elif mode == "solid":
            assert color_bgr is not None
            bg = np.full_like(image, color_bgr, dtype=np.uint8)
            composed = _alpha_blend(image, subject_mask, bg)
            cv2.imwrite(str(out_dir / f"frame_{index:05d}.png"), composed)
        elif mode == "image":
            assert prepared_bg_image is not None
            bg = cv2.resize(prepared_bg_image, (image.shape[1], image.shape[0]), interpolation=cv2.INTER_LINEAR)
            composed = _alpha_blend(image, subject_mask, bg)
            cv2.imwrite(str(out_dir / f"frame_{index:05d}.png"), composed)
        else:
            raise ValueError("mode must be one of: transparent, solid, image")

        index += 1

    return index
