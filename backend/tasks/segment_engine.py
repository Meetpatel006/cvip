from __future__ import annotations

import os
import threading
from dataclasses import dataclass
from typing import Any

import numpy as np
from PIL import Image


@dataclass
class DetectionResult:
    boxes: list[list[float]]
    scores: list[float]
    masks: list[list[int]]


class Sam3InferenceEngine:
    """Loads SAM3 once and performs text-prompted instance segmentation."""

    def __init__(self, checkpoint_path: str) -> None:
        self.checkpoint_path = checkpoint_path
        self._model: Any | None = None
        self._processor: Any | None = None
        self._device = "cpu"
        self._backend: str | None = None

    def load(self) -> None:
        if self._model is not None and self._processor is not None:
            return

        import torch

        self._device = "cuda" if torch.cuda.is_available() else "cpu"
        hf_token = os.getenv("HF_TOKEN") or os.getenv("HUGGINGFACE_HUB_TOKEN")

        if self.checkpoint_path.startswith("facebook/sam3") and not hf_token:
            raise RuntimeError(
                "SAM3 checkpoint access is gated. Set HF_TOKEN or HUGGINGFACE_HUB_TOKEN in Modal secrets."
            )

        if hf_token:
            try:
                from huggingface_hub import login

                login(token=hf_token, add_to_git_credential=False)
            except Exception:
                pass

        try:
            from transformers import Sam3Model, Sam3Processor

            self._model = Sam3Model.from_pretrained(self.checkpoint_path, token=hf_token).to(self._device)
            self._processor = Sam3Processor.from_pretrained(self.checkpoint_path, token=hf_token)
            self._backend = "transformers"
            return
        except Exception as transformers_exc:
            try:
                from sam3.model.sam3_image_processor import Sam3Processor as OfficialSam3Processor
                from sam3.model_builder import build_sam3_image_model

                build_kwargs: dict[str, Any] = {"device": self._device}
                if self.checkpoint_path:
                    checkpoint_path = self.checkpoint_path
                    is_hf_repo_id = "/" in checkpoint_path and not os.path.exists(checkpoint_path)

                    if is_hf_repo_id:
                        from huggingface_hub import hf_hub_download

                        resolved_path: str | None = None
                        download_errors: list[str] = []

                        for candidate in ["sam3.pt", "sam3.safetensors"]:
                            try:
                                resolved_path = hf_hub_download(
                                    repo_id=checkpoint_path,
                                    filename=candidate,
                                    token=hf_token,
                                )
                                break
                            except Exception as download_exc:
                                download_errors.append(f"{candidate}: {download_exc}")

                        if resolved_path is None:
                            raise RuntimeError(
                                "Failed to download SAM3 checkpoint from Hugging Face repo "
                                f"'{checkpoint_path}'. Tried sam3.pt and sam3.safetensors. "
                                f"Errors: {' | '.join(download_errors)}"
                            )

                        checkpoint_path = resolved_path

                    build_kwargs["checkpoint_path"] = checkpoint_path
                    build_kwargs["load_from_HF"] = False

                self._model = build_sam3_image_model(**build_kwargs)
                self._processor = OfficialSam3Processor(self._model, device=self._device)
                self._backend = "official"
                return
            except Exception as official_exc:
                raise RuntimeError(
                    "Unable to load SAM3 model via transformers or official sam3 package. "
                    f"Transformers error: {transformers_exc}; official error: {official_exc}"
                ) from official_exc

    def predict_label(self, image_path: str, label: str, threshold: float) -> DetectionResult:
        if self._model is None or self._processor is None:
            self.load()

        boxes: list[list[float]] = []
        scores: list[float] = []
        masks: list[list[int]] = []

        if self._backend == "transformers":
            import torch

            image = Image.open(image_path).convert("RGB")
            inputs = self._processor(images=image, text=label, return_tensors="pt").to(self._device)

            with torch.no_grad():
                outputs = self._model(**inputs)

            processed = self._processor.post_process_instance_segmentation(
                outputs,
                threshold=threshold,
                mask_threshold=threshold,
                target_sizes=inputs.get("original_sizes").tolist(),
            )[0]

            if "boxes" in processed and processed["boxes"] is not None:
                boxes = processed["boxes"].detach().cpu().tolist()
            if "scores" in processed and processed["scores"] is not None:
                scores = processed["scores"].detach().cpu().tolist()
            if "masks" in processed and processed["masks"] is not None:
                masks_tensor = processed["masks"].detach().cpu().numpy().astype(np.uint8)
                for index in range(masks_tensor.shape[0]):
                    masks.append(encode_mask_rle(masks_tensor[index]))

            return DetectionResult(boxes=boxes, scores=scores, masks=masks)

        image = Image.open(image_path).convert("RGB")
        inference_state = self._processor.set_image(image)
        inference_state = self._processor.set_confidence_threshold(threshold, state=inference_state)
        output_state = self._processor.set_text_prompt(state=inference_state, prompt=label)

        boxes_array = _to_numpy(output_state.get("boxes"))
        scores_array = _to_numpy(output_state.get("scores"))
        masks_array = _to_numpy(output_state.get("masks"))

        if boxes_array is not None:
            boxes = boxes_array.tolist()
        if scores_array is not None:
            scores = scores_array.reshape(-1).tolist()
        if masks_array is not None:
            if masks_array.ndim == 4:
                masks_array = masks_array[:, 0, :, :]
            masks_array = (masks_array > 0).astype(np.uint8)
            for index in range(masks_array.shape[0]):
                masks.append(encode_mask_rle(masks_array[index]))

        return DetectionResult(boxes=boxes, scores=scores, masks=masks)


