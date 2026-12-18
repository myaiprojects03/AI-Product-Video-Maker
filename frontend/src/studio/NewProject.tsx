import { useEffect, useId, useMemo, useRef, useState, type DragEvent, type FormEvent } from "react";
import { ApiError, api, type Brief, type Project } from "../api";

export const MAX_PHOTOS = 10;
export const MAX_PHOTO_MB = 25;

/** Turns what was typed into the brief the backend expects. Exported for tests. */
export function buildBrief(f: {
  name: string;
  features: string;
  price: string;
  description: string;
  audience: string;
  tone: string;
  cta: string;
}): Brief {
  return {
    name: f.name.trim(),
    features: f.features
      .split("\n")
      .map((l) => l.replace(/^[\s\-*•]+/, "").trim())
      .filter(Boolean),
    description: f.description.trim(),
    price: f.price.trim(),
    audience: f.audience.trim(),
    tone: f.tone.trim(),
    cta: f.cta.trim(),
  };
}

/** Why a set of photos can't be used, or null. Exported for tests. */
export function photoProblem(files: File[]): string | null {
  if (files.length > MAX_PHOTOS) return `Please use at most ${MAX_PHOTOS} photos.`;
  const big = files.find((f) => f.size > MAX_PHOTO_MB * 1024 * 1024);
  if (big) return `${big.name} is larger than ${MAX_PHOTO_MB} MB.`;
  return null;
}

type Errors = Partial<Record<"name" | "features" | "photos", string>>;

export function validate(brief: Brief, files: File[]): Errors {
  const e: Errors = {};
  if (!brief.name) e.name = "Please enter the product's name.";
  if (!brief.features.length) e.features = "Add at least one feature, one per line.";
  else if (brief.features.length > 15) e.features = "That's a lot. Keep it to your 15 best features.";
  if (!files.length) e.photos = "Add at least one photo.";
  else e.photos = photoProblem(files) ?? undefined;
  return Object.fromEntries(Object.entries(e).filter(([, v]) => v)) as Errors;
}

function Previews({ files, onRemove }: { files: File[]; onRemove: (i: number) => void }) {
  const urls = useMemo(() => files.map((f) => URL.createObjectURL(f)), [files]);
  useEffect(() => () => urls.forEach((u) => URL.revokeObjectURL(u)), [urls]);
  if (!files.length) return null;
  return (
    <ul className="previews" aria-label="Chosen photos">
      {files.map((f, i) => (
        <li key={`${f.name}-${f.size}-${i}`}>
          <img src={urls[i]} alt={`Photo ${i + 1}: ${f.name}`} />
          <button type="button" className="remove" onClick={() => onRemove(i)} aria-label={`Remove photo ${i + 1}`}>
            ×
          </button>
        </li>
      ))}
    </ul>
  );
}

