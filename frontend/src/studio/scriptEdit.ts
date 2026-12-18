/** The small rules for editing a script on the review screen. No React in here, so they are easy to test. */

import type { Role, Scene } from "../api";

export const MAX_SCENES = 8;
export const MAX_SCENE_CHARS = 400;
export const WORDS_PER_SECOND = 2.8; // matches the backend's estimate

/** The first line is the hook, the last is the call to action, and the rest are benefits. */
export function normalizeRoles(scenes: Scene[]): Scene[] {
  return scenes.map((s, i) => {
    const role: Role = i === 0 ? "hook" : i === scenes.length - 1 ? "cta" : "benefit";
    return s.role === role ? s : { ...s, role };
  });
}

export function moveScene(scenes: Scene[], index: number, by: -1 | 1): Scene[] {
  const to = index + by;
  if (to < 0 || to >= scenes.length) return scenes;
  const copy = [...scenes];
  [copy[index], copy[to]] = [copy[to], copy[index]];
  return normalizeRoles(copy);
}

export function removeScene(scenes: Scene[], index: number): Scene[] {
  if (scenes.length <= 1) return scenes;
  return normalizeRoles(scenes.filter((_, i) => i !== index));
}

/** Adds an empty line after `index`, showing the same photo as the line before it. */
export function addScene(scenes: Scene[], index: number): Scene[] {
  if (scenes.length >= MAX_SCENES) return scenes;
  const copy = [...scenes];
  copy.splice(index + 1, 0, { role: "benefit", voiceover: "", photo: scenes[index]?.photo ?? 1 });
  return normalizeRoles(copy);
}

export function setText(scenes: Scene[], index: number, voiceover: string): Scene[] {
  return scenes.map((s, i) => (i === index ? { ...s, voiceover } : s));
}

export function setPhoto(scenes: Scene[], index: number, photo: number): Scene[] {
  return scenes.map((s, i) => (i === index ? { ...s, photo } : s));
}

export function wordCount(scenes: Scene[]): number {
  return scenes.reduce((n, s) => n + s.voiceover.split(/\s+/).filter(Boolean).length, 0);
}

export function estimateSeconds(scenes: Scene[]): number {
  return Math.round(wordCount(scenes) / WORDS_PER_SECOND);
}

export function isChanged(a: Scene[], b: Scene[]): boolean {
  return (
    a.length !== b.length ||
    a.some((s, i) => s.photo !== b[i].photo || s.role !== b[i].role || s.voiceover.trim() !== b[i].voiceover.trim())
  );
}

/** One plain sentence per problem that would stop the script being saved. Empty means fine. */
export function problems(scenes: Scene[], photoCount: number): string[] {
  const found: string[] = [];
  scenes.forEach((s, i) => {
    const text = s.voiceover.trim();
    if (!text) found.push(`Line ${i + 1} is empty. Write something, or remove the line.`);
    else if (text.length > MAX_SCENE_CHARS)
      found.push(`Line ${i + 1} is too long (${text.length} of ${MAX_SCENE_CHARS} characters).`);
    if (s.photo < 1 || s.photo > photoCount) found.push(`Line ${i + 1} needs a photo.`);
  });
  return found;
}

export function lengthNote(seconds: number): { text: string; ok: boolean } {
  if (seconds < 15) return { text: `About ${seconds} seconds. Ads work best at 15 to 30.`, ok: false };
  if (seconds > 30) return { text: `About ${seconds} seconds. Ads work best at 15 to 30.`, ok: false };
  return { text: `About ${seconds} seconds. A good length.`, ok: true };
}

export const ROLE_LABEL: Record<Role, string> = { hook: "Hook", benefit: "Benefit", cta: "Call to action" };
