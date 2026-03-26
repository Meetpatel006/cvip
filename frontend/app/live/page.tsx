"use client";

import Link from "next/link";
import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";

type LiveResponse = {
  status?: string;
  inventory?: Record<string, number>;
  full_data?: Record<
    string,
    {
      boxes?: number[][];
      count?: number;
      masks?: number[][];
      mask_size?: [number, number];
    }
  >;
  error?: string;
};

export default function LiveFramePage() {
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const loopRef = useRef<number | null>(null);
  const inFlightRef = useRef(false);
  const streamRef = useRef<MediaStream | null>(null);
  const renderLoopRef = useRef<number | null>(null);
  const latestMasksRef = useRef<{ width: number; height: number; data: Uint8Array }[]>([]);
  const latestBoxesRef = useRef<{ label: string; color: string; boxes: number[][] }[]>([]);

  const [cameraReady, setCameraReady] = useState(false);
  const [cameraOn, setCameraOn] = useState(false);
  const [objects, setObjects] = useState("person");
  const [intervalMs, setIntervalMs] = useState(900);

  const [running, setRunning] = useState(false);
  const [latencyMs, setLatencyMs] = useState<number | null>(null);
  const [framesSent, setFramesSent] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [inventory, setInventory] = useState<Record<string, number>>({});

  const sortedInventory = useMemo(() => {
    return Object.entries(inventory)
      .sort((a, b) => b[1] - a[1])
      .filter((entry) => entry[1] > 0);
  }, [inventory]);

  const startCamera = useCallback(async () => {
    setError(null);
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: {
          facingMode: "user",
          width: { ideal: 1280 },
          height: { ideal: 720 },
        },
        audio: false,
      });

      streamRef.current = stream;
      const video = videoRef.current;
      if (video) {
        video.srcObject = stream;
        await video.play();
      }

      setCameraReady(true);
      setCameraOn(true);
      setRunning(true);
    } catch (cameraError) {
      const message =
        cameraError instanceof Error
          ? cameraError.message
          : "Unable to start webcam. Check permissions.";
      setError(message);
      setCameraReady(false);
      setCameraOn(false);
      setRunning(false);
    }
  }, []);

  const stopCamera = useCallback(() => {
    if (streamRef.current) {
      for (const track of streamRef.current.getTracks()) {
        track.stop();
      }
      streamRef.current = null;
    }

    const video = videoRef.current;
    if (video) {
      video.pause();
      video.srcObject = null;
    }

    setCameraOn(false);
    setRunning(false);
  }, []);

  const renderFrame = useCallback(() => {
    const video = videoRef.current;
    const canvas = canvasRef.current;
    if (!video || !canvas || !cameraOn) {
      if (renderLoopRef.current !== null) {
        cancelAnimationFrame(renderLoopRef.current);
      }
      return;
    }

    const width = video.videoWidth || 640;
    const height = video.videoHeight || 360;
    if (canvas.width !== width || canvas.height !== height) {
      canvas.width = width;
      canvas.height = height;
    }

    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    ctx.clearRect(0, 0, width, height);
    ctx.drawImage(video, 0, 0, width, height);

    const decodedMasks = latestMasksRef.current;
    if (decodedMasks.length > 0) {
      const imageData = ctx.getImageData(0, 0, width, height);
      const pixels = imageData.data;

      for (let y = 0; y < height; y++) {
        for (let x = 0; x < width; x++) {
          let inside = false;
          for (const maskObj of decodedMasks) {
            const mx = Math.floor((x / width) * maskObj.width);
            const my = Math.floor((y / height) * maskObj.height);
            const maskIdx = mx * maskObj.height + my;
            if (maskObj.data[maskIdx]) {
              inside = true;
              break;
            }
          }

          if (!inside) {
            const dataIdx = (y * width + x) * 4;
            pixels[dataIdx + 3] = 0;
          }
        }
      }
      ctx.putImageData(imageData, 0, 0);
    }

    const boxesData = latestBoxesRef.current;
    ctx.lineWidth = 2;
    ctx.font = "13px sans-serif";

    for (const data of boxesData) {
      ctx.strokeStyle = data.color;
      ctx.fillStyle = data.color;

      for (const box of data.boxes) {
        if (!Array.isArray(box) || box.length < 4) continue;
        const [x1, y1, x2, y2] = box;
        const w = Math.max(0, x2 - x1);
        const h = Math.max(0, y2 - y1);
        ctx.strokeRect(x1, y1, w, h);

        const textWidth = ctx.measureText(data.label).width + 10;
        const textY = Math.max(16, y1 - 4);
        ctx.fillRect(x1, textY - 14, textWidth, 16);
        ctx.fillStyle = "#081018";
        ctx.fillText(data.label, x1 + 5, textY - 2);
        ctx.fillStyle = data.color;
      }
    }

    renderLoopRef.current = requestAnimationFrame(renderFrame);
  }, [cameraOn]);

  useEffect(() => {
    if (cameraOn && running) {
      renderLoopRef.current = requestAnimationFrame(renderFrame);
    } else if (renderLoopRef.current !== null) {
      cancelAnimationFrame(renderLoopRef.current);
    }
    return () => {
      if (renderLoopRef.current !== null) {
        cancelAnimationFrame(renderLoopRef.current);
      }
    };
  }, [cameraOn, running, renderFrame]);

  const processFrame = useCallback(async () => {
    const video = videoRef.current;

    if (!video || inFlightRef.current || video.paused || video.ended) {
      return;
    }

    const tempCanvas = document.createElement("canvas");
    const width = video.videoWidth || 640;
    const height = video.videoHeight || 360;
    tempCanvas.width = width;
    tempCanvas.height = height;
    const tempCtx = tempCanvas.getContext("2d");
    if (!tempCtx) return;
    tempCtx.drawImage(video, 0, 0, width, height);

    inFlightRef.current = true;
    const started = performance.now();

    try {
      const blob: Blob = await new Promise((resolve, reject) => {
        tempCanvas.toBlob(
          (result) => {
            if (!result) {
              reject(new Error("Unable to encode frame blob"));
              return;
            }
            resolve(result);
          },
          "image/jpeg",
          0.85,
        );
      });

      const form = new FormData();
      form.append("frame", blob, "frame.jpg");
      form.append("objects", objects);

      const response = await fetch("/api/live-frame", {
        method: "POST",
        body: form,
      });

      if (!response.ok) {
        const text = await response.text();
        throw new Error(text || `Live frame API failed (${response.status})`);
      }

      const data = (await response.json()) as LiveResponse;
      setFramesSent((value) => value + 1);
      setLatencyMs(Math.round(performance.now() - started));
      setInventory(data.inventory ?? {});
      
      const newMasks: { width: number; height: number; data: Uint8Array }[] = [];
      const newBoxes: { label: string; color: string; boxes: number[][] }[] = [];
      
      if (data.full_data) {
        const colorList = ["#22d3ee", "#fbbf24", "#4ade80", "#f97316", "#a78bfa", "#fb7185"];
        let colorIndex = 0;

        for (const [label, objData] of Object.entries(data.full_data)) {
          const color = colorList[colorIndex % colorList.length];
          colorIndex += 1;

          if (objData.boxes && objData.boxes.length > 0) {
            newBoxes.push({ label, color, boxes: objData.boxes });
          }

          if (objData.masks && objData.mask_size) {
            const [maskHeight, maskWidth] = objData.mask_size;
            for (const rle of objData.masks) {
              const maskData = new Uint8Array(maskWidth * maskHeight);
              let val = 0;
              let idx = 0;
              for (let i = 0; i < rle.length; i++) {
                const run = rle[i];
                if (val === 1) {
                  maskData.fill(1, idx, idx + run);
                }
                idx += run;
                val = 1 - val;
              }
              newMasks.push({ width: maskWidth, height: maskHeight, data: maskData });
            }
          }
        }
      }
      latestMasksRef.current = newMasks;
      latestBoxesRef.current = newBoxes;

      setError(null);
    } catch (frameError) {
      const message =
        frameError instanceof Error ? frameError.message : "Live frame request failed";
      setError(message);
    } finally {
      inFlightRef.current = false;
    }
  }, [objects]);

  useEffect(() => {
    if (!running) {
      return;
    }

    loopRef.current = window.setInterval(() => {
      void processFrame();
    }, intervalMs);

    return () => {
      if (loopRef.current !== null) {
        window.clearInterval(loopRef.current);
        loopRef.current = null;
      }
    };
  }, [intervalMs, processFrame, running]);

  useEffect(() => {
    return () => {
      if (loopRef.current !== null) {
        window.clearInterval(loopRef.current);
      }
      if (streamRef.current) {
        for (const track of streamRef.current.getTracks()) {
          track.stop();
        }
      }
    };
  }, []);

  return (
    <main className="relative min-h-screen overflow-hidden px-4 py-8 md:px-8">
      <div className="hero-noise absolute inset-0" />
      <section className="relative mx-auto flex w-full max-w-7xl flex-col gap-6">
        <header className="panel border p-6 md:p-8">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <p className="text-xs uppercase tracking-[0.22em] text-cyan-200/90">
                Live Frame Processor
              </p>
              <h1 className="mt-2 text-3xl font-semibold tracking-tight text-white md:text-4xl">
                Near-live video frame detection
              </h1>
              <p className="mt-3 text-sm text-zinc-300 md:text-base">
                Start your webcam and this page continuously sends camera frames to your
                own backend API, then overlays detections frame by frame.
              </p>
            </div>
            <Link href="/" className="download text-sm">
              Back To Background Tool
            </Link>
          </div>
        </header>

        <div className="grid gap-6 lg:grid-cols-[1.1fr_1fr]">
          <section className="panel border p-5 md:p-6">
            <div className="grid gap-4 md:grid-cols-2">
              <div className="preview-empty md:col-span-2 text-left">
                Webcam source: <span className="font-semibold text-cyan-200">{cameraReady ? "ready" : "not started"}</span>
              </div>

              <label className="block">
                <span className="label">Objects Prompt</span>
                <input
                  className="field mt-2"
                  value={objects}
                  onChange={(e) => setObjects(e.target.value)}
                  placeholder="person,bottle,book"
                />
              </label>

              <label className="block">
                <span className="label">Interval: {intervalMs} ms</span>
                <input
                  className="range mt-3"
                  type="range"
                  min={250}
                  max={2000}
                  step={50}
                  value={intervalMs}
                  onChange={(e) => setIntervalMs(Number(e.target.value))}
                />
              </label>
            </div>

            <div className="mt-4 flex flex-wrap gap-3">
              <button
                type="button"
                className="action max-w-56"
                onClick={() => {
                  void startCamera();
                }}
                disabled={cameraOn}
              >
                Start Webcam
              </button>

              <button
                type="button"
                className="chip"
                onClick={() => {
                  stopCamera();
                }}
                disabled={!cameraOn}
              >
                Stop Webcam
              </button>

              <button
                type="button"
                className="chip"
                onClick={() => setRunning((value) => !value)}
                disabled={!cameraOn}
              >
                {running ? "Pause Processing" : "Resume Processing"}
              </button>
            </div>

            <div className="mt-5 preview-shell">
              <p className="preview-label">Live Preview</p>
              <div className="relative">
                <video
                  ref={videoRef}
                  muted
                  playsInline
                  className="preview-video opacity-0"
                />
                <canvas
                  ref={canvasRef}
                  className="pointer-events-none absolute inset-0 h-full w-full rounded-[0.72rem]"
                />
              </div>
            </div>
          </section>

          <aside className="panel border p-5 md:p-6">
            <h2 className="text-lg font-medium text-white">Live Stats</h2>
            <div className="mt-4 grid gap-2 text-sm text-zinc-300">
              <p>
                Status: <span className="font-medium text-cyan-200">{cameraOn ? (running ? "running" : "camera on / processing paused") : "camera off"}</span>
              </p>
              <p>Frames sent: {framesSent}</p>
              <p>Last latency: {latencyMs ? `${latencyMs} ms` : "-"}</p>
              {error ? <p className="rounded bg-rose-950/60 p-2 text-rose-200">{error}</p> : null}
            </div>

            <div className="mt-5 preview-shell">
              <p className="preview-label">Detected Objects (current frame)</p>
              {sortedInventory.length === 0 ? (
                <div className="preview-empty">No detections yet.</div>
              ) : (
                <ul className="grid gap-2 text-sm text-zinc-200">
                  {sortedInventory.map(([label, count]) => (
                    <li key={label} className="flex items-center justify-between rounded bg-white/5 px-3 py-2">
                      <span className="capitalize">{label}</span>
                      <span className="font-semibold text-cyan-200">{count}</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </aside>
        </div>
      </section>
    </main>
  );
}