def _to_numpy(value: Any) -> np.ndarray | None:
    if value is None:
        return None
    if hasattr(value, "detach"):
        return value.detach().cpu().numpy()
    return np.asarray(value)


_ENGINE: Sam3InferenceEngine | None = None
_ENGINE_LOCK = threading.Lock()


def get_engine() -> Sam3InferenceEngine:
    global _ENGINE

    if _ENGINE is None:
        with _ENGINE_LOCK:
            if _ENGINE is None:
                checkpoint_path = os.getenv("SAM3_CHECKPOINT_PATH", "facebook/sam3")
                _ENGINE = Sam3InferenceEngine(checkpoint_path)
    return _ENGINE


def initialize_engine() -> None:
    engine = get_engine()
    engine.load()


def encode_mask_rle(mask: np.ndarray) -> list[int]:
    flat = mask.flatten(order="F")
    rle: list[int] = []
    count = 0
    last_value = 0

    for value in flat:
        if int(value) == last_value:
            count += 1
        else:
            rle.append(count)
            count = 1
            last_value = int(value)
    rle.append(count)
    return rle


def decode_mask_rle(rle: list[int], height: int, width: int) -> np.ndarray:
    values: list[int] = []
    value = 0
    for run in rle:
        values.extend([value] * run)
        value = 1 - value
    array = np.array(values, dtype=np.uint8)
    return array.reshape((height, width), order="F")


def compute_iou(box_a: list[float], box_b: list[float]) -> float:
    ax1, ay1, ax2, ay2 = box_a
    bx1, by1, bx2, by2 = box_b

    x_left = max(ax1, bx1)
    y_top = max(ay1, by1)
    x_right = min(ax2, bx2)
    y_bottom = min(ay2, by2)

    if x_right <= x_left or y_bottom <= y_top:
        return 0.0

    intersection = (x_right - x_left) * (y_bottom - y_top)
    area_a = max(0.0, ax2 - ax1) * max(0.0, ay2 - ay1)
    area_b = max(0.0, bx2 - bx1) * max(0.0, by2 - by1)
    union = area_a + area_b - intersection

    if union <= 0:
        return 0.0
    return intersection / union


def apply_nms(boxes: list[list[float]], scores: list[float], iou_threshold: float) -> list[int]:
    if not boxes:
        return []

    indices = list(range(len(boxes)))
    indices.sort(key=lambda idx: scores[idx], reverse=True)

    selected: list[int] = []

    while indices:
        current = indices.pop(0)
        selected.append(current)

        remaining: list[int] = []
        for idx in indices:
            iou = compute_iou(boxes[current], boxes[idx])
            if iou <= iou_threshold:
                remaining.append(idx)
        indices = remaining

    return selected


def scan_objects(image_path: str, labels: list[str], threshold: float = 0.5) -> dict[str, dict[str, Any]]:
    engine = get_engine()
    inventory: dict[str, dict[str, Any]] = {}

    image = Image.open(image_path)
    width, height = image.size

    for label in labels:
        clean_label = label.strip().lower()
        if not clean_label:
            continue

        prediction = engine.predict_label(image_path=image_path, label=clean_label, threshold=threshold)

        keep_indices = apply_nms(prediction.boxes, prediction.scores, iou_threshold=0.5)

        kept_boxes: list[list[float]] = []
        kept_scores: list[float] = []
        kept_masks: list[list[int]] = []

        for idx in keep_indices:
            kept_boxes.append(prediction.boxes[idx])
            kept_scores.append(prediction.scores[idx])
            if idx < len(prediction.masks):
                kept_masks.append(prediction.masks[idx])

        inventory[clean_label] = {
            "count": len(kept_boxes),
            "boxes": kept_boxes,
            "scores": kept_scores,
            "masks": kept_masks,
            "mask_size": [height, width],
        }

    return inventory
