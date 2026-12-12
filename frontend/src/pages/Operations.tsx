import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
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
import { api, keyStore, when } from "../services/api";
import type { AiReview, Scan } from "../types";
import { ScanButton } from "./Monitoring";
import { AiReviewButton, AiReviewProgressBanner } from "../components/AiReviewControls";
export function Terminal() {
  const { data, base, refresh } = useWorkspace(),
    [lines, L] = useState([
      "ASA project console ready. Type help for available commands.",
    ]),
    [cmd, C] = useState(""),
    [commands, H] = useState<string[]>([]),
    [pos, P] = useState(0),
    task = useTask();
  async function execute() {
    const input = cmd.trim();
    if (!input) return;
    C("");
    H([...commands, input]);
    P(commands.length + 1);
    if (input === "clear") {
      L([]);
      return;
    }
    L((v) => [...v, "asa › " + input]);
    let out = "";
    switch (input) {
      case "help":
        out =
          "status   Project, AI review score, and scanner summary\nfiles    List snapshot files\nreview   Run full AI review and scoring\nscan     Run rule-based scanner\nhistory  Show stored scan & review runs\nevents   Show recent events\nclear    Clear output";
        break;
      case "status":
        out =
          data.project.name +
          " · " +
          data.files.length +
          " source files · AI: " +
          data.project.config.provider +
          " / " +
          (data.project.config.model || "unset") +
          (data.review?.score !== null && data.review?.score !== undefined
            ? " · AI score: " + data.review.score
            : "") +
          (data.scan ? " · Scanner score: " + data.scan.score : "");
        break;
      case "files":
        out = data.files.join("\n") || "No files.";
        break;
      case "review": {
        const rev = await api<AiReview>(base + "/review", {
          apiKey: keyStore.get(data.project.id),
          wait: true,
        });
        await refresh();
        if (rev.status === "failed") {
          out = `AI review failed (${rev.provider} / ${rev.model}): ${rev.error || "Unknown error"}`;
        } else {
          out =
            `AI Review #${rev.id} (${rev.provider} / ${rev.model}) · ` +
            `Score: ${rev.score ?? "N/A"} · ` +
            `${rev.findings.length} finding(s)` +
            (rev.partial ? " · Partial review" : "");
        }
        break;
      }
      case "scan": {
        const r = await api<{ id: number }>(base + "/scan", {});
        await refresh();
        out = "Completed rule scanner #" + r.id;
        break;
      }
      case "history":
        out =
          data.history
            .map(
              (r) =>
                "#" + r.id + "  " + when(r.time) + "  " + r.count + " findings",
            )
            .join("\n") || "No scans yet.";
        break;
      case "events": {
        const e = await api<{ time: string; category: string }[]>(
          base + "/events",
        );
        out =
          e
            .slice(0, 15)
            .map((v) => v.time + "  " + v.category)
            .join("\n") || "No events yet.";
        break;
      }
      default:
        out = "Unknown command. Type help.";
    }
    L((v) => [...v, out]);
  }
  return (
    <>
      <Heading
        title="Terminal"
        sub="Project commands operate on the stored workspace."
      />
      <Panel
        title="Project console"
        action={<Badge>Restricted commands</Badge>}
      >
        <div className="console" role="log">
          {lines.map((l, i) => (
            <pre key={i}>{l}</pre>
          ))}
        </div>
        <form
          className="command"
          onSubmit={(e) => {
            e.preventDefault();
            void task.act(execute);
          }}
        >
          <b>asa ›</b>
          <input
            autoComplete="off"
            aria-label="Command"
            value={cmd}
            onChange={(e) => C(e.target.value)}
            onKeyDown={(e) => {
              if (["ArrowUp", "ArrowDown"].includes(e.key)) {
                e.preventDefault();
                const i = Math.max(
                  0,
                  Math.min(
                    commands.length,
                    pos + (e.key === "ArrowUp" ? -1 : 1),
                  ),
                );
                P(i);
                C(commands[i] || "");
              }
            }}
          />
          <button disabled={task.busy}>Run</button>
          <button type="button" onClick={() => L([])}>
            Clear
          </button>
        </form>
        <Notice value={task.error} />
      </Panel>
    </>
  );
}
export function History() {
  const { data, base } = useWorkspace(),
    [params] = useSearchParams(),
    [q, Q] = useState(""),
    [filter, F] = useState("All"),
    [sort, S] = useState("Newest"),
    [detail, D] = useState<Scan | null>(null),
    [reviewDetail, setReviewDetail] = useState<AiReview | null>(null),
    task = useTask();
  async function open(id: number) {
    D(await api<Scan>(base + "/scans/" + id));
  }
  async function openReview(id: number) {
    setReviewDetail(await api<AiReview>(base + "/reviews/" + id));
  }
  const selected = params.get("scan");
  useEffect(() => {
    if (selected) void task.act(() => open(Number(selected)));
    else D(null);
  }, [selected, base]);
  const reviewRuns = data.reviewHistory || [];
  const records = data.history
    .filter(
      (r) =>
        ("#" + r.id + " " + data.project.name + " " + when(r.time))
          .toLowerCase()
          .includes(q.toLowerCase()) &&
        (filter === "All" ||
          (filter === "Has findings" ? r.count > 0 : r.count === 0)),
    )
    .sort((a, b) =>
      sort === "Newest"
        ? b.id - a.id
        : sort === "Oldest"
          ? a.id - b.id
          : b.count - a.count,
    );
  return (
    <>
      <Heading
        title="Scan & Review History"
        sub="Persisted AI review assessments and rule-based scanner history."
        action={
          <div className="toolbar">
            <AiReviewButton />
            <ScanButton />
          </div>
        }
      />
      <AiReviewProgressBanner />
      <Panel title="AI Review Runs" action={<Badge>{reviewRuns.length} runs</Badge>}>
        {reviewRuns.length ? (
          <div className="scroll">
            <table>
              <thead>
                <tr>
                  {[
                    "Review ID",
                    "Model",
                    "Date",
                    "Findings",
                    "AI Security Score",
                    "Status",
                  ].map((v) => (
                    <th key={v}>{v}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {reviewRuns.map((r) => (
                  <tr key={r.id}>
                    <td>
                      <button
                        className="link"
                        onClick={() => task.act(() => openReview(r.id))}
                      >
                        REV-{r.id}
                      </button>
                    </td>
                    <td>
                      {r.provider} / {r.model}
                    </td>
                    <td>{when(r.time)}</td>
                    <td>{r.count}</td>
                    <td>{r.score !== null ? r.score : "No score"}</td>
                    <td>
                      <div className="chips">
                        <Badge
                          tone={
                            r.status === "failed"
                              ? "critical"
                              : r.partial
                                ? "high"
                                : "low"
                          }
                        >
                          {r.partial && r.status !== "failed"
                            ? "Partial review"
                            : r.status}
                        </Badge>
                        {r.snapshotStale && <Badge tone="medium">Outdated</Badge>}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <Empty title="No AI reviews yet" />
        )}
      </Panel>
      <div className="toolbar">
        <input
          aria-label="Search scans"
          placeholder="Search ID, project or date"
          value={q}
          onChange={(e) => Q(e.target.value)}
        />
        <select
          aria-label="Results"
          value={filter}
          onChange={(e) => F(e.target.value)}
        >
          {["All", "Has findings", "Clear"].map((v) => (
            <option key={v}>{v}</option>
          ))}
        </select>
        <select
          aria-label="Sort scans"
          value={sort}
          onChange={(e) => S(e.target.value)}
        >
          {["Newest", "Oldest", "Most findings"].map((v) => (
            <option key={v}>{v}</option>
          ))}
        </select>
      </div>
      <Notice value={task.error} />
      <Panel title="Rule Scanner Runs (Scanner score)" action={<Badge>{records.length} runs</Badge>}>
        {records.length ? (
          <div className="scroll">
            <table>
              <thead>
                <tr>
                  {[
                    "Scan ID",
                    "Project",
                    "Date",
                    "Duration",
                    "Findings",
                    "Scanner score",
                    "Status",
                  ].map((v) => (
                    <th key={v}>{v}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {records.map((r) => (
                  <tr key={r.id}>
                    <td>
                      <button
                        className="link"
                        onClick={() => task.act(() => open(r.id))}
                      >
                        SCN-{r.id}
                      </button>
                    </td>
                    <td>{data.project.name}</td>
                    <td>{when(r.time)}</td>
                    <td>{r.duration} ms</td>
                    <td>{r.count}</td>
                    <td>{r.score}</td>
                    <td>
                      <Badge tone="low">Completed</Badge>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <Empty title="No matching scans" />
        )}
      </Panel>
      {detail && (
        <Dialog title={"Rule Scanner #" + detail.id} close={() => D(null)}>
          <p>
            {when(detail.time)} · {detail.duration} ms · Scanner score {detail.score}
          </p>
          {detail.findings.map((f) => (
            <div className="dist" key={f.id}>
              <Badge tone={f.severity}>{f.severity}</Badge> {f.title}
              <small>
                {f.path}:{f.line}
              </small>
            </div>
          ))}
          {!detail.findings.length && <p>No configured rules matched.</p>}
        </Dialog>
      )}
      {reviewDetail && (
        <Dialog
          title={"AI Review #" + reviewDetail.id}
          close={() => setReviewDetail(null)}
        >
          <div className="chips">
            <Badge>
              {reviewDetail.provider} / {reviewDetail.model}
            </Badge>
            <Badge tone={reviewDetail.partial ? "high" : "low"}>
              {reviewDetail.partial ? "Partial review" : reviewDetail.status}
            </Badge>
          </div>
          <p>
            {when(reviewDetail.time)} ·{" "}
            {reviewDetail.score !== null
              ? `AI Security Score: ${reviewDetail.score}`
              : `No AI score (${reviewDetail.error || "failed"})`}
          </p>
          {reviewDetail.scoreExplanation && <p>{reviewDetail.scoreExplanation}</p>}
          {reviewDetail.findings.map((f) => (
            <div className="dist" key={f.id}>
              <div className="chips">
                <Badge tone={f.severity}>{f.severity}</Badge>
                {f.needsVerification && <Badge tone="medium">Needs verification</Badge>}
                <strong>{f.title}</strong>
              </div>
              <small>
                {f.path}:{f.startLine || f.line}-{f.endLine || f.line}
              </small>
              <p>{f.description}</p>
            </div>
          ))}
          {!reviewDetail.findings.length && <p>No findings recorded in this review.</p>}
        </Dialog>
      )}
    </>
  );
}
