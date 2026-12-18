import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { ApiError, api } from "../api";
import { AuthProvider } from "../auth";
import { buildBrief, photoProblem, validate } from "../studio/NewProject";
import { checkAuthForm } from "./AuthPages";

const USER = { id: "u1", name: "Sam Lee", email: "sam@example.com" };

function mountAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <AuthProvider>
        <App />
      </AuthProvider>
    </MemoryRouter>,
  );
}

function fetchReturning(routes: Record<string, () => { status?: number; body?: unknown }>) {
  const calls: { url: string; init?: RequestInit }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      calls.push({ url, init });
      const handler = routes[`${init?.method ?? "GET"} ${url}`];
      if (!handler) throw new Error(`unexpected request: ${init?.method ?? "GET"} ${url}`);
      const { status = 200, body } = handler();
      return new Response(status === 204 ? null : JSON.stringify(body ?? {}), { status });
    }),
  );
  return calls;
}

beforeEach(() => window.scrollTo = vi.fn() as never);
afterEach(() => vi.unstubAllGlobals());

describe("form checks", () => {
  it("log-in needs an email and a password", () => {
    expect(checkAuthForm("login", { name: "", email: "x", password: "" })).toEqual({
      email: expect.stringContaining("email"),
      password: expect.stringContaining("password"),
    });
    expect(checkAuthForm("login", { name: "", email: "a@b.co", password: "x" })).toEqual({});
  });
  it("sign-up also needs a name and a long enough password", () => {
    const e = checkAuthForm("signup", { name: " ", email: "a@b.co", password: "short" });
    expect(Object.keys(e).sort()).toEqual(["name", "password"]);
    expect(checkAuthForm("signup", { name: "Sam", email: "a@b.co", password: "long-enough" })).toEqual({});
  });
});

describe("product details", () => {
  const form = { name: " Ember Mug ", features: "- Keeps heat\n\n  * Leak-proof lid \n", price: " $34.99", description: "", audience: "", tone: "", cta: "" };
  it("cleans the typed text into a brief", () => {
    const b = buildBrief(form);
    expect(b.name).toBe("Ember Mug");
    expect(b.features).toEqual(["Keeps heat", "Leak-proof lid"]);
    expect(b.price).toBe("$34.99");
  });
  const photo = (size = 10) => new File([new Uint8Array(size)], "p.jpg", { type: "image/jpeg" });
  it("asks for what is missing", () => {
    expect(Object.keys(validate(buildBrief({ ...form, name: "", features: "" }), []))).toEqual(["name", "features", "photos"]);
    expect(validate(buildBrief(form), [photo()])).toEqual({});
  });
  it("limits photos by count and size", () => {
    expect(photoProblem(Array.from({ length: 11 }, () => photo()))).toContain("at most 10");
    expect(photoProblem([photo(26 * 1024 * 1024)])).toContain("25 MB");
    expect(photoProblem([photo()])).toBeNull();
  });
});

describe("talking to the server", () => {
  it("turns a server message into an error the person can read", async () => {
    fetchReturning({ "POST /api/auth/login": () => ({ status: 401, body: { detail: "That email and password don't match." } }) });
    await expect(api.logIn("a@b.co", "x")).rejects.toMatchObject({ message: "That email and password don't match.", status: 401 });
  });
  it("explains when the server can't be reached", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("failed"); }));
    await expect(api.listProjects()).rejects.toThrow(/Can't reach the server/);
  });
  it("says the backend isn't running when the dev server can't reach it (502)", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response("", { status: 502 })));
    const err = await api.signUp("A", "a@b.co", "password1").catch((e) => e);
    expect(err.message).toMatch(/Start the backend/);
    expect(err.message).not.toMatch(/502/);
  });
  it("falls back to a plain sentence when the reply isn't JSON", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response("<html>boom</html>", { status: 500 })));
    const err = await api.listProjects().catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err.message).toMatch(/Something went wrong/);
  });
});

