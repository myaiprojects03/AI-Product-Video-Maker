import { useId, useState, type FormEvent } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { ApiError } from "../api";
import { useAuth } from "../auth";
import { Logo } from "../components/Logo";

const EMAIL = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;
export const MIN_PASSWORD = 8;

/** Plain-language problems with what was typed, or null if it looks fine. Exported for tests. */
export function checkAuthForm(
  mode: "login" | "signup",
  f: { name: string; email: string; password: string },
): Partial<Record<"name" | "email" | "password", string>> {
  const errors: Partial<Record<"name" | "email" | "password", string>> = {};
  if (mode === "signup" && !f.name.trim()) errors.name = "Please enter your name.";
  if (!EMAIL.test(f.email.trim())) errors.email = "That doesn't look like an email address.";
  if (!f.password) errors.password = "Please enter your password.";
  else if (mode === "signup" && f.password.length < MIN_PASSWORD)
    errors.password = `Use at least ${MIN_PASSWORD} characters.`;
  return errors;
}

function Field(props: {
  label: string;
  type?: string;
  value: string;
  onChange: (v: string) => void;
  error?: string;
  autoComplete: string;
  hint?: string;
  autoFocus?: boolean;
}) {
  const id = useId();
  const note = `${id}-note`;
  const [shown, setShown] = useState(false);
  const secret = props.type === "password";
  const input = (
    <input
      id={id}
      type={secret && shown ? "text" : (props.type ?? "text")}
      value={props.value}
      autoComplete={props.autoComplete}
      autoFocus={props.autoFocus}
      autoCapitalize={secret ? "none" : undefined}
      spellCheck={secret ? false : undefined}
      aria-invalid={props.error ? true : undefined}
      aria-describedby={props.error || props.hint ? note : undefined}
      onChange={(e) => props.onChange(e.target.value)}
    />
  );
  return (
    <div className="field">
      <label htmlFor={id}>{props.label}</label>
      {secret ? (
        <div className="password-wrap">
          {input}
          <button
            type="button"
            className="reveal"
            aria-pressed={shown}
            aria-label={shown ? "Hide password" : "Show password"}
            onClick={() => setShown((v) => !v)}
          >
            {shown ? "Hide" : "Show"}
          </button>
        </div>
      ) : (
        input
      )}
      {(props.error || props.hint) && (
        <p id={note} className={props.error ? "field-error" : "field-hint"}>
          {props.error ?? props.hint}
        </p>
      )}
    </div>
  );
}

function AuthForm({ mode }: { mode: "login" | "signup" }) {
  const { logIn, signUp } = useAuth();
  const navigate = useNavigate();
  const from = (useLocation().state as { from?: string } | null)?.from;
  const [form, setForm] = useState({ name: "", email: "", password: "" });
  const [errors, setErrors] = useState<ReturnType<typeof checkAuthForm>>({});
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const signup = mode === "signup";
  const set = (key: keyof typeof form) => (v: string) => setForm((f) => ({ ...f, [key]: v }));

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    const found = checkAuthForm(mode, form);
    setErrors(found);
    setProblem(null);
    if (Object.keys(found).length) return;
    setBusy(true);
    try {
      if (signup) await signUp(form.name, form.email, form.password);
      else await logIn(form.email, form.password);
      navigate(from && from.startsWith("/app") ? from : "/app", { replace: true });
    } catch (err) {
      setProblem(err instanceof ApiError ? err.message : "Something went wrong. Please try again.");
      setBusy(false);
    }
  }

  return (
    <div className="auth-page">
      <div className="auth-top">
        <Logo />
      </div>
      <main className="auth-card" id="main">
        <h1>{signup ? "Create your account" : "Welcome back"}</h1>
        <p className="auth-sub">
          {signup ? "Make your first product video in a few minutes." : "Log in to make and manage your videos."}
        </p>

        <form onSubmit={submit} noValidate>
          {signup && (
            <Field label="Your name" value={form.name} onChange={set("name")} error={errors.name} autoComplete="name" autoFocus />
          )}
          <Field
            label="Email"
            type="email"
            value={form.email}
            onChange={set("email")}
            error={errors.email}
            autoComplete={signup ? "email" : "username"}
            autoFocus={!signup}
          />
          <Field
            label="Password"
            type="password"
            value={form.password}
            onChange={set("password")}
            error={errors.password}
            autoComplete={signup ? "new-password" : "current-password"}
            hint={signup && !errors.password ? `At least ${MIN_PASSWORD} characters.` : undefined}
          />
          {problem && (
            <div className="notice error" role="alert">
              {problem}
            </div>
          )}
          <button className="btn btn-primary btn-lg auth-submit" type="submit" disabled={busy}>
            {busy ? (
              <>
                <span className="spinner" aria-hidden="true" /> {signup ? "Creating account…" : "Logging in…"}
              </>
            ) : signup ? (
              "Create account"
            ) : (
              "Log in"
            )}
          </button>
        </form>

        <p className="auth-switch">
          {signup ? (
            <>
              Already have an account? <Link to="/login" state={{ from }}>Log in</Link>
            </>
          ) : (
            <>
              New here? <Link to="/signup" state={{ from }}>Create an account</Link>
            </>
          )}
        </p>
        {signup && (
          <p className="auth-fine">
            Your account lives on this computer only. There is no email recovery, so keep your password safe.
          </p>
        )}
      </main>
    </div>
  );
}

export const LogIn = () => <AuthForm mode="login" />;
export const SignUp = () => <AuthForm mode="signup" />;
