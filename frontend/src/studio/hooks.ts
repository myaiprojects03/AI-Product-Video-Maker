import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, BUSY, api, type Project } from "../api";

const POLL_MS = 1500;

/** Loads one project and keeps it fresh while it is busy (writing a script or making a video). */
export function useProject(id: string | undefined) {
  const [project, setProject] = useState<Project | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [missing, setMissing] = useState(false);
  const latest = useRef(id);
  latest.current = id;

  const load = useCallback(async () => {
    if (!id) return;
    try {
      const p = await api.getProject(id);
      if (latest.current === id) {
        setProject(p);
        setError(null);
      }
    } catch (e) {
      if (latest.current !== id) return;
      if (e instanceof ApiError && e.status === 404) setMissing(true);
      else setError(e instanceof Error ? e.message : "Couldn't load this video.");
    }
  }, [id]);

  useEffect(() => {
    setProject(null);
    setError(null);
    setMissing(false);
    void load();
  }, [load]);

  const busy = project ? BUSY.has(project.status) : false;
  useEffect(() => {
    if (!busy && !error) return;
    const t = setInterval(() => void load(), POLL_MS);
    return () => clearInterval(t);
  }, [busy, error, load]);

  return { project: project && project.id === id ? project : null, setProject, error, missing, reload: load };
}

/** The list of everything this person has made. */
export function useProjects() {
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      setProjects(await api.listProjects());
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't load your videos.");
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  return { projects, error, refresh };
}
