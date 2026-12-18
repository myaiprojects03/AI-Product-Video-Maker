import { useEffect } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useAuth } from "../auth";
import { Logo } from "../components/Logo";
import NewProject from "../studio/NewProject";
import ProjectView, { statusLabel } from "../studio/ProjectView";
import { useProject, useProjects } from "../studio/hooks";

export default function Studio() {
  const { user, logOut } = useAuth();
  const { projectId } = useParams();
  const navigate = useNavigate();
  const list = useProjects();
  const current = useProject(projectId);
  const { refresh } = list;
  const status = current.project?.status;

  // keep the list's labels and order up to date as the open project moves along
  useEffect(() => {
    if (status) void refresh();
  }, [status, refresh]);

  return (
    <div className="studio">
      <a className="skip-link" href="#work">Skip to your work</a>
      <header className="studio-bar">
        <Logo to="/app" />
        <div className="studio-user">
          <span className="muted" title={user?.email}>{user?.name}</span>
          <button className="btn btn-ghost btn-sm" onClick={() => void logOut().then(() => navigate("/", { replace: true }))}>
            Log out
          </button>
        </div>
      </header>

      <div className="studio-body">
        <aside className="sidebar" aria-label="Your videos">
          <Link className="btn btn-primary" to="/app">+ New video</Link>
          <h2 className="side-title">Your videos</h2>
          {list.error && <div className="notice error" role="alert">{list.error}</div>}
          {list.projects === null && !list.error && <p className="muted small"><span className="spinner" aria-hidden="true" /> Loading…</p>}
          {list.projects?.length === 0 && <p className="muted small">Nothing yet. Make your first video.</p>}
          <ul className="project-list">
            {list.projects?.map((p) => (
              <li key={p.id}>
                <Link to={`/app/${p.id}`} aria-current={p.id === projectId ? "page" : undefined} className={p.id === projectId ? "on" : ""}>
                  {p.photos[0] ? <img src={p.photos[0].thumb_url} alt="" /> : <span className="no-thumb" />}
                  <span className="project-text">
                    <b>{p.brief.name}</b>
                    <small>{statusLabel(p)}</small>
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        </aside>

        <main id="work" className="work">
          {!projectId && (
            <NewProject
              onCreated={(p) => {
                void refresh();
                navigate(`/app/${p.id}`);
              }}
            />
          )}
          {projectId && current.missing && (
            <div className="panel center">
              <h1>We can't find that video</h1>
              <p className="muted">It may have been deleted.</p>
              <Link className="btn btn-primary" to="/app">Make a new video</Link>
            </div>
          )}
          {projectId && !current.missing && current.error && !current.project && (
            <div className="panel center">
              <div className="notice error" role="alert">{current.error}</div>
              <button className="btn btn-ghost" onClick={() => void current.reload()}>Try again</button>
            </div>
          )}
          {projectId && !current.missing && !current.project && !current.error && (
            <div className="panel center" role="status"><span className="spinner big" aria-hidden="true" /></div>
          )}
          {current.project && (
            <ProjectView
              key={current.project.id}
              project={current.project}
              onChange={current.setProject}
              onDeleted={() => {
                void refresh();
                navigate("/app", { replace: true });
              }}
            />
          )}
        </main>
      </div>
    </div>
  );
}