describe("the pages", () => {
  it("shows the landing page to a visitor, with log-in and sign-up and no dropdowns", async () => {
    fetchReturning({ "GET /api/auth/me": () => ({ status: 401, body: { detail: "Please log in." } }) });
    mountAt("/");
    expect(await screen.findByRole("heading", { level: 1, name: /video ad/i })).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: /log in/i })[0]).toHaveAttribute("href", "/login");
    expect(screen.getAllByRole("link", { name: /sign up free/i })[0]).toHaveAttribute("href", "/signup");
    expect(document.querySelector("select, details, [aria-haspopup]")).toBeNull();
  });

  it("sends a visitor who opens the app to log in first", async () => {
    fetchReturning({ "GET /api/auth/me": () => ({ status: 401, body: { detail: "Please log in." } }) });
    mountAt("/app");
    expect(await screen.findByRole("heading", { name: /welcome back/i })).toBeInTheDocument();
  });

  it("logs in and lands on the app, ready to make a video", async () => {
    let loggedIn = false;
    const calls = fetchReturning({
      "GET /api/auth/me": () => (loggedIn ? { body: USER } : { status: 401, body: { detail: "no" } }),
      "POST /api/auth/login": () => { loggedIn = true; return { body: USER }; },
      "GET /api/projects": () => ({ body: [] }),
    });
    mountAt("/login");
    await userEvent.type(await screen.findByLabelText("Email"), "sam@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "a-long-enough-password");
    await userEvent.click(screen.getByRole("button", { name: "Log in" }));
    expect(await screen.findByRole("heading", { name: /tell us about your product/i })).toBeInTheDocument();
    expect(screen.getByText("Sam Lee")).toBeInTheDocument();
    const login = calls.find((c) => c.url === "/api/auth/login")!;
    expect(JSON.parse(login.init!.body as string)).toEqual({ email: "sam@example.com", password: "a-long-enough-password" });
  });

  it("shows the server's reason when the password is wrong, and stays on the page", async () => {
    fetchReturning({
      "GET /api/auth/me": () => ({ status: 401, body: { detail: "no" } }),
      "POST /api/auth/login": () => ({ status: 401, body: { detail: "That email and password don't match." } }),
    });
    mountAt("/login");
    await userEvent.type(await screen.findByLabelText("Email"), "sam@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "wrong-password");
    await userEvent.click(screen.getByRole("button", { name: "Log in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("That email and password don't match.");
    expect(screen.getByRole("button", { name: "Log in" })).toBeEnabled();
  });

  it("can show and hide the password", async () => {
    fetchReturning({ "GET /api/auth/me": () => ({ status: 401, body: { detail: "no" } }) });
    mountAt("/signup");
    const box = await screen.findByLabelText("Password");
    await userEvent.type(box, "secret-words");
    expect(box).toHaveAttribute("type", "password");
    await userEvent.click(screen.getByRole("button", { name: "Show password" }));
    expect(box).toHaveAttribute("type", "text");
    expect(box).toHaveValue("secret-words");
    await userEvent.click(screen.getByRole("button", { name: "Hide password" }));
    expect(box).toHaveAttribute("type", "password");
  });

  it("checks the sign-up form before bothering the server", async () => {
    const calls = fetchReturning({ "GET /api/auth/me": () => ({ status: 401, body: { detail: "no" } }) });
    mountAt("/signup");
    await userEvent.click(await screen.findByRole("button", { name: "Create account" }));
    expect(await screen.findByText("Please enter your name.")).toBeInTheDocument();
    expect(screen.getByText(/doesn't look like an email/)).toBeInTheDocument();
    expect(calls.filter((c) => c.url.includes("signup"))).toHaveLength(0);
  });

  it("sends a logged-in person away from the log-in page", async () => {
    fetchReturning({ "GET /api/auth/me": () => ({ body: USER }), "GET /api/projects": () => ({ body: [] }) });
    mountAt("/login");
    await waitFor(() => expect(screen.getByRole("heading", { name: /tell us about your product/i })).toBeInTheDocument());
  });

  it("logs out if the session ends while using the app", async () => {
    let alive = true;
    fetchReturning({
      "GET /api/auth/me": () => ({ body: USER }),
      "GET /api/projects": () => (alive ? { body: [] } : { status: 401, body: { detail: "Please log in to continue." } }),
    });
    mountAt("/app");
    await screen.findByRole("heading", { name: /tell us about your product/i });
    alive = false;
    await api.listProjects().catch(() => undefined);
    expect(await screen.findByRole("heading", { name: /welcome back/i })).toBeInTheDocument();
  });
});
