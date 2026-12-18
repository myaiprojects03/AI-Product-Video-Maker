import { Link } from "react-router-dom";
import { useAuth } from "../auth";
import { Logo } from "../components/Logo";

function Arrow() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M5 12h14M13 6l6 6-6 6" />
    </svg>
  );
}

export default function Landing() {
  const { user } = useAuth();
  const start = user ? "/app" : "/signup";

  return (
    <div className="landing">
      <a className="skip-link" href="#main">Skip to content</a>

      <header className="nav-wrap">
        <div className="nav">
          <Logo />
          <nav className="nav-actions" aria-label="Account">
            {user ? (
              <Link className="btn btn-primary btn-sm" to="/app">Open the app</Link>
            ) : (
              <>
                <Link className="btn btn-ghost btn-sm" to="/login">Log in</Link>
                <Link className="btn btn-primary btn-sm" to="/signup">Sign up free</Link>
              </>
            )}
          </nav>
        </div>
      </header>

      <main id="main">
        <section className="hero">
          <p className="eyebrow">Photos in, video ad out</p>
          <h1>Turn product photos into a video ad.</h1>
          <p className="lede">
            Add a few photos and details. Get a script to approve, a voiceover, captions and a vertical
            video, ready to post.
          </p>
          <div className="hero-cta">
            <Link className="btn btn-primary btn-lg" to={start}>
              Make your first video <Arrow />
            </Link>
            <span className="fine">Free · runs on your computer · no card</span>
          </div>
        </section>
      </main>
    </div>
  );
}