export default function NewProject({ onCreated }: { onCreated: (p: Project) => void }) {
  const [form, setForm] = useState({ name: "", features: "", price: "", description: "", audience: "", tone: "", cta: "" });
  const [files, setFiles] = useState<File[]>([]);
  const [errors, setErrors] = useState<Errors>({});
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [over, setOver] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const id = useId();
  const set = (k: keyof typeof form) => (v: string) => setForm((f) => ({ ...f, [k]: v }));

  function addFiles(list: FileList | File[]) {
    const images = Array.from(list).filter((f) => f.type.startsWith("image/"));
    const skipped = Array.from(list).length - images.length;
    setFiles((cur) => [...cur, ...images]);
    setErrors((e) => ({ ...e, photos: undefined }));
    setProblem(skipped ? `${skipped} file${skipped > 1 ? "s were" : " was"} skipped because it isn't a picture.` : null);
  }

  function onDrop(e: DragEvent) {
    e.preventDefault();
    setOver(false);
    if (e.dataTransfer.files.length) addFiles(e.dataTransfer.files);
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    const brief = buildBrief(form);
    const found = validate(brief, files);
    setErrors(found);
    setProblem(null);
    if (Object.keys(found).length) return;
    setBusy(true);
    try {
      let project = await api.createProject(brief, files);
      try {
        project = await api.writeScript(project.id); // start writing right away
      } catch {
        /* the project exists; the next screen offers to try again */
      }
      onCreated(project);
    } catch (err) {
      setProblem(err instanceof ApiError ? err.message : "Something went wrong. Please try again.");
      setBusy(false);
    }
  }

  return (
    <form className="panel new-project" onSubmit={submit} noValidate>
      <header className="panel-head">
        <p className="eyebrow">New video</p>
        <h1>Tell us about your product</h1>
        <p className="muted">We use this to write your script. Only mention things that are true.</p>
      </header>

      <div className="field">
        <label htmlFor={`${id}-name`}>Product name</label>
        <input id={`${id}-name`} type="text" value={form.name} maxLength={120} placeholder="Ember Mug"
          aria-invalid={errors.name ? true : undefined} onChange={(e) => set("name")(e.target.value)} />
        {errors.name && <p className="field-error">{errors.name}</p>}
      </div>

      <div className="field">
        <label htmlFor={`${id}-features`}>Key features</label>
        <textarea id={`${id}-features`} rows={4} value={form.features}
          placeholder={"Keeps drinks hot for 8 hours\nLeak-proof lid\nFits most cup holders"}
          aria-invalid={errors.features ? true : undefined} onChange={(e) => set("features")(e.target.value)} />
        {errors.features ? <p className="field-error">{errors.features}</p> : <p className="field-hint">One per line.</p>}
      </div>

      <div className="field">
        <span className="field-label" id={`${id}-photos`}>Photos</span>
        <div
          className={`dropzone${over ? " over" : ""}`}
          onDragOver={(e) => { e.preventDefault(); setOver(true); }}
          onDragLeave={() => setOver(false)}
          onDrop={onDrop}
        >
          <p>Drag photos here, or</p>
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => input.current?.click()}>
            Choose photos
          </button>
          <p className="field-hint">Up to {MAX_PHOTOS} photos, at least 600 pixels wide. The first photos are used most.</p>
          <input ref={input} className="visually-hidden" type="file" accept="image/*" multiple tabIndex={-1}
            aria-labelledby={`${id}-photos`}
            onChange={(e) => { if (e.target.files) addFiles(e.target.files); e.target.value = ""; }} />
        </div>
        <Previews files={files} onRemove={(i) => setFiles((cur) => cur.filter((_, k) => k !== i))} />
        {errors.photos && <p className="field-error">{errors.photos}</p>}
      </div>

      <div className="row-2">
        <div className="field">
          <label htmlFor={`${id}-price`}>Price <span className="field-optional">(optional)</span></label>
          <input id={`${id}-price`} type="text" inputMode="decimal" value={form.price} maxLength={60}
            placeholder="$34.99" onChange={(e) => set("price")(e.target.value)} />
          <p className="field-hint">US dollars only.</p>
        </div>
        <div className="field">
          <label htmlFor={`${id}-tone`}>Tone <span className="field-optional">(optional)</span></label>
          <input id={`${id}-tone`} type="text" value={form.tone} maxLength={100}
            placeholder="Warm and friendly" onChange={(e) => set("tone")(e.target.value)} />
        </div>
      </div>

      <div className="field">
        <label htmlFor={`${id}-audience`}>Who is it for? <span className="field-optional">(optional)</span></label>
        <input id={`${id}-audience`} type="text" value={form.audience} maxLength={300}
          placeholder="Commuters who drink coffee on the go" onChange={(e) => set("audience")(e.target.value)} />
      </div>

      <div className="field">
        <label htmlFor={`${id}-desc`}>Anything else we should know? <span className="field-optional">(optional)</span></label>
        <textarea id={`${id}-desc`} rows={3} value={form.description} maxLength={2000}
          onChange={(e) => set("description")(e.target.value)} />
      </div>

      <div className="field">
        <label htmlFor={`${id}-cta`}>Call to action <span className="field-optional">(optional)</span></label>
        <input id={`${id}-cta`} type="text" value={form.cta} maxLength={200}
          placeholder="Order today at embermug.example" onChange={(e) => set("cta")(e.target.value)} />
      </div>

      {problem && <div className="notice error" role="alert">{problem}</div>}

      <div className="form-actions">
        <button className="btn btn-primary btn-lg" type="submit" disabled={busy}>
          {busy ? <><span className="spinner" aria-hidden="true" /> Uploading…</> : "Write my script"}
        </button>
        <span className="field-hint">You'll review the script before any video is made.</span>
      </div>
    </form>
  );
}
