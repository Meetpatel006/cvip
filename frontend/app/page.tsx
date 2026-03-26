"use client";

import Link from "next/link";
import { FormEvent, useEffect, useMemo, useState } from "react";

type Mode = "transparent" | "solid" | "image";
type JobStatus = "idle" | "processing" | "completed" | "failed";

type StatusResponse = {
  job_id: string;
  status: JobStatus;
  prompt?: string;
  mode?: Mode;
  result?: {
    frames_total?: number;
    mime_type?: string;
    download_url?: string;
  };
  error?: string;
};

const API_BASE =
  process.env.NEXT_PUBLIC_BG_REMOVER_API ??
  "https://gcet--sam3-bg-remover-fastapi-app.modal.run";

export default function Home() {
  const [videoFile, setVideoFile] = useState<File | null>(null);
  const [bgImageFile, setBgImageFile] = useState<File | null>(null);
  const [prompt, setPrompt] = useState("person");
  const [mode, setMode] = useState<Mode>("transparent");
  const [bgColor, setBgColor] = useState("#00ff7a");
  const [fps, setFps] = useState(12);
  const [threshold, setThreshold] = useState(0.5);

  const [jobId, setJobId] = useState<string | null>(null);
  const [status, setStatus] = useState<JobStatus>("idle");
  const [framesTotal, setFramesTotal] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  const [inputPreviewUrl, setInputPreviewUrl] = useState<string | null>(null);
  const [outputUrl, setOutputUrl] = useState<string | null>(null);

  const statusColor = useMemo(() => {
    if (status === "completed") {
      return "text-emerald-300";
    }
    if (status === "failed") {
      return "text-rose-300";
    }
    if (status === "processing") {
      return "text-amber-200";
    }
    return "text-cyan-200";
  }, [status]);

  useEffect(() => {
    if (!videoFile) {
      setInputPreviewUrl(null);
      return;
    }

    const objectUrl = URL.createObjectURL(videoFile);
    setInputPreviewUrl(objectUrl);
    return () => URL.revokeObjectURL(objectUrl);
  }, [videoFile]);

  useEffect(() => {
    if (!jobId || status !== "processing") {
      return;
    }

    const poll = async () => {
      try {
        const response = await fetch(`${API_BASE}/status/${jobId}`, {
          cache: "no-store",
        });
        if (!response.ok) {
          throw new Error(`Status check failed: ${response.status}`);
        }

        const data = (await response.json()) as StatusResponse;
        setStatus(data.status);

        if (data.status === "completed") {
          setFramesTotal(data.result?.frames_total ?? null);
          if (data.result?.download_url) {
            setOutputUrl(`${API_BASE}${data.result.download_url}`);
          }
        }

        if (data.status === "failed") {
          setError(data.error ?? "Processing failed");
        }
      } catch (pollError) {
        const message =
          pollError instanceof Error ? pollError.message : "Polling failed";
        setStatus("failed");
        setError(message);
      }
    };

    void poll();
    const interval = setInterval(() => {
      void poll();
    }, 3000);

    return () => clearInterval(interval);
  }, [jobId, status]);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();

    if (!videoFile) {
      setError("Please select a video file first.");
      return;
    }

    if (!prompt.trim()) {
      setError("Prompt cannot be empty.");
      return;
    }

    if (mode === "image" && !bgImageFile) {
      setError("Please upload a background image for image mode.");
      return;
    }

    setError(null);
    setFramesTotal(null);
    setOutputUrl(null);
    setIsSubmitting(true);

    const formData = new FormData();
    formData.append("file", videoFile);
    formData.append("prompt", prompt.trim());
    formData.append("mode", mode);
    formData.append("bg_color", bgColor);
    formData.append("fps", String(fps));
    formData.append("threshold", threshold.toFixed(2));
    if (mode === "image" && bgImageFile) {
      formData.append("bg_image", bgImageFile);
    }

    try {
      const response = await fetch(`${API_BASE}/process`, {
        method: "POST",
        body: formData,
      });

      if (!response.ok) {
        const detail = await response.text();
        throw new Error(detail || `Request failed (${response.status})`);
      }

      const data = (await response.json()) as { job_id: string; status: JobStatus };
      setJobId(data.job_id);
      setStatus("processing");
    } catch (submitError) {
      const message =
        submitError instanceof Error ? submitError.message : "Upload failed";
      setStatus("failed");
      setError(message);
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <main className="relative min-h-screen overflow-hidden">
      <div className="hero-noise absolute inset-0" />
      <div className="pointer-events-none absolute -left-40 top-[-5rem] h-72 w-72 rounded-full bg-[radial-gradient(circle,_rgba(20,184,166,0.45)_0%,_rgba(0,0,0,0)_70%)]" />
      <div className="pointer-events-none absolute bottom-[-8rem] right-[-3rem] h-96 w-96 rounded-full bg-[radial-gradient(circle,_rgba(251,191,36,0.28)_0%,_rgba(0,0,0,0)_72%)]" />

      <section className="mx-auto flex w-full max-w-7xl flex-col gap-8 px-4 py-8 md:px-8 lg:py-12">
        <header className="panel border p-6 md:p-8">
          <div className="mb-4 flex justify-end">
            <Link href="/live" className="download text-sm">
              Open Live Frame Page
            </Link>
          </div>
          <p className="text-xs uppercase tracking-[0.22em] text-cyan-200/90">
            Sam3 Video Background Studio
          </p>
          <h1 className="mt-3 text-3xl font-semibold tracking-tight text-white md:text-5xl">
            Remove backgrounds from video with one prompt
          </h1>
          <p className="mt-4 max-w-3xl text-sm leading-relaxed text-zinc-300 md:text-base">
            Upload a short clip, choose what to keep, and export with transparent alpha,
            flat color, or a replacement image. Processing is async on GPU and the result
            appears here automatically.
          </p>
        </header>

        <div className="grid gap-6 lg:grid-cols-[1.05fr_1fr]">
          <form className="panel border p-5 md:p-6" onSubmit={handleSubmit}>
            <div className="grid gap-5">
              <label className="block">
                <span className="label">Video (max 30s)</span>
                <input
                  className="field mt-2"
                  type="file"
                  accept="video/mp4,video/mov,video/webm,video/x-msvideo,video/x-matroska"
                  onChange={(e) => setVideoFile(e.target.files?.[0] ?? null)}
                />
              </label>

              <label className="block">
                <span className="label">Prompt (subject to keep)</span>
                <input
                  className="field mt-2"
                  type="text"
                  value={prompt}
                  onChange={(e) => setPrompt(e.target.value)}
                  placeholder="person"
                />
              </label>

              <div>
                <span className="label">Background mode</span>
                <div className="mt-2 grid grid-cols-3 gap-2">
                  {(["transparent", "solid", "image"] as const).map((option) => (
                    <button
                      key={option}
                      type="button"
                      className={`chip ${mode === option ? "chip-active" : ""}`}
                      onClick={() => setMode(option)}
                    >
                      {option}
                    </button>
                  ))}
                </div>
              </div>

              {mode === "solid" ? (
                <label className="block">
                  <span className="label">Solid color</span>
                  <div className="mt-2 flex items-center gap-3">
                    <input
                      className="h-10 w-16 cursor-pointer rounded border border-white/20 bg-transparent"
                      type="color"
                      value={bgColor}
                      onChange={(e) => setBgColor(e.target.value)}
                    />
                    <input
                      className="field"
                      type="text"
                      value={bgColor}
                      onChange={(e) => setBgColor(e.target.value)}
                    />
                  </div>
                </label>
              ) : null}

              {mode === "image" ? (
                <label className="block">
                  <span className="label">Background image</span>
                  <input
                    className="field mt-2"
                    type="file"
                    accept="image/png,image/jpeg,image/webp"
                    onChange={(e) => setBgImageFile(e.target.files?.[0] ?? null)}
                  />
                </label>
              ) : null}

              <div className="grid gap-3 md:grid-cols-2">
                <label className="block">
                  <span className="label">FPS: {fps}</span>
                  <input
                    className="range mt-3"
                    type="range"
                    min={8}
                    max={30}
                    value={fps}
                    onChange={(e) => setFps(Number(e.target.value))}
                  />
                </label>

                <label className="block">
                  <span className="label">Threshold: {threshold.toFixed(2)}</span>
                  <input
                    className="range mt-3"
                    type="range"
                    min={0.1}
                    max={0.9}
                    step={0.05}
                    value={threshold}
                    onChange={(e) => setThreshold(Number(e.target.value))}
                  />
                </label>
              </div>

              <button className="action" type="submit" disabled={isSubmitting}>
                {isSubmitting ? "Submitting..." : "Process Video"}
              </button>
            </div>
          </form>

          <aside className="panel border p-5 md:p-6">
            <h2 className="text-lg font-medium text-white">Job Monitor</h2>
            <div className="mt-4 grid gap-3 text-sm">
              <p className="text-zinc-300">
                Status: <span className={`font-medium capitalize ${statusColor}`}>{status}</span>
              </p>
              {jobId ? (
                <p className="break-all text-zinc-400">Job ID: {jobId}</p>
              ) : (
                <p className="text-zinc-500">No job started yet.</p>
              )}
              {framesTotal ? <p className="text-zinc-300">Frames: {framesTotal}</p> : null}
              {error ? <p className="rounded bg-rose-950/60 p-3 text-rose-200">{error}</p> : null}
            </div>

            <div className="mt-6 grid gap-4">
              <div className="preview-shell">
                <p className="preview-label">Input</p>
                {inputPreviewUrl ? (
                  <video controls className="preview-video" src={inputPreviewUrl} />
                ) : (
                  <div className="preview-empty">Select a source video.</div>
                )}
              </div>

              <div className="preview-shell">
                <p className="preview-label">Output</p>
                {outputUrl ? (
                  <>
                    <video controls className="preview-video" src={outputUrl} />
                    <a href={outputUrl} className="download" download>
                      Download Result
                    </a>
                  </>
                ) : (
                  <div className="preview-empty">Output appears here when completed.</div>
                )}
              </div>
            </div>
          </aside>
        </div>
      </section>
    </main>
  );
}
