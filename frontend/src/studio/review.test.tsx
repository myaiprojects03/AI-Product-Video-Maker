import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Project } from "../api";
import ScriptReview from "./ScriptReview";

const project = (over: Partial<Project> = {}): Project => ({
  id: "p1", created_at: "", updated_at: "",
  brief: { name: "Mug", features: ["Hot"], description: "", price: "", audience: "", tone: "", cta: "" },
  photos: [{ n: 1, url: "/a", thumb_url: "/a" }],
  status: "script_ready", error: null,
  script: { scenes: [
    { role: "hook", voiceover: "Cold coffee again today?", photo: 1 },
    { role: "cta", voiceover: "Get yours today for just thirty dollars now.", photo: 1 },
  ] },
  script_revision: 3, script_provider: "x", warnings: [], estimated_seconds: 5,
  voice: "bf_emma", speed: 1, caption_style: "bold", music: null, music_volume: 0.15,
  stage: null, progress: 0, video_url: null, video_seconds: null, render_warnings: [], ...over,
});

function server(initial: Project) {
  const calls: { method: string; url: string; body?: unknown }[] = [];
  let current = initial;
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    const body = typeof init?.body === "string" ? JSON.parse(init.body) : init?.body;
    calls.push({ method, url, body });
    const ok = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status });
    if (url === "/api/voices") return ok([{ id: "bf_emma", description: "British, female, natural" }]);
    if (url === "/api/caption-styles")
      return ok([{ id: "bold", name: "Bold" }, { id: "clean", name: "Clean" }, { id: "off", name: "No captions" }]);
    if (url.endsWith("/music") && method === "POST") {
      const file = (body as FormData).get("file") as File;
      if (file.name === "bad.txt") return ok({ detail: "bad.txt isn't an audio file we can use." }, 422);
      current = { ...current, music: file.name };
      return ok(current);
    }
    if (url.endsWith("/music") && method === "DELETE") { current = { ...current, music: null }; return ok(current); }
    if (url.endsWith("/render")) return ok({ ...current, status: "queued" }, 202);
    throw new Error(`unexpected ${method} ${url}`);
  }));
  return calls;
}

afterEach(() => vi.unstubAllGlobals());

describe("caption style and music on the review screen", () => {
  it("sends the chosen caption style and music volume when approving", async () => {
    const calls = server(project({ music: "bed.mp3" }));
    const updated = vi.fn();
    render(<ScriptReview project={project({ music: "bed.mp3" })} onUpdated={updated} />);
    await screen.findByRole("option", { name: "Clean" });
    await userEvent.selectOptions(screen.getByLabelText("Captions"), "clean");
    await userEvent.click(screen.getByRole("button", { name: /approve and make/i }));
    await waitFor(() => expect(updated).toHaveBeenCalled());
    const render_ = calls.find((c) => c.url === "/api/projects/p1/render")!;
    expect(render_.body).toEqual({ script_revision: 3, voice: "bf_emma", speed: 1, caption_style: "clean", music_volume: 0.15 });
  });

  it("starts from what the project already uses", async () => {
    server(project({ caption_style: "off" }));
    render(<ScriptReview project={project({ caption_style: "off" })} onUpdated={vi.fn()} />);
    await screen.findByRole("option", { name: "No captions" });
    expect(screen.getByLabelText("Captions")).toHaveValue("off");
  });

  it("adds a music file, then lets you remove it", async () => {
    const calls = server(project());
    render(<ScriptReview project={project()} onUpdated={vi.fn()} />);
    expect(screen.queryByLabelText("Music volume")).not.toBeInTheDocument();
    await userEvent.upload(screen.getByLabelText("Choose a music file"), new File(["x"], "bed.mp3", { type: "audio/mpeg" }));
    expect(await screen.findByText(/bed\.mp3/)).toBeInTheDocument();
    expect(screen.getByLabelText("Music volume")).toBeInTheDocument();
    expect(calls.some((c) => c.method === "POST" && c.url.endsWith("/music"))).toBe(true);
    await userEvent.click(screen.getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(screen.queryByText(/bed\.mp3/)).not.toBeInTheDocument());
    expect(screen.getByRole("button", { name: "Add your own track" })).toBeInTheDocument();
  });

  it("shows why a music file was refused and keeps going", async () => {
    server(project());
    render(<ScriptReview project={project()} onUpdated={vi.fn()} />);
    await userEvent.upload(screen.getByLabelText("Choose a music file"), new File(["x"], "bad.txt", { type: "text/plain" }), { applyAccept: false });
    expect(await screen.findByText("bad.txt isn't an audio file we can use.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /approve and make/i })).toBeEnabled();
  });
});

describe("when the backend is older than the app", () => {
  it("still shows a usable Captions choice instead of a blank one", async () => {
    vi.stubGlobal("fetch", vi.fn(async (url: string) => {
      if (url === "/api/voices") return new Response("[]");
      return new Response(JSON.stringify({ detail: "Not Found" }), { status: 404 });
    }));
    const old = { ...project() } as Partial<Project>;
    delete old.caption_style;
    delete old.music;
    delete old.music_volume;
    render(<ScriptReview project={old as Project} onUpdated={vi.fn()} />);
    await screen.findByText(/Restart the backend/);
    expect(screen.getByLabelText("Captions")).toHaveValue("bold");
    expect(screen.getByRole("option", { name: "Bold" })).toBeInTheDocument();
  });
});
