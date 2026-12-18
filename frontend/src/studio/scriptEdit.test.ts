import { describe, expect, it } from "vitest";
import type { Scene } from "../api";
import {
  MAX_SCENES,
  addScene,
  estimateSeconds,
  isChanged,
  lengthNote,
  moveScene,
  normalizeRoles,
  problems,
  removeScene,
  setPhoto,
  setText,
  wordCount,
} from "./scriptEdit";

const S = (voiceover: string, photo = 1, role: Scene["role"] = "benefit"): Scene => ({ role, voiceover, photo });
const three = () => [S("one", 1, "hook"), S("two", 2), S("three", 1, "cta")];
const roles = (s: Scene[]) => s.map((x) => x.role);
const texts = (s: Scene[]) => s.map((x) => x.voiceover);

describe("roles follow position", () => {
  it("first is the hook, last is the call to action, the rest are benefits", () => {
    expect(roles(normalizeRoles([S("a"), S("b"), S("c"), S("d")]))).toEqual(["hook", "benefit", "benefit", "cta"]);
  });
  it("a single line is the hook", () => {
    expect(roles(normalizeRoles([S("a", 1, "cta")]))).toEqual(["hook"]);
  });
});

describe("moving, adding and removing lines", () => {
  it("moves a line and re-labels the roles", () => {
    const moved = moveScene(three(), 2, -1);
    expect(texts(moved)).toEqual(["one", "three", "two"]);
    expect(roles(moved)).toEqual(["hook", "benefit", "cta"]);
  });
  it("does nothing at the ends", () => {
    const s = three();
    expect(moveScene(s, 0, -1)).toBe(s);
    expect(moveScene(s, 2, 1)).toBe(s);
  });
  it("does not change the list it was given", () => {
    const s = three();
    moveScene(s, 0, 1);
    addScene(s, 0);
    removeScene(s, 1);
    expect(texts(s)).toEqual(["one", "two", "three"]);
  });
  it("adds an empty line after the chosen one, with the same photo", () => {
    const added = addScene(three(), 1);
    expect(texts(added)).toEqual(["one", "two", "", "three"]);
    expect(added[2].photo).toBe(2);
  });
  it("won't add past the limit", () => {
    let s = three();
    for (let i = 0; i < 20; i++) s = addScene(s, 0);
    expect(s).toHaveLength(MAX_SCENES);
  });
  it("removes a line but never the last one", () => {
    expect(texts(removeScene(three(), 1))).toEqual(["one", "three"]);
    const one = [S("only")];
    expect(removeScene(one, 0)).toBe(one);
  });
  it("removing the last line makes the one before it the call to action", () => {
    expect(roles(removeScene(three(), 2))).toEqual(["hook", "cta"]);
  });
});

describe("editing", () => {
  it("changes only the chosen line", () => {
    expect(texts(setText(three(), 1, "new"))).toEqual(["one", "new", "three"]);
    expect(setPhoto(three(), 0, 2).map((s) => s.photo)).toEqual([2, 2, 1]);
  });
  it("notices real changes but not stray spaces", () => {
    expect(isChanged(three(), three())).toBe(false);
    expect(isChanged(three(), setText(three(), 0, "  one  "))).toBe(false);
    expect(isChanged(three(), setText(three(), 0, "uno"))).toBe(true);
    expect(isChanged(three(), setPhoto(three(), 1, 1))).toBe(true);
    expect(isChanged(three(), three().slice(1))).toBe(true);
  });
});

describe("length", () => {
  it("counts words across lines, ignoring extra spaces", () => {
    expect(wordCount([S("a  b c"), S(" d "), S("")])).toBe(4);
  });
  it("estimates seconds at the voice's real pace", () => {
    expect(estimateSeconds([S("word ".repeat(56))])).toBe(20);
  });
  it("says when it is too short or too long", () => {
    expect(lengthNote(10).ok).toBe(false);
    expect(lengthNote(20).ok).toBe(true);
    expect(lengthNote(31).ok).toBe(false);
  });
});

describe("problems that block saving", () => {
  it("accepts a good script", () => {
    expect(problems(three(), 2)).toEqual([]);
  });
  it("names the empty and the too-long lines", () => {
    const found = problems([S("ok"), S("   "), S("x".repeat(401))], 2);
    expect(found).toHaveLength(2);
    expect(found[0]).toContain("Line 2");
    expect(found[1]).toContain("Line 3");
  });
  it("catches a photo that doesn't exist", () => {
    expect(problems([S("ok", 3)], 2)[0]).toContain("photo");
  });
});
