import {
  DEFAULT_IMPORT_LIMITS,
  fetchImportLimits,
  formatBytes,
  formatLimitsSummary,
  formatSelectionSummary,
  readSources,
} from "../services/source";
import { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  ArrowUpRight,
  FolderPlus,
  FolderLock,
  GitBranch,
  Plus,
  Search,
  LogOut,
  Layers3,
} from "lucide-react";
import {
  Badge,
  Brand,
  Dialog,
  Empty,
  Heading,
  Notice,
  useTask,
  Working,
} from "../components/UI";
import { api, errorText, keyStore, when } from "../services/api";
import type { ImportLimits, Project, Source } from "../types";

export default function Projects() {
  const [projects, set] = useState<Project[] | null>(null),
    [limits, setLimits] = useState<ImportLimits>(DEFAULT_IMPORT_LIMITS),
    [query, Q] = useState(""),
    [mode, M] = useState(""),
    [name, N] = useState(""),
    [repo, R] = useState(""),
    [stack, S] = useState(""),
    [files, F] = useState<Source[]>([]),
    [totalBytes, setTotalBytes] = useState(0),
    [excludedCount, setExcludedCount] = useState(0),
    [progress, setProgress] = useState(""),
    [error, E] = useState("");
  const task = useTask(),
    nav = useNavigate(),
    input = useRef<HTMLInputElement>(null);

  async function load() {
    set(await api<Project[]>("/projects"));
  }
  useEffect(() => {
    load().catch((e) => E(errorText(e)));
    fetchImportLimits()
      .then(setLimits)
      .catch(() => {});
  }, []);
  useEffect(() => {
    input.current?.setAttribute("webkitdirectory", "");
  }, [mode]);

  function open(m: string) {
    if (task.busy) return;
    task.clear();
    M(m);
    N(m === "demo" ? "Checkout API" : "");
    F([]);
    setTotalBytes(0);
    setExcludedCount(0);
    setProgress("");
    R("");
    S("");
  }

  async function readFolder(list: FileList | null) {
    F([]);
    setTotalBytes(0);
    setExcludedCount(0);
    setProgress("");
    try {
      const selected = await readSources(list, limits, setProgress);
      F(selected.files);
      setTotalBytes(selected.totalBytes);
      setExcludedCount(selected.excludedCount);
    } finally {
      setProgress("");
    }
  }

  async function create() {
    setProgress(
      mode === "github"
        ? "Connecting to GitHub and fetching eligible source files…"
        : mode === "upload"
          ? `Uploading ${files.length.toLocaleString()} files (${formatBytes(totalBytes)})…`
          : "Creating sample workspace…",
    );
    try {
      await api("/projects", { mode, name, repo, stack, files });
      await load();
      M("");
    } finally {
      setProgress("");
    }
  }

  const filtered = projects?.filter((p) =>
    (p.name + " " + p.repo).toLowerCase().includes(query.toLowerCase()),
  );

  return (
    <div>
      <div className="accessbar">
        <Brand />
        <button
          aria-label="Sign out"
          onClick={() =>
            task.act(async () => {
              await api("/auth/logout", {});
              keyStore.clear();
              nav("/auth/login");
            })
          }
        >
          <LogOut size={16} />
          Sign out
        </button>
      </div>
      <main className="projects">
        <Heading
          title="Your Security Projects"
          sub="Choose a project to open its security workspace."
          action={
            <button className="primary" onClick={() => open("upload")}>
              <Plus />
              Create project
            </button>
          }
        />
        <div className="toolbar">
          <div className="search">
            <Search size={16} />
            <input
              aria-label="Search projects"
              placeholder="Search projects…"
              value={query}
              onChange={(e) => Q(e.target.value)}
            />
          </div>
          <button onClick={() => open("github")}>
            <GitBranch />
            Connect repository
          </button>
          <button onClick={() => open("demo")}>
            <Layers3 />
            Try sample project
          </button>
        </div>
        <Notice value={error || (!mode ? task.error : "")} />
        {!projects && !error ? (
          <Working />
        ) : projects?.length === 0 ? (
          <section className="projectempty">
            <div className="folderart">
              <FolderLock />
            </div>
            <h2>No security projects yet</h2>
            <p>
              Connect a repository or bring a local folder to your first review.
            </p>
            <button className="primary" onClick={() => open("upload")}>
              <FolderPlus />
              Create your first project
            </button>
          </section>
        ) : (
          <div className="projectgrid">
            {filtered?.map((p) => (
              <article className="projectcard" key={p.id}>
                <div className="spread">
                  <FolderLock color="#49dfff" />
                  <Badge tone={p.demo ? "medium" : "low"}>
                    {p.demo ? "Sample project" : "Source snapshot"}
                  </Badge>
                </div>
                <h2>{p.name}</h2>
                <p>{p.config.stack}</p>
                <dl>
                  <dt>Source</dt>
                  <dd>{p.repo}</dd>
                  <dt>AI Review</dt>
                  <dd>
                    {p.aiReview
                      ? p.aiReview.score !== null
                        ? `Score ${p.aiReview.score} (${p.aiReview.count} findings · ${p.aiReview.provider} / ${p.aiReview.model}${p.aiReview.partial ? " · Partial review" : ""})`
                        : `${p.aiReview.status} (${p.aiReview.provider} / ${p.aiReview.model})`
                      : "Awaiting AI review"}
                  </dd>
                  <dt>Rule Scanner</dt>
                  <dd>
                    {p.last
                      ? `Scanner score ${p.last.score} (${p.last.count} findings · ${when(p.last.time)})`
                      : "Awaiting first scan"}
                  </dd>
                </dl>
                <Link className="btn primary" to={"/p/" + p.id + "/overview"}>
                  Open project <ArrowUpRight size={16} />
                </Link>
              </article>
            ))}
            {Boolean(projects?.length && !filtered?.length) && (
              <Empty title="No matching projects" />
            )}
          </div>
        )}
      </main>
      {mode && (
        <Dialog
          title={
            mode === "demo"
              ? "Open a sample project"
              : mode === "github"
                ? "Connect repository"
                : "Create project"
          }
          close={() => {
            if (task.busy) return;
            M("");
            task.clear();
          }}
        >
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void task.act(create);
            }}
          >
            <label>
              Project name
              <input
                required
                maxLength={64}
                disabled={task.busy}
                value={name}
                onChange={(e) => N(e.target.value)}
              />
            </label>
            {mode === "github" && (
              <label>
                Public GitHub repository
                <input
                  required
                  disabled={task.busy}
                  placeholder="owner/repository or https://github.com/owner/repository"
                  value={repo}
                  onChange={(e) => R(e.target.value)}
                />
                <small>Limits: {formatLimitsSummary(limits)}</small>
              </label>
            )}
            {mode === "upload" && (
              <label>
                Source folder
                <input
                  type="file"
                  ref={input}
                  multiple
                  disabled={task.busy}
                  onChange={(e) => {
                    const inputEl = e.currentTarget;
                    const l = inputEl.files;
                    void task.act(async () => {
                      try {
                        await readFolder(l);
                      } finally {
                        inputEl.value = "";
                      }
                    });
                  }}
                />
                <small>
                  {files.length
                    ? formatSelectionSummary(
                        files.length,
                        totalBytes,
                        excludedCount,
                        limits,
                      )
                    : formatLimitsSummary(limits)}
                </small>
              </label>
            )}
            {mode !== "demo" ? (
              <label>
                Technology stack
                <input
                  disabled={task.busy}
                  value={stack}
                  onChange={(e) => S(e.target.value)}
                  placeholder="React · Node.js"
                />
              </label>
            ) : (
              <p>
                Includes two sample source files and four illustrative
                incidents. Scanning runs against the included source.
              </p>
            )}
            {progress && <small role="status">{progress}</small>}
            <Notice value={task.error} />
            <button
              className="primary"
              disabled={task.busy || (mode === "upload" && !files.length)}
            >
              {task.busy ? progress || "Importing…" : "Create project"}
            </button>
          </form>
        </Dialog>
      )}
    </div>
  );
}
