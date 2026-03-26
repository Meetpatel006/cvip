import { NextResponse } from "next/server";

const LIVE_FRAME_API =
  process.env.BG_REMOVER_API ??
  process.env.NEXT_PUBLIC_BG_REMOVER_API ??
  "https://gcet--sam3-bg-remover-fastapi-app.modal.run";

export async function POST(request: Request) {
  try {
    const form = await request.formData();
    const frame = form.get("frame");
    const objects = String(form.get("objects") ?? "person").trim();

    if (!(frame instanceof File)) {
      return NextResponse.json(
        { error: "frame file is required" },
        { status: 400 },
      );
    }

    if (!objects) {
      return NextResponse.json(
        { error: "objects prompt is required" },
        { status: 400 },
      );
    }

    const proxyForm = new FormData();
    proxyForm.append("frame", frame, frame.name || "frame.jpg");
    proxyForm.append("objects", objects);

    const scanResp = await fetch(`${LIVE_FRAME_API}/live/frame`, {
      method: "POST",
      body: proxyForm,
      cache: "no-store",
    });

    if (!scanResp.ok) {
      const text = await scanResp.text();
      return NextResponse.json(
        { error: text || `Scan API request failed with ${scanResp.status}` },
        { status: scanResp.status },
      );
    }

    const scanData = await scanResp.json();
    return NextResponse.json(scanData, { status: 200 });
  } catch (error) {
    const message = error instanceof Error ? error.message : "Unexpected server error";
    return NextResponse.json({ error: message }, { status: 500 });
  }
}
