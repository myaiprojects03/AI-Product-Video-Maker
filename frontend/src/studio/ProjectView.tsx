import { useState } from "react";
import { Link } from "react-router-dom";
import { ApiError, api, type Project } from "../api";
import ScriptReview from "./ScriptReview";

interface Props {
  project: Project;
  onChange: (p: Project) => void;
  onDeleted: () => void;
}

const STAGE: Record<string, string> = {
  queued: "Waiting for its turn…",
  voiceover: "Recording the voiceover…",
  rendering: "Putting the video together…",
};

export function statusLabel(p: Pick<Project, "status" | "error">): string {
  switch (p.status) {
    case "draft":
      return p.error ? "Script failed" : "Needs a script";
    case "writing_script":
      return "Writing script…";
    case "script_ready":
      return p.error ? "Needs attention" : "Ready to review";
    case "queued":
    case "rendering":
      return "Making video…";
    case "done":
      return "Done";
  }
}

function WritingScript() {
  return (
    <div className="panel center" role="status" aria-live="polite">
      <span className="spinner big" aria-hidden="true" />
      <h1>Writing your script…</h1>
      <p className="muted">
        This usually takes 10 to 20 seconds. If the first writer is busy, we try another, which can take up to a
        minute. You can leave this page; it keeps going.
      </p>
    </div>
  );
}

function NeedsScript({ project, onChange }: { project: Project; onChange: (p: Project) => void }) {
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  async function go() {
    setBusy(true);
    setProblem(null);
    try {
      onChange(await api.writeScript(project.id));
    } catch (e) {
      setProblem(e instanceof ApiError ? e.message : "Something went wrong. Please try again.");
      setBusy(false);
    }
  }
  return (
    <div className="panel center">
      <h1>{project.error ? "We couldn't write your script" : "Your script isn't written yet"}</h1>
      {project.error && <div className="notice error" role="alert">{project.error}</div>}
      {problem && <div className="notice error" role="alert">{problem}</div>}
      <button className="btn btn-primary btn-lg" onClick={go} disabled={busy}>
        {busy ? "Starting…" : project.error ? "Try again" : "Write my script"}
      </button>
    </div>
  );
}

function RenderProgress({ project, onChange }: { project: Project; onChange: (p: Project) => void }) {
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const pct = Math.min(100, Math.max(0, Math.round(project.progress * 100)));

  async function cancel() {
    setBusy(true);
    setProblem(null);
    try {
      onChange(await api.cancel(project.id));
    } catch (e) {
      setProblem(e instanceof ApiError ? e.message : "Couldn't cancel. Please try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="panel center" role="status" aria-live="polite">
      <p className="eyebrow">Step 3 of 3</p>
      <h1>Making your video</h1>
      <p className="muted">{STAGE[project.stage ?? "queued"]}</p>
      <div className="progress" role="progressbar" aria-label="Video progress" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct}>
        <i style={{ width: `${pct}%` }} />
      </div>
      <p className="muted small">{pct}%. This usually takes around a minute.</p>
      {problem && <div className="notice error" role="alert">{problem}</div>}
      <button className="btn btn-ghost" onClick={cancel} disabled={busy}>Cancel</button>
    </div>
  );
}

function Result({ project, onEdit }: { project: Project; onEdit: () => void }) {
  const url = project.video_url!;
  // The address stays the same when a video is remade, so tell the browser it's a new version.
  const version = encodeURIComponent(project.updated_at);
  return (
    <div className="panel result">
      <header className="panel-head">
        <p className="eyebrow">Your video is ready</p>
        <h1>{project.brief.name}</h1>
        <p className="muted">
          {project.video_seconds ? `${Math.round(project.video_seconds)} seconds · ` : ""}1080 × 1920 · ready for Reels, Shorts and TikTok
        </p>
      </header>
      <div className="result-body">
        <video className="player" src={`${url}?v=${version}`} controls playsInline preload="metadata" aria-label={`Video ad for ${project.brief.name}`} />
        <div className="result-side">
          <a className="btn btn-primary btn-lg" href={`${url}?download=true&v=${version}`} download>
            Download video
          </a>
          <button className="btn btn-ghost" onClick={onEdit}>Edit the script and remake</button>
          <Link className="btn btn-quiet" to="/app">Make another video</Link>
          {project.render_warnings.length > 0 && (
            <div className="notice warn" role="note">
              <strong>Worth a look:</strong>
              <ul>{project.render_warnings.map((w) => <li key={w}>{w}</li>)}</ul>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

function DeleteButton({ project, onDeleted }: { project: Project; onDeleted: () => void }) {
  const [ask, setAsk] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const busy = project.status === "writing_script" || project.status === "queued" || project.status === "rendering";

  async function remove() {
    setProblem(null);
    try {
      await api.deleteProject(project.id);
      onDeleted();
    } catch (e) {
      setProblem(e instanceof ApiError ? e.message : "Couldn't delete. Please try again.");
      setAsk(false);
    }
  }

  return (
    <div className="delete-row">
      {!ask ? (
        <button className="btn btn-quiet btn-sm" onClick={() => setAsk(true)} disabled={busy}
          title={busy ? "Wait for it to finish, or cancel it, first" : undefined}>
          Delete this video
        </button>
      ) : (
        <span className="confirm">
          Delete “{project.brief.name}” and its photos for good?
          <button className="btn btn-danger btn-sm" onClick={remove}>Yes, delete</button>
          <button className="btn btn-quiet btn-sm" onClick={() => setAsk(false)}>Keep it</button>
        </span>
      )}
      {problem && <div className="notice error" role="alert">{problem}</div>}
    </div>
  );
}

export default function ProjectView({ project, onChange, onDeleted }: Props) {
  const [editing, setEditing] = useState(false);

  let body;
  switch (project.status) {
    case "writing_script":
      body = <WritingScript />;
      break;
    case "draft":
      body = <NeedsScript project={project} onChange={onChange} />;
      break;
    case "queued":
    case "rendering":
      body = <RenderProgress project={project} onChange={onChange} />;
      break;
    case "done":
      body = editing ? (
        <ScriptReview key={project.script_revision} project={project} onUpdated={(p) => { setEditing(false); onChange(p); }} onBack={() => setEditing(false)} />
      ) : (
        <Result project={project} onEdit={() => setEditing(true)} />
      );
      break;
    default:
      body = <ScriptReview key={project.script_revision} project={project} onUpdated={onChange} />;
  }

  return (
    <>
      {body}
      <DeleteButton project={project} onDeleted={onDeleted} />
    </>
  );
}
