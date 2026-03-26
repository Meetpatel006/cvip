# Project Report: AI-Powered SAM3 Video & Live Camera Background Remover

## 1. Abstract & Introduction
The goal of this project is to provide a comprehensive, full-stack application capable of removing backgrounds from both asynchronous video clips and live webcam feeds. By leveraging Meta’s Segment Anything Model 3 (SAM3), the system allows users to intuitively strip backgrounds using a simple text prompt (e.g., "person", "dog"). 

The application removes the need for traditional green screens, providing a transparent alpha channel output, solid background replacement, or custom image compositing. Additionally, the system provides a high-performance, real-time tracking interface that removes backgrounds from a live webcam feed directly in the browser.

## 2. Technology Stack
The project is divided into an interactive client-side web interface and a scalable, GPU-accelerated backend service.

### Frontend
- **Framework:** Next.js (React)
- **Styling:** Tailwind CSS for a modern, responsive, and GPU-accelerated UI.
- **Language:** TypeScript
- **Web APIs:** `navigator.mediaDevices.getUserMedia` for capturing webcam streams, `<canvas>` API for real-time video manipulation and rendering.

### Backend
- **Framework:** FastAPI (Python)
- **Infrastructure:** Modal.com for serverless, burstable GPU acceleration. The backend is deployed on Modal using an NVIDIA L4 GPU instance.
- **AI Models:** Meta's Segment Anything Model 3 (SAM3) via Hugging Face (`facebook/sam3`).
- **Video Processing:** `ffmpeg` and `ffprobe` for frame extraction, duration validation, and alpha-channel video re-encoding (e.g., generating WebM `yuva420p` video streams).

---

## 3. Architecture & Data Flow

### 3.1 Asynchronous Video Processing Studio
When a user uploads a video file (up to 30 seconds):
1. **Upload & Validation:** The Next.js frontend posts the video file, prompt, and settings (fps, threshold, mode) to the FastAPI `/process` endpoint.
2. **Task Queuing:** The backend immediately saves the file to a shared Modal volume and spawns an asynchronous Modal GPU worker (`process_video_job`), returning a unique `job_id`.
3. **Inference Loop:** 
   - The worker extracts the video frame-by-frame using `ffmpeg`. 
   - Each frame is passed to the SAM3 instance segmentation engine alongside the text prompt.
   - SAM3 identifies the object, and Non-Maximum Suppression (NMS) is applied to keep the most confident bounding boxes.
   - The mask is generated and composited based on the user's choice: transparent, solid color, or an overlay on a custom background image.
4. **Re-encoding:** The modified frames are compiled back into a video stream.
5. **Polling & Download:** The frontend polls `/status/{job_id}`, and once the status is `completed`, the user is provided a link to `/download/{job_id}`.

### 3.2 Live Camera Feed Processing
For the real-time background removal feature, the application uses a decoupled hybrid approach to ensure maximum smoothness:
1. **Smooth Rendering Loop:** The frontend captures the webcam feed and runs a continuous `requestAnimationFrame` loop at 30/60 FPS. This ensures the raw video never stutters.
2. **Asynchronous Frame Sampling:** Simultaneously, a background interval captures a single JPEG snapshot of the canvas every few hundred milliseconds and sends it to `POST /live/frame` on the backend.
3. **High-Speed Inference:** The backend instantly runs SAM3 on the single frame, generates the bounding boxes, and crucially, compresses the raw binary masks using Run-Length Encoding (RLE) to minimize network payload.
4. **Client-side Decoding:** Once the frontend receives the API response, it uses a custom JavaScript RLE decoder to reconstruct the object mask (a `Uint8Array`).
5. **Mask Application:** In the continuous `requestAnimationFrame` loop, the frontend applies the latest decoded mask to the HTML canvas output. It sets the `alpha` channel of all pixels *outside* the mask to 0, creating a seamless background removal effect over the live video.

---

## 4. Key AI & Algorithmic Implementations

### Meta SAM3 Integration (`segment_engine.py`)
- The backend relies on SAM3 for prompt-based discovery. Rather than relying on simple bounding boxes (like YOLO), SAM3 provides pixel-perfect segmentation masks.
- **RLE Mask Compression:** Transferring raw 2D pixel arrays (e.g., 640x360 pixels) over an HTTP API per frame would cause significant network latency. The backend algorithm flattens and compresses the mask into integer runs (Run-Length Encoding), effectively reducing a 230KB mask payload to just a few kilobytes.

### Non-Maximum Suppression (NMS)
- When SAM3 predicts multiple overlapping instances of the same class (e.g., it predicts "person" multiple times with slightly different boundaries), an Intersection over Union (IoU) based NMS algorithm is applied. This filters out redundant masks and keeps only the most confident, distinct segmentations.

### Frontend Decoding & Video Alpha Manipulation
- The frontend translates Python's column-major RLE encoding into a JavaScript-friendly row-major 1D array.
- Using `ctx.getImageData()`, the algorithm iterates over all pixels mapping coordinates against the decoded mask. For any pixel not present in the mask, the algorithm manually intervenes: `pixels[(y * width + x) * 4 + 3] = 0;`, creating instantaneous transparency.

---

## 5. Security & Deployment Details
- **Modal Containers:** The application runs inside heavily customized Debian slim containers, provisioned strictly on-demand. When idle, the containers spin down, ensuring zero compute costs when not in use.
- **Shared Volumes:** Modal network storage allows the lightweight FastAPI router to accept huge video uploads and hand off the paths to isolated, heavy GPU worker nodes without passing binary files over the network internally.

## 6. Conclusion and Future Enhancements
The application successfully demonstrates the integration of heavy foundational AI models (SAM3) into sleek, real-time web applications. By utilizing smart optimizations like asynchronous polling, binary payload compression (RLE), and decoupled rendering loops (`requestAnimationFrame`), the app masks the inherently slow GPU inference times, providing a snappy experience.

**Future Enhancements:**
- Integrating WebSocket streaming instead of HTTP polling for live frames to reduce protocol overhead.
- Implementing an optical flow or tracking algorithm (like SORT) in the frontend to interpolate mask boundaries between API calls for even smoother edges when the subject moves rapidly.
