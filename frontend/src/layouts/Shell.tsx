import { useCallback, useEffect, useRef, useState } from "react";
import {
  Link,
  NavLink,
  Outlet,
  useLocation,
  useNavigate,
  useParams,
} from "react-router-dom";
import {
  Activity,
  Braces,
  ChevronRight,
  Clock3,
  FolderKanban,
  Globe2,
  LayoutDashboard,
  LogOut,
  Menu,
  Settings2,
  Sparkles,
  TerminalSquare,
  X,
} from "lucide-react";
import type { AiReview, Workspace, User } from "../types";
import { api, errorText, keyStore } from "../services/api";
import { Badge, Brand, Notice, Working } from "../components/UI";
export const pages = [
  ["overview", "Overview", LayoutDashboard],
  ["code", "Code Security", Braces],
  ["monitor", "Live Threat Monitor", Activity],
  ["map", "Attack Map", Globe2],
  ["assistant", "AI Security Assistant", Sparkles],
  ["terminal", "Terminal", TerminalSquare],
  ["history", "Scan History", Clock3],
  ["settings", "Settings", Settings2],
] as const;
export default function Shell({ user }: { user: User }) {
  const { id } = useParams(),
    base = "/p/" + id,
    nav = useNavigate(),
    loc = useLocation();
  const [data, D] = useState<Workspace | null>(null),
    [err, E] = useState(""),
    [open, O] = useState(false),
    [msg, M] = useState(""),
    [reviewBusy, setReviewBusy] = useState(false),
    [reviewError, setReviewError] = useState("");
  const reviewPollRef = useRef<number | null>(null);
  const refresh = useCallback(async () => {
    const r = await api<Workspace>(base);
    D(r);
    E("");
  }, [base]);
  useEffect(() => {
    D(null);
    setReviewError("");
    setReviewBusy(false);
    refresh().catch((e) => E(errorText(e)));
  }, [refresh]);
  useEffect(() => O(false), [loc.pathname]);
  useEffect(() => {
    if (!msg) return;
    const t = setTimeout(() => M(""), 4500);
    return () => clearTimeout(t);
  }, [msg]);

  const pollReviewUntilDone = useCallback(
    async (reviewId: number): Promise<AiReview | null> => {
      if (reviewPollRef.current !== null) {
        window.clearTimeout(reviewPollRef.current);
        reviewPollRef.current = null;
      }
      setReviewBusy(true);
      try {
        while (true) {
          const latest = await api<AiReview>(base + "/reviews/" + reviewId);
          D((prev) => (prev ? { ...prev, review: latest } : prev));
          if (latest.status !== "running") {
            await refresh();
            if (latest.status === "failed") {
              setReviewError(
                latest.error || "AI review failed. Check model settings and retry.",
              );
            } else {
              setReviewError("");
            }
            return latest;
          }
          await new Promise<void>((resolve) => {
            reviewPollRef.current = window.setTimeout(resolve, 450);
          });
        }
      } catch (e) {
        setReviewError(errorText(e));
        return null;
      } finally {
        if (reviewPollRef.current !== null) {
          window.clearTimeout(reviewPollRef.current);
          reviewPollRef.current = null;
        }
        setReviewBusy(false);
      }
    },
    [base, refresh],
  );

  useEffect(() => {
    if (data?.review?.status === "running" && !reviewBusy) {
      void pollReviewUntilDone(data.review.id);
    }
  }, [data?.review?.id, data?.review?.status, reviewBusy, pollReviewUntilDone]);

  useEffect(
    () => () => {
      if (reviewPollRef.current !== null) {
        window.clearTimeout(reviewPollRef.current);
      }
    },
    [],
  );

  const startAiReview = useCallback(async (): Promise<AiReview | null> => {
    if (!data || reviewBusy) return null;
    setReviewError("");
    setReviewBusy(true);
    try {
      const started = await api<AiReview>(base + "/review", {
        apiKey: keyStore.get(data.project.id),
      });
      D((prev) => (prev ? { ...prev, review: started } : prev));
      if (started.status === "running") {
        const finished = await pollReviewUntilDone(started.id);
        if (finished && finished.status !== "failed") {
          M(
            finished.partial
              ? "Partial AI review completed."
              : "AI review completed (" +
                  finished.provider +
                  " / " +
                  finished.model +
                  ").",
          );
        }
        return finished;
      }
      await refresh();
      return started;
    } catch (e) {
      setReviewError(errorText(e));
      setReviewBusy(false);
      return null;
    }
  }, [data, reviewBusy, base, pollReviewUntilDone, refresh]);
  if (!data)
    return err ? (
      <div className="projects">
        <Notice value={err} />
        <Link to="/projects">Back to projects</Link>
      </div>
    ) : (
      <Working />
    );
  const active =
    pages.find((p) => loc.pathname.endsWith("/" + p[0]))?.[1] || "Overview";
  return (
    <div className={"shell " + (data.project.config.compact ? "compact" : "")}>
      {open && (
        <button
          className="scrim"
          aria-label="Close navigation"
          onClick={() => O(false)}
        />
      )}
      <aside className={open ? "open" : ""}>
        <Brand />
        <button
          className="asideclose"
          aria-label="Close menu"
          onClick={() => O(false)}
        >
          <X />
        </button>
        <Link className="allprojects" to="/projects">
          <FolderKanban />
          All projects
        </Link>
        <div className="projectchip">
          <span className="projecticon">&lt;/&gt;</span>
          {data.project.name}
        </div>
        <nav>
          {pages.map(([slug, label, Icon]) => (
            <NavLink key={slug} to={base + "/" + slug}>
              <Icon size={18} />
              {label}
            </NavLink>
          ))}
        </nav>
        <div className="sidebarfoot">
          <span className="avatar">{user.name[0]?.toUpperCase()}</span>
          <div>
            <strong>{user.name}</strong>
            <small>Workspace member</small>
          </div>
          <button
            aria-label="Sign out"
            onClick={async () => {
              try {
                await api("/auth/logout", {});
                keyStore.clear();
                nav("/auth/login");
              } catch (e) {
                E(errorText(e));
              }
            }}
          >
            <LogOut size={16} />
          </button>
        </div>
      </aside>
      <main className="workspace">
        <div className="topbar">
          <button
            className="hamb"
            aria-label="Open navigation"
            onClick={() => O(true)}
          >
            <Menu />
          </button>
          <Link to="/projects">Projects</Link>
          <ChevronRight />
          <span>{data.project.name}</span>
          <ChevronRight />
          <b>{active}</b>
          <div className="push" />
          <Badge tone={data.project.demo ? "medium" : "low"}>
            {data.project.demo
              ? "Sample workspace"
              : data.project.repo === "Local folder"
                ? "Local workspace"
                : "GitHub workspace"}
          </Badge>
        </div>
        <div className="page">
          <Notice value={err} />
          <Outlet
            context={{
              data,
              user,
              refresh,
              base,
              notify: M,
              reviewBusy,
              reviewError,
              clearReviewError: () => setReviewError(""),
              startAiReview,
            }}
          />
        </div>
      </main>
      {msg && (
        <div className="toast" role="status">
          {msg}
        </div>
      )}
    </div>
  );
}
