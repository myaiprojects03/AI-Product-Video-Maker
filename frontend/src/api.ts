/** Talking to the Python backend. Every function here maps to one endpoint. */

export type Role = "hook" | "benefit" | "cta";
export type Status = "draft" | "writing_script" | "script_ready" | "queued" | "rendering" | "done";

export interface User {
  id: string;
  name: string;
  email: string;
}

export interface Brief {
  name: string;
  features: string[];
  description: string;
  price: string;
  audience: string;
  tone: string;
  cta: string;
}

export interface Scene {
  role: Role;
  voiceover: string;
  photo: number;
}

export interface Photo {
  n: number;
  url: string;
  thumb_url: string;
}

export interface Project {
  id: string;
  created_at: string;
  updated_at: string;
  brief: Brief;
  photos: Photo[];
  status: Status;
  error: string | null;
  script: { scenes: Scene[] } | null;
  script_revision: number;
  script_provider: string | null;
  warnings: string[];
  estimated_seconds: number | null;
  voice: string;
  speed: number;
  caption_style: string;
  music: string | null;
  music_volume: number;
  stage: "queued" | "voiceover" | "rendering" | null;
  progress: number;
  video_url: string | null;
  video_seconds: number | null;
  render_warnings: string[];
}

export interface Voice {
  id: string;
  description: string;
}

export interface CaptionStyle {
  id: string;
  name: string;
}

export interface RenderOptions {
  voice: string;
  speed: number;
  captionStyle: string;
  musicVolume: number;
}

export const BUSY: ReadonlySet<Status> = new Set(["writing_script", "queued", "rendering"]);

/** An error with a sentence that is safe and useful to show to the person. */
export class ApiError extends Error {
  readonly status: number;
  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

export const UNREACHABLE =
  "Can't reach the server. Start the backend (python backend/scripts/serve.py), then try again.";

let onUnauthorized: (() => void) | null = null;
/** The auth provider registers here, so any request that finds the session gone logs the person out. */
export function setUnauthorizedHandler(fn: (() => void) | null): void {
  onUnauthorized = fn;
}

async function request<T>(path: string, init: RequestInit = {}, quiet401 = false): Promise<T> {
  let res: Response;
  try {
    res = await fetch(path, { credentials: "same-origin", ...init });
  } catch {
    throw new ApiError(UNREACHABLE, 0);
  }
  // The dev server answers 502/503/504 when the backend behind it isn't running.
  if (res.status === 502 || res.status === 503 || res.status === 504) throw new ApiError(UNREACHABLE, 0);
  if (!res.ok) {
    let message = "";
    try {
      const body = await res.json();
      message = typeof body?.detail === "string" ? body.detail : "";
    } catch {
      /* not JSON: fall through to a generic message */
    }
    if (res.status === 401 && !quiet401) onUnauthorized?.();
    throw new ApiError(message || `Something went wrong (error ${res.status}). Please try again.`, res.status);
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

const json = (body: unknown): RequestInit => ({
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const api = {
  // accounts. Wrong passwords are a 401 that the form shows itself, so they don't log anyone out.
  me: () => request<User>("/api/auth/me", {}, true),
  signUp: (name: string, email: string, password: string) =>
    request<User>("/api/auth/signup", { method: "POST", ...json({ name, email, password }) }, true),
  logIn: (email: string, password: string) =>
    request<User>("/api/auth/login", { method: "POST", ...json({ email, password }) }, true),
  logOut: () => request<void>("/api/auth/logout", { method: "POST" }, true),

  voices: () => request<Voice[]>("/api/voices"),
  captionStyles: () => request<CaptionStyle[]>("/api/caption-styles"),

  // projects
  listProjects: () => request<Project[]>("/api/projects"),
  getProject: (id: string) => request<Project>(`/api/projects/${id}`),
  deleteProject: (id: string) => request<void>(`/api/projects/${id}`, { method: "DELETE" }),
  createProject: (brief: Brief, photos: File[]) => {
    const form = new FormData();
    form.append("brief", JSON.stringify(brief));
    photos.forEach((p) => form.append("photos", p, p.name));
    return request<Project>("/api/projects", { method: "POST", body: form });
  },
  writeScript: (id: string) => request<Project>(`/api/projects/${id}/script`, { method: "POST" }),
  saveScript: (id: string, revision: number, scenes: Scene[]) =>
    request<Project>(`/api/projects/${id}/script`, { method: "PUT", ...json({ revision, scenes }) }),
  render: (id: string, scriptRevision: number, o: RenderOptions) =>
    request<Project>(`/api/projects/${id}/render`, {
      method: "POST",
      ...json({
        script_revision: scriptRevision,
        voice: o.voice,
        speed: o.speed,
        caption_style: o.captionStyle,
        music_volume: o.musicVolume,
      }),
    }),
  addMusic: (id: string, file: File) => {
    const form = new FormData();
    form.append("file", file, file.name);
    return request<Project>(`/api/projects/${id}/music`, { method: "POST", body: form });
  },
  removeMusic: (id: string) => request<Project>(`/api/projects/${id}/music`, { method: "DELETE" }),
  cancel: (id: string) => request<Project>(`/api/projects/${id}/cancel`, { method: "POST" }),
};
