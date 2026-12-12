import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  Activity,
  ArrowUpRight,
  Globe2,
  Play,
  ScanLine,
  ShieldAlert,
  TriangleAlert,
} from "lucide-react";
import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  Badge,
  Dialog,
  Empty,
  Heading,
  Notice,
  Panel,
  useTask,
} from "../components/UI";
import { useWorkspace } from "../context/WorkspaceContext";
import { AiReviewButton, AiReviewProgressBanner } from "../components/AiReviewControls";
import GeoMap from "../components/GeoMap";
import { api, errorText, when } from "../services/api";
import type { Incident } from "../types";
function useEvents() {
  const { data, base } = useWorkspace(),
    [events, set] = useState(data.events),
    [err, E] = useState("");
  useEffect(() => {
    const nextJson = JSON.stringify(data.events);
    set((prev) => (JSON.stringify(prev) === nextJson ? prev : data.events));
  }, [data.events]);
  useEffect(() => {
    let active = true;
    const t = setInterval(async () => {
      try {
        const v = await api<Incident[]>(base + "/events");
        if (active) {
          const nextJson = JSON.stringify(v);
          set((prev) => (JSON.stringify(prev) === nextJson ? prev : v));
          E("");
        }
      } catch (e) {
        if (active) E(errorText(e));
      }
    }, 5000);
    return () => {
      active = false;
      clearInterval(t);
    };
  }, [base]);
  return { events, err };
}
export function ScanButton() {
  const { base, refresh, notify } = useWorkspace(),
    task = useTask();
  return (
    <div>
      <button
        disabled={task.busy}
        onClick={() =>
          task.act(async () => {
            const r = await api<{ id: number }>(base + "/scan", {});
            await refresh();
            notify("Scanner #" + r.id + " completed.");
          })
        }
      >
        <Play size={16} />
        {task.busy ? "Scanning source…" : "Run rule scanner"}
      </button>
      <Notice value={task.error} />
    </div>
  );
}
function Stats({ stats }: { stats: [string, string | number][] }) {
  const icons = [ScanLine, TriangleAlert, ShieldAlert, Activity];
  return (
    <div className="stats">
      {stats.map(([k, v], i) => {
        const Icon = icons[i % 4];
        return (
          <div key={k} className="stat">
            <Icon size={24} />
            <div>
              <strong>{v}</strong>
              <span>{k}</span>
            </div>
          </div>
        );
      })}
    </div>
  );
}
function Detail({ event }: { event: Incident }) {
  const { base, data } = useWorkspace();
  return (
    <>
      <div className="spread">
        <Badge tone={event.severity}>{event.severity}</Badge>
        <Badge>{event.source}</Badge>
      </div>
      <h3>{event.category}</h3>
      <dl>
        {Object.entries({
          "Source IP": event.ip,
          "Approx. location": event.location,
          Received: when(event.time),
          "Target project": data.project.name,
          "Target path": event.target,
          Detection: "Detected",
          Mitigation: event.status,
        }).map(([k, v]) => (
          <div className="dlrow" key={k}>
            <dt>{k}</dt>
            <dd>{v}</dd>
          </div>
        ))}
      </dl>
      <Link
        className="btn"
        to={
          base +
          "/assistant?incidentId=" +
          event.id +
          "&q=" +
          encodeURIComponent(
            "Explain incident #" +
              event.id +
              ": " +
              event.category +
              " at " +
              event.time,
          )
        }
      >
        Investigate with ASA <ArrowUpRight size={15} />
      </Link>
    </>
  );
}
function EventList({
  events,
  select,
}: {
  events: Incident[];
  select: (e: Incident) => void;
}) {
  return events.length ? (
    <div>
      {events.slice(0, 5).map((e) => (
        <button key={e.id} className="incidentrow" onClick={() => select(e)}>
          <TriangleAlert className={e.severity.toLowerCase()} size={17} />
          <div>
            <strong>{e.category}</strong>
            <small>
              {e.location} · {when(e.time)}
            </small>
          </div>
          <Badge tone={e.severity}>{e.severity}</Badge>
        </button>
      ))}
    </div>
  ) : (
    <Empty title="No incidents received">
      Connect your event source in Settings.
    </Empty>
  );
}
export function Overview() {
  const { data, base } = useWorkspace(),
    { events, err } = useEvents(),
    [event, S] = useState<Incident | null>(null);
  const rev = data.review,
    fs = data.scan?.findings || [],
    aiFindings = rev?.findings || [],
    series = [...data.history]
      .reverse()
      .slice(-20)
      .map((r) => ({ run: "#" + r.id, score: r.score }));
  const previous = data.history[1];
  const priority = events.find((e) => e.severity === "Critical") || events[0];
  const aiScore = rev && typeof rev.score === "number" ? rev.score : null;
  const activeConfigLabel = data.project.config.model
    ? `${data.project.config.provider} / ${data.project.config.model}`
    : `${data.project.config.provider} / no model selected`;
  const reviewModelLabel = rev ? `${rev.provider} / ${rev.model}` : activeConfigLabel;
  return (
    <>
      <Heading
        title={data.project.name}
        sub={data.project.config.stack + "  /  Project security overview"}
        action={
          <div className="toolbar">
            <AiReviewButton />
            <ScanButton />
          </div>
        }
      />
      <AiReviewProgressBanner />
      <Notice value={err} />
      <div className="metricstrip">
        <div className="score">
          <div
            className="ring"
            style={{
              background:
                "conic-gradient(#22def0 " +
                (aiScore ?? 0) +
                "%,#173747 0)",
            }}
          >
            <strong>{aiScore !== null ? aiScore : "—"}</strong>
          </div>
          <div>
            <b>AI Security Score</b>
            <small>{reviewModelLabel}</small>
            <div className="chips">
              {rev?.partial && <Badge tone="high">Partial review</Badge>}
              {rev?.snapshotStale && (
                <Badge tone="medium">Outdated snapshot</Badge>
              )}
              {rev?.status === "failed" && (
                <Badge tone="critical">Model evaluation failed</Badge>
              )}
              {!rev && <Badge>Awaiting AI review</Badge>}
            </div>
          </div>
        </div>
        <Stats
          stats={[
            ["AI findings", rev ? aiFindings.length : "—"],
            [
              "Reviewed files",
              rev
                ? `${rev.coverage?.reviewedFileCount ?? 0} / ${rev.coverage?.totalFilesInSnapshot ?? data.files.length}`
                : `0 / ${data.files.length}`,
            ],
            ["Scanner score", data.scan ? data.scan.score : "—"],
            [
              "Active incidents",
              events.filter((e) => e.status !== "Blocked").length,
            ],
          ]}
        />
      </div>
      <div className="twocol">
        <Panel
          title="AI review assessment & rubric score"
          action={<Badge>{reviewModelLabel}</Badge>}
        >
          {rev ? (
            <>
              {rev.partial && (
                <div className="notice" role="status">
                  <strong>Partial review</strong>
                  <span>
                    {rev.coverage?.missingScope?.length
                      ? `Missing scope: ${rev.coverage.missingScope.join("; ")}`
                      : "Some snapshot files or ranges were not covered."}
                  </span>
                </div>
              )}
              {rev.score !== null && rev.scoreExplanation ? (
                <p>{rev.scoreExplanation}</p>
              ) : rev.status === "running" ? (
                <p>Evaluating snapshot files and scoring findings with {reviewModelLabel}…</p>
              ) : (
                <p>
                  No AI security score assigned ({rev.error || "Model evaluation incomplete"}).
                  Run or retry AI Review to obtain a model-assigned score.
                </p>
              )}
              {rev.scoreReasons?.length > 0 && (
                <div className="distlist">
                  {rev.scoreReasons.map((r) => (
                    <div className="dist" key={r.findingId}>
                      <div className="spread">
                        <Link to={`${base}/code?finding=${encodeURIComponent(r.findingId)}`}>
                          <strong>{r.findingId}</strong>
                        </Link>
                        <div className="chips">
                          <Badge tone={r.severity}>{r.severity}</Badge>
                          <Badge>{r.usedInScore ? "Used in score" : "Informational"}</Badge>
                        </div>
                      </div>
                      <small>{r.securityImpact}</small>
                      <p>{r.reason}</p>
                    </div>
                  ))}
                </div>
              )}
              {rev.scopeNote && <small>{rev.scopeNote}</small>}
            </>
          ) : (
            <Empty title="No AI review yet">
              Click Run AI Review to analyze the snapshot with {activeConfigLabel}.
            </Empty>
          )}
        </Panel>
        <Panel
          title="AI findings & snapshot coverage"
          action={
            <Link to={base + "/code"}>
              Open Code Security ↗
            </Link>
          }
        >
          {rev ? (
            <>
              {aiFindings.length ? (
                <div className="distlist">
                  {aiFindings.slice(0, 6).map((f) => (
                    <Link
                      className="runrow"
                      key={f.id}
                      to={`${base}/code?finding=${encodeURIComponent(f.id)}`}
                    >
                      <div className="chips">
                        <Badge tone={f.severity}>{f.severity}</Badge>
                        {f.needsVerification && <Badge tone="medium">Needs verification</Badge>}
                      </div>
                      <span>
                        {f.title}
                        <small>
                          {f.path}:{f.startLine || f.line}-{f.endLine || f.line}
                        </small>
                      </span>
                      <ArrowUpRight size={15} />
                    </Link>
                  ))}
                </div>
              ) : (
                <p>No issues reported by AI review in the covered scope.</p>
              )}
              <div className="covsummary">
                <strong>Coverage</strong>
                <small>
                  Reviewed ({rev.coverage?.reviewed?.length || 0} slice(s)):{" "}
                  {(rev.coverage?.reviewed || [])
                    .map((r) => `${r.path}:${r.startLine}-${r.endLine}`)
                    .join(", ") || "None"}
                </small>
                {(rev.coverage?.skipped?.length || 0) > 0 && (
                  <small>
                    Skipped ({rev.coverage.skipped.length}):{" "}
                    {rev.coverage.skipped.map((s) => `${s.path} (${s.reason})`).join(", ")}
                  </small>
                )}
                {(rev.coverage?.failed?.length || 0) > 0 && (
                  <small className="critical">
                    Failed ({rev.coverage.failed.length}):{" "}
                    {rev.coverage.failed
                      .map((fl) => `${fl.path}${fl.startLine ? `:${fl.startLine}-${fl.endLine}` : ""} (${fl.reason})`)
                      .join(", ")}
                  </small>
                )}
              </div>
            </>
          ) : (
            <Empty title="Coverage pending">
              Reviewed, skipped, and failed files appear here after running AI Review.
            </Empty>
          )}
        </Panel>
      </div>
      <div className="dashboardgrid">
        <section className="panel mapcard">
          <div className="panelhead">
            <h2>
              <Globe2 />
              Global incident activity
            </h2>
            <Link to={base + "/map"}>Explore map ↗</Link>
          </div>
          <GeoMap config={data.project.config} events={events} onSelect={S} />
        </section>
        <Panel
          title="Recent incidents"
          action={<Link to={base + "/monitor"}>View all ↗</Link>}
        >
          <EventList events={events} select={S} />
          {priority && (
            <div className="priority">
              <div>
                <ShieldAlert size={18} />
                <b>Investigate incident</b>
              </div>
              <p>
                {priority.category} · {priority.location}
              </p>
              <button className="primary" onClick={() => S(priority)}>
                Review evidence <ArrowUpRight size={15} />
              </button>
            </div>
          )}
        </Panel>
      </div>
      <div className="twocol">
        <Panel
          title="Scanner score trend"
          action={<Badge>Rule scanner · Last 20 runs</Badge>}
        >
          {series.length ? (
            <ResponsiveContainer width="100%" height={184}>
              <AreaChart data={series} margin={{ right: 18, top: 15 }}>
                <defs>
                  <linearGradient id="area" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor="#00d4e8" stopOpacity={0.45} />
                    <stop offset="100%" stopColor="#00d4e8" stopOpacity={0} />
                  </linearGradient>
                </defs>
                <CartesianGrid stroke="#19314a" vertical={false} />
                <XAxis dataKey="run" stroke="#8196b3" />
                <YAxis domain={[0, 100]} width={40} stroke="#8196b3" />
                <Tooltip contentStyle={{ background: "#101d35" }} />
                <Area
                  dataKey="score"
                  stroke="#32e0eb"
                  strokeWidth={3}
                  fill="url(#area)"
                  dot={{ r: 4 }}
                />
              </AreaChart>
            </ResponsiveContainer>
          ) : (
            <Empty title="Run a scan to start the trend" />
          )}
        </Panel>
        <Panel
          title="Recent scans"
          action={<Link to={base + "/history"}>View history ↗</Link>}
        >
          {data.history.slice(0, 4).map((r) => (
            <Link
              className="runrow"
              key={r.id}
              to={base + "/history?scan=" + r.id}
            >
              <ScanLine />
              <span>
                Scan #{r.id}
                <small>{when(r.time)}</small>
              </span>
              <Badge>{r.count} findings</Badge>
            </Link>
          ))}
          {!data.history.length && <Empty title="No scans yet" />}
        </Panel>
      </div>
      <div className="twocol">
        <Panel title="Vulnerability distribution">
          {["Critical", "High", "Medium", "Low"].map((s) => (
            <div className="barrow" key={s}>
              <span>{s}</span>
              <progress
                value={fs.filter((f) => f.severity === s).length}
                max={Math.max(1, fs.length)}
              />
              <b>{fs.filter((f) => f.severity === s).length}</b>
            </div>
          ))}
        </Panel>
        <Panel title="Scan comparison">
          <p>
            {previous
              ? "Latest run compared with scan #" + previous.id
              : "A second scan enables change tracking."}
          </p>
          <Link to={base + "/code"}>Review findings and proposed fixes ↗</Link>
          <Resolved previous={previous?.id} />
        </Panel>
      </div>
      {event && (
        <Dialog title="Incident details" close={() => S(null)}>
          <Detail event={event} />
        </Dialog>
      )}
    </>
  );
}
function Resolved({ previous }: { previous?: number }) {
  const { base, data } = useWorkspace(),
    [n, N] = useState<number | null>(null);
  useEffect(() => {
    let ok = true;
    if (previous)
      api<{ findings: { id: string }[] }>(base + "/scans/" + previous)
        .then((v) => {
          if (ok)
            N(
              v.findings.filter(
                (f) => !data.scan?.findings.some((x) => x.id === f.id),
              ).length,
            );
        })
        .catch(() => {
          if (ok) N(null);
        });
    else N(null);
    return () => {
      ok = false;
    };
  }, [previous, base, data.scan]);
  return (
    <p>
      Resolved findings since prior scan <b>{n ?? "—"}</b>
    </p>
  );
}
export function Monitor({ mapOnly = false }: { mapOnly?: boolean }) {
  const { data } = useWorkspace(),
    { events, err } = useEvents(),
    [severity, S] = useState("All"),
    [status, T] = useState("All"),
    [query, Q] = useState(""),
    [selected, V] = useState<number | null | undefined>(undefined),
    [params] = useSearchParams();
  const filtered = useMemo(
    () =>
      events.filter(
        (e) =>
          (severity === "All" || e.severity === severity) &&
          (status === "All" || e.status === status) &&
          (e.category + " " + e.location + " " + e.ip)
            .toLowerCase()
            .includes(query.toLowerCase()),
      ),
    [events, severity, status, query],
  );
  const current =
    filtered.find(
      (e) =>
        e.id ===
        (selected === undefined ? Number(params.get("event")) : selected),
    ) || (mapOnly ? filtered[0] : null);
  return (
    <>
      <Heading
        title={mapOnly ? "Attack Map" : "Live Threat Monitor"}
        sub={
          mapOnly
            ? "Geographic origins and the protected project location."
            : "Project event feed · Refreshes every five seconds."
        }
      />
      <Notice value={err} />
      {!mapOnly && (
        <Stats
          stats={[
            [
              "Active threats",
              events.filter((e) => e.status !== "Blocked").length,
            ],
            ["Blocked", events.filter((e) => e.status === "Blocked").length],
            [
              "Critical alerts",
              events.filter((e) => e.severity === "Critical").length,
            ],
            [
              "Requests monitored",
              events.some((e) => e.requests != null)
                ? events.reduce((n, e) => n + (e.requests || 0), 0)
                : "—",
            ],
          ]}
        />
      )}
      <div className="toolbar">
        <input
          aria-label="Search incidents"
          placeholder="Search event, location or IP"
          value={query}
          onChange={(e) => Q(e.target.value)}
        />
        <select
          aria-label="Severity"
          value={severity}
          onChange={(e) => S(e.target.value)}
        >
          {["All", "Critical", "High", "Medium", "Low"].map((v) => (
            <option key={v} value={v}>
              {v === "All" ? "All severities" : v}
            </option>
          ))}
        </select>
        <select
          aria-label="Mitigation"
          value={status}
          onChange={(e) => T(e.target.value)}
        >
          {["All", "Blocked", "Under investigation", "Detected"].map((v) => (
            <option key={v} value={v}>
              {v === "All" ? "All statuses" : v}
            </option>
          ))}
        </select>
      </div>
      {mapOnly ? (
        <div className="dashboardgrid bigmap">
          <Panel title="Global incident map">
            <GeoMap
              events={filtered}
              config={data.project.config}
              selected={current?.id}
              onSelect={(e) => V(e.id)}
            />
          </Panel>
          <Panel title="Selected incident">
            {current ? (
              <Detail event={current} />
            ) : (
              <Empty title="No matching incidents" />
            )}
          </Panel>
        </div>
      ) : (
        <>
          {data.project.config.notifications &&
            filtered.some((e) => e.severity === "Critical") && (
              <p className="alarm">
                <TriangleAlert />
                Critical alert received{" "}
                <button
                  onClick={() =>
                    V(filtered.find((e) => e.severity === "Critical")!.id)
                  }
                >
                  View details
                </button>
              </p>
            )}
          <Panel
            title="Event feed"
            action={<Badge>{filtered.length} records</Badge>}
          >
            {filtered.length ? (
              <div className="scroll">
                <table>
                  <thead>
                    <tr>
                      {[
                        "Received",
                        "Severity",
                        "Event",
                        "Source IP",
                        "Location",
                        "Status",
                        "Source",
                      ].map((t) => (
                        <th key={t}>{t}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {filtered.map((e) => (
                      <tr key={e.id}>
                        <td>{when(e.time)}</td>
                        <td>
                          <Badge tone={e.severity}>{e.severity}</Badge>
                        </td>
                        <td>
                          <button className="link" onClick={() => V(e.id)}>
                            {e.category}
                          </button>
                        </td>
                        <td>{e.ip}</td>
                        <td>{e.location}</td>
                        <td>{e.status}</td>
                        <td>{e.source}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <Empty title="No matching events" />
            )}
          </Panel>
          <div className="twocol">
            {(["severity", "category"] as const).map((key) => (
              <Panel
                key={key}
                title={
                  key === "severity"
                    ? "Severity distribution"
                    : "Event categories"
                }
              >
                {Array.from(new Set(filtered.map((e) => e[key]))).map((v) => (
                  <div className="spread dist" key={v}>
                    <span>{v}</span>
                    <Badge>{filtered.filter((e) => e[key] === v).length}</Badge>
                  </div>
                ))}
                {!filtered.length && <p>Awaiting events.</p>}
              </Panel>
            ))}
          </div>
          {current && (
            <Dialog title="Incident details" close={() => V(null)}>
              <Detail event={current} />
            </Dialog>
          )}
        </>
      )}
    </>
  );
}
