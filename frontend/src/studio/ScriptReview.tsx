import { useEffect, useId, useMemo, useRef, useState } from "react";
import { ApiError, api, type CaptionStyle, type Project, type Scene, type Voice } from "../api";
import {
  MAX_SCENES,
  MAX_SCENE_CHARS,
  ROLE_LABEL,
  addScene,
  estimateSeconds,
  isChanged,
  lengthNote,
  moveScene,
  problems,
  removeScene,
  setPhoto,
  setText,
} from "./scriptEdit";

interface Props {
  project: Project;
  onUpdated: (p: Project) => void;
  /** Shown when the person came here from a finished video, to go back without changes. */
  onBack?: () => void;
}

export default function ScriptReview({ project, onUpdated, onBack }: Props) {
  const original = project.script?.scenes ?? [];
  const [scenes, setScenes] = useState<Scene[]>(original);
  const [voices, setVoices] = useState<Voice[]>([]);
  const [voice, setVoice] = useState(project.voice);
  const [speed, setSpeed] = useState(project.speed);
  const [styles, setStyles] = useState<CaptionStyle[]>([]);
  const [stylesLoaded, setStylesLoaded] = useState(false);
  const [captionStyle, setCaptionStyle] = useState(project.caption_style ?? "bold");
  const [musicVolume, setMusicVolume] = useState(project.music_volume ?? 0.15);
  const [music, setMusic] = useState<string | null>(project.music ?? null);
  const [musicBusy, setMusicBusy] = useState(false);
  const [musicProblem, setMusicProblem] = useState<string | null>(null);
  const musicInput = useRef<HTMLInputElement>(null);
  const [problem, setProblem] = useState<string | null>(project.error);
  const [busy, setBusy] = useState<"render" | "rewrite" | null>(null);
  const [confirmRewrite, setConfirmRewrite] = useState(false);
  const id = useId();

  useEffect(() => {
    api.voices().then(setVoices).catch(() => setVoices([]));
    api.captionStyles().then(setStyles).catch(() => setStyles([])).finally(() => setStylesLoaded(true));
  }, []);

  async function changeMusic(file: File | null) {
    setMusicBusy(true);
    setMusicProblem(null);
    try {
      const updated = file ? await api.addMusic(project.id, file) : await api.removeMusic(project.id);
      setMusic(updated.music);
    } catch (e) {
      setMusicProblem(e instanceof ApiError ? e.message : "Couldn't change the music. Please try again.");
    } finally {
      setMusicBusy(false);
    }
  }

  const changed = isChanged(scenes, original);
  const issues = useMemo(() => problems(scenes, project.photos.length), [scenes, project.photos.length]);
  const seconds = estimateSeconds(scenes);
  const length = lengthNote(seconds);

  async function approve() {
    if (busy || issues.length) return;
    setBusy("render");
    setProblem(null);
    try {
      let current = project;
      if (changed) current = await api.saveScript(project.id, project.script_revision, scenes);
      current = await api.render(project.id, current.script_revision, { voice, speed, captionStyle, musicVolume });
      onUpdated(current);
    } catch (e) {
      setProblem(e instanceof ApiError ? e.message : "Something went wrong. Please try again.");
      setBusy(null);
    }
  }

  async function rewrite() {
    setBusy("rewrite");
    setProblem(null);
    try {
      onUpdated(await api.writeScript(project.id));
    } catch (e) {
      setProblem(e instanceof ApiError ? e.message : "Something went wrong. Please try again.");
      setBusy(null);
      setConfirmRewrite(false);
    }
  }

  return (
    <div className="panel review">
      <header className="panel-head">
        <p className="eyebrow">Step 2 of 3</p>
        <h1>Review your script</h1>
        <p className="muted">
          Edit any line, change its photo, or reorder them. The video is only made when you approve.
        </p>
      </header>

      {project.warnings.length > 0 && (
        <div className="notice warn" role="note">
          <strong>Please double-check:</strong>
          <ul>
            {project.warnings.map((w) => (
              <li key={w}>{w}</li>
            ))}
          </ul>
        </div>
      )}

      <ol className="scenes">
        {scenes.map((scene, i) => (
          <li key={i} className="scene">
            <div className="scene-head">
              <span className="tag">{ROLE_LABEL[scene.role]}</span>
              <div className="scene-tools">
                <button type="button" className="icon-btn" disabled={i === 0} aria-label={`Move line ${i + 1} up`}
                  onClick={() => setScenes(moveScene(scenes, i, -1))}>↑</button>
                <button type="button" className="icon-btn" disabled={i === scenes.length - 1} aria-label={`Move line ${i + 1} down`}
                  onClick={() => setScenes(moveScene(scenes, i, 1))}>↓</button>
                <button type="button" className="icon-btn" disabled={scenes.length <= 1} aria-label={`Delete line ${i + 1}`}
                  onClick={() => setScenes(removeScene(scenes, i))}>✕</button>
              </div>
            </div>

            <label className="visually-hidden" htmlFor={`${id}-${i}`}>Line {i + 1}</label>
            <textarea id={`${id}-${i}`} rows={2} value={scene.voiceover}
              aria-invalid={!scene.voiceover.trim() || scene.voiceover.trim().length > MAX_SCENE_CHARS ? true : undefined}
              onChange={(e) => setScenes(setText(scenes, i, e.target.value))} />
            <div className="scene-foot">
              <div className="photo-pick" role="radiogroup" aria-label={`Photo for line ${i + 1}`}>
                {project.photos.map((p) => (
                  <button key={p.n} type="button" role="radio" aria-checked={scene.photo === p.n}
                    className={scene.photo === p.n ? "on" : ""} aria-label={`Photo ${p.n}`}
                    onClick={() => setScenes(setPhoto(scenes, i, p.n))}>
                    <img src={p.thumb_url} alt="" />
                  </button>
                ))}
              </div>
              <span className={`count${scene.voiceover.length > MAX_SCENE_CHARS ? " over" : ""}`}>
                {scene.voiceover.trim().length}/{MAX_SCENE_CHARS}
              </span>
            </div>
            <div className="add-between">
              <button type="button" className="btn btn-quiet btn-sm" disabled={scenes.length >= MAX_SCENES}
                onClick={() => setScenes(addScene(scenes, i))}>+ Add a line below</button>
            </div>
          </li>
        ))}
      </ol>

      <div className={`length ${length.ok ? "ok" : "warn"}`} role="status">{length.text}</div>

      <section className="voice-box" aria-label="Voice and look">
        <div className="field">
          <label htmlFor={`${id}-voice`}>Voice</label>
          <select id={`${id}-voice`} value={voice} onChange={(e) => setVoice(e.target.value)}>
            {(voices.length ? voices : [{ id: voice, description: voice }]).map((v) => (
              <option key={v.id} value={v.id}>{v.description}</option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor={`${id}-speed`}>Pace: {speed === 1 ? "natural" : speed < 1 ? "slower" : "faster"}</label>
          <input id={`${id}-speed`} type="range" min={0.8} max={1.2} step={0.05} value={speed}
            onChange={(e) => setSpeed(Number(e.target.value))} />
        </div>
        <div className="field">
          <label htmlFor={`${id}-captions`}>Captions</label>
          <select id={`${id}-captions`} value={captionStyle} onChange={(e) => setCaptionStyle(e.target.value)}>
            {(styles.length ? styles : [{ id: "bold", name: "Bold" }]).map((c) => (
              <option key={c.id} value={c.id}>{c.name}</option>
            ))}
          </select>
          {stylesLoaded && styles.length === 0 && (
            <p className="field-hint">Other caption styles aren't available. Restart the backend to get them.</p>
          )}
        </div>
        <div className="field music-field">
          <span className="field-label">Background music <span className="field-optional">(optional)</span></span>
          {music ? (
            <div className="music-row">
              <span className="music-name" title={music}>♪ {music}</span>
              <button type="button" className="btn btn-quiet btn-sm" disabled={musicBusy || busy !== null}
                onClick={() => void changeMusic(null)}>Remove</button>
            </div>
          ) : (
            <button type="button" className="btn btn-ghost btn-sm music-add" disabled={musicBusy || busy !== null}
              onClick={() => musicInput.current?.click()}>
              {musicBusy ? "Adding…" : "Add your own track"}
            </button>
          )}
          <input ref={musicInput} className="visually-hidden" type="file" accept="audio/*" tabIndex={-1}
            aria-label="Choose a music file"
            onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) void changeMusic(f); }} />
          {music ? (
            <>
              <label className="field-hint" htmlFor={`${id}-music-vol`}>Music volume</label>
              <input id={`${id}-music-vol`} type="range" min={0.05} max={0.5} step={0.01} value={musicVolume}
                onChange={(e) => setMusicVolume(Number(e.target.value))} />
            </>
          ) : (
            <p className="field-hint">MP3, WAV or M4A, at least 8 seconds. It lowers itself when the voice speaks.</p>
          )}
          {musicProblem && <p className="field-error" role="alert">{musicProblem}</p>}
        </div>
      </section>

      {issues.length > 0 && (
        <div className="notice error" role="alert">
          <ul>{issues.map((t) => <li key={t}>{t}</li>)}</ul>
        </div>
      )}
      {problem && <div className="notice error" role="alert">{problem}</div>}

      <div className="review-actions">
        <button className="btn btn-primary btn-lg" onClick={approve} disabled={busy !== null || issues.length > 0}>
          {busy === "render" ? <><span className="spinner" aria-hidden="true" /> Starting…</> : "Approve and make my video"}
        </button>
        {onBack && <button className="btn btn-ghost" onClick={onBack} disabled={busy !== null}>Back to my video</button>}
        {!confirmRewrite ? (
          <button className="btn btn-quiet" onClick={() => (changed ? setConfirmRewrite(true) : void rewrite())} disabled={busy !== null}>
            Write a new script
          </button>
        ) : (
          <span className="confirm">
            This replaces your edits.
            <button className="btn btn-danger btn-sm" onClick={rewrite} disabled={busy !== null}>
              {busy === "rewrite" ? "Starting…" : "Yes, write a new one"}
            </button>
            <button className="btn btn-quiet btn-sm" onClick={() => setConfirmRewrite(false)}>Keep mine</button>
          </span>
        )}
      </div>
      {changed && <p className="field-hint">You have unsaved edits. They are saved when you approve.</p>}
    </div>
  );
}
