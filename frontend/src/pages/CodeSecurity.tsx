import { SourceControl } from "../components/SourceControl";
import { useEffect, useRef, useState } from "react";
import { diffLines } from "diff";
import Markdown from "react-markdown";
import { Link, useSearchParams } from "react-router-dom";
import { Code2, MessageSquareText, RotateCcw, Sparkles } from "lucide-react";
import {
  Badge,
  Dialog,
  Empty,
  Heading,
  Notice,
  Panel,
  useTask,
} from "../components/UI";
import {
  AiReviewButton,
  AiReviewProgressBanner,
} from "../components/AiReviewControls";
import { useWorkspace } from "../context/WorkspaceContext";
import { api, keyStore } from "../services/api";
import type { ExplainResult, Proposal, Source } from "../types";
import { ScanButton } from "./Monitoring";

export default function CodeSecurity() {
  const { data, base, refresh, notify, reviewBusy, startAiReview } = useWorkspace(),
    [searchParams, setSearchParams] = useSearchParams(),
    task = useTask(),
    explainTask = useTask(),
    applyTask = useTask();
  const [sourceTab, setSourceTab] = useState<"ai" | "scanner">(
      data.review ? "ai" : "scanner",
    ),
    [severity, S] = useState("All"),
    [q, Q] = useState(""),
    [id, I] = useState(searchParams.get("finding") || ""),
    [source, F] = useState<Source | null>(null),
    [proposal, P] = useState<Proposal | null>(null),
    [consent, C] = useState(false),
    [explanations, setExplanations] = useState<Record<string, ExplainResult>>({});
  const highlightRef = useRef<HTMLDivElement>(null);

  const requestedFindingId = searchParams.get("finding") || "";
  useEffect(() => {
    if (!requestedFindingId) return;
    I(requestedFindingId);
    if (data.review?.findings.some((item) => item.id === requestedFindingId)) {
      setSourceTab("ai");
    } else if (data.scan?.findings.some((item) => item.id === requestedFindingId)) {
      setSourceTab("scanner");
    }
  }, [requestedFindingId, data.review, data.scan]);

  useEffect(() => {
    if (!requestedFindingId && data.review?.findings.length && sourceTab === "scanner" && !(data.scan?.findings.length)) {
      setSourceTab("ai");
    }
  }, [requestedFindingId, data.review, data.scan, sourceTab]);

  useEffect(() => {
    if (source) {
      highlightRef.current?.scrollIntoView({ block: "center" });
    }
  }, [source]);

  const rawFindings =
    sourceTab === "ai"
      ? data.review?.findings || []
      : data.scan?.findings || [];
  const findings = rawFindings.filter(
      (item) =>
        (severity === "All" || severity === item.severity) &&
        (item.title + " " + (item.description || "") + " " + item.path)
          .toLowerCase()
          .includes(q.toLowerCase()),
    ),
    f = findings.find((v) => v.id === id) || findings[0];

  const explainKey = f
    ? `${data.snapshotHash || "snap"}:${sourceTab}:${f.id}`
    : "";
  const activeExplanation = explainKey ? explanations[explainKey] : undefined;

  async function runExplain() {
    if (!f) return;
    const res = await api<ExplainResult>(base + "/explain", {
      finding: f.id,
      apiKey: keyStore.get(data.project.id),
    });
    setExplanations((prev) => ({ ...prev, [explainKey]: res }));
  }

  async function runPropose() {
    if (!f) return;
    const v = await api<Proposal>(base + "/propose", {
      finding: f.id,
      apiKey: keyStore.get(data.project.id),
    });
    P(v);
    C(false);
  }

  return (
    <>
      <Heading
        title="Code Security"
        sub="Inspect AI code review findings, evidence, explanations, and fix proposals."
        action={
          <div className="toolbar">
            <AiReviewButton />
            <ScanButton />
          </div>
        }
      />
      <AiReviewProgressBanner />
      <div className="tabs">
        <button
          className={sourceTab === "ai" ? "selected" : ""}
          onClick={() => {
            setSourceTab("ai");
            explainTask.clear();
          }}
        >
          AI Review ({data.review?.findings.length ?? 0})
        </button>
        <button
          className={sourceTab === "scanner" ? "selected" : ""}
          onClick={() => {
            setSourceTab("scanner");
            explainTask.clear();
          }}
        >
          Rule Scanner ({data.scan?.findings.length ?? 0})
        </button>
      </div>
      <div className="toolbar">
        <input
          placeholder="Search findings or files"
          aria-label="Search findings"
          value={q}
          onChange={(e) => Q(e.target.value)}
        />
        <select
          aria-label="Filter severity"
          value={severity}
          onChange={(e) => S(e.target.value)}
        >
          {["All", "Critical", "High", "Medium", "Low"].map((s) => (
            <option key={s}>{s}</option>
          ))}
        </select>
        <SourceControl />
        <Link to={base + "/terminal"}>Open terminal ↗</Link>
      </div>
      {sourceTab === "ai" && data.review?.partial && (
        <div className="notice" role="status">
          <strong>Partial review</strong>
          <span>
            {data.review.coverage?.missingScope?.length
              ? `Missing scope: ${data.review.coverage.missingScope.join("; ")}`
              : "Review coverage was incomplete."}
          </span>
        </div>
      )}
      {sourceTab === "ai" && data.review?.snapshotStale && (
        <div className="notice" role="status">
          <span>
            Findings below belong to an earlier source snapshot. Run AI Review to reassess the updated code.
          </span>
        </div>
      )}
      <Notice value={task.error} />
      <div className="split">
        <Panel
          title={sourceTab === "ai" ? "AI review findings" : "Rule scanner findings"}
          action={
            <div className="chips">
              <Badge>{findings.length}</Badge>
              {sourceTab === "ai" && data.review && (
                <>
                  {data.review.score !== null && (
                    <Badge>AI Security Score: {data.review.score}</Badge>
                  )}
                  <Badge>
                    {data.review.provider} / {data.review.model}
                  </Badge>
                </>
              )}
              {sourceTab === "scanner" && data.scan && (
                <Badge>Scanner score: {data.scan.score}</Badge>
              )}
            </div>
          }
        >
          {findings.map((v) => (
            <button
              className={"listitem " + (v.id === f?.id ? "active" : "")}
              key={v.id}
              onClick={() => {
                I(v.id);
                explainTask.clear();
                if (searchParams.has("finding")) {
                  const next = new URLSearchParams(searchParams);
                  next.set("finding", v.id);
                  setSearchParams(next, { replace: true });
                }
              }}
            >
              <div>
                <strong>{v.title}</strong>
                <small>
                  {v.path}:{v.startLine || v.line}
                  {v.endLine && v.endLine !== (v.startLine || v.line)
                    ? `-${v.endLine}`
                    : ""}
                </small>
              </div>
              <div className="chips">
                {v.needsVerification && <Badge tone="medium">Needs verification</Badge>}
                <Badge tone={v.severity}>{v.severity}</Badge>
              </div>
            </button>
          ))}
          {!findings.length && (
            <Empty
              title={
                sourceTab === "ai"
                  ? data.review
                    ? "No matching AI findings"
                    : "Run AI Review to analyze source"
                  : data.scan
                    ? "No matching scanner findings"
                    : "Ready for rule scan"
              }
            />
          )}
        </Panel>
        <Panel title="Evidence & remediation">
          {f ? (
            <>
              <div className="chips">
                <Badge tone={f.severity}>{f.severity}</Badge>
                {f.needsVerification && <Badge tone="medium">Needs verification</Badge>}
                <Badge>
                  {sourceTab === "ai" && data.review
                    ? `${data.review.provider} / ${data.review.model}`
                    : "Rule scanner"}
                </Badge>
              </div>
              <h2>{f.title}</h2>
              <p>
                {f.category} · {f.path}:{f.startLine || f.line}
                {f.endLine && f.endLine !== (f.startLine || f.line)
                  ? `-${f.endLine}`
                  : ""}
              </p>
              <pre>
                {f.startLine || f.line} | {f.evidence}
              </pre>
              <h3>Description</h3>
              <p>
                {f.description ||
                  `Static pattern matched a ${f.category.toLowerCase()} rule on line ${f.line}. Click Explain for model analysis.`}
              </p>
              {f.securityImpact && (
                <>
                  <h3>Security impact</h3>
                  <p>{f.securityImpact}</p>
                </>
              )}
              <h3>Suggested correction</h3>
              <p>{f.suggestion || f.solution}</p>
              <div className="toolbar">
                <button
                  disabled={task.busy || explainTask.busy}
                  onClick={() =>
                    task.act(async () =>
                      F(
                        await api<Source>(
                          base + "/file?path=" + encodeURIComponent(f.path),
                        ),
                      ),
                    )
                  }
                >
                  <Code2 />
                  View source
                </button>
                <button
                  disabled={explainTask.busy || task.busy}
                  onClick={() => void explainTask.act(runExplain)}
                >
                  <MessageSquareText />
                  {explainTask.busy ? "Explaining…" : "Explain"}
                </button>
                <button
                  className="primary"
                  disabled={reviewBusy}
                  onClick={() => {
                    task.clear();
                    C(true);
                  }}
                >
                  <Sparkles />
                  Generate fix
                </button>
              </div>
              {explainTask.error && (
                <div className="reviewerror">
                  <Notice value={explainTask.error} />
                  <button
                    type="button"
                    disabled={explainTask.busy}
                    onClick={() => void explainTask.act(runExplain)}
                  >
                    <RotateCcw size={15} />
                    Retry Explain
                  </button>
                </div>
              )}
              {activeExplanation && (
                <section className="explainbox" aria-label="AI finding explanation">
                  <div className="spread">
                    <h3>AI Explanation</h3>
                    <Badge>
                      {activeExplanation.provider} / {activeExplanation.model}
                    </Badge>
                  </div>
                  <Markdown>{activeExplanation.explanation}</Markdown>
                </section>
              )}
            </>
          ) : (
            <Empty title="Select a finding" />
          )}
        </Panel>
      </div>
      {source && (
        <Dialog title={source.path} close={() => F(null)}>
          <pre className="source">
            {source.body.split(/\r?\n/).map((s, i) => {
              const start = f?.startLine || f?.line || 0;
              const end = f?.endLine || start;
              const hit = i + 1 >= start && i + 1 <= end;
              return (
                <div
                  key={i}
                  ref={i + 1 === start ? highlightRef : undefined}
                  className={hit ? "highlight" : ""}
                >
                  <em>{i + 1}</em>
                  {s || " "}
                </div>
              );
            })}
          </pre>
        </Dialog>
      )}
      {consent && (
        <Dialog
          title="Generate fix proposal"
          close={() => {
            C(false);
            task.clear();
          }}
        >
          <p>
            Send this finding and its source file to{" "}
            <b>
              {data.project.config.provider} / {data.project.config.model}
            </b>
            . Review the proposed diff before modifying the snapshot.
          </p>
          <Notice value={task.error} />
          <div className="toolbar">
            <button
              disabled={task.busy || !f}
              className="primary"
              onClick={() => void task.act(runPropose)}
            >
              {task.busy ? "Generating fix…" : "Generate fix"}
            </button>
            {task.error && (
              <button
                type="button"
                disabled={task.busy || !f}
                onClick={() => void task.act(runPropose)}
              >
                <RotateCcw size={15} />
                Retry
              </button>
            )}
          </div>
        </Dialog>
      )}
      {proposal && (
        <Dialog
          title="Review proposed fix"
          close={() => {
            P(null);
            applyTask.clear();
          }}
        >
          <div className="spread">
            <Badge>{proposal.path}</Badge>
            {proposal.provider && proposal.model && (
              <Badge>
                {proposal.provider} / {proposal.model}
              </Badge>
            )}
          </div>
          <p>{proposal.explanation}</p>
          <pre className="diff">
            {diffLines(proposal.original, proposal.updated).map((part, i) => (
              <span
                key={i}
                className={part.added ? "add" : part.removed ? "remove" : ""}
              >
                {part.value
                  .split(/(?<=\n)/)
                  .map(
                    (l) => (part.added ? "+ " : part.removed ? "- " : "  ") + l,
                  )
                  .join("")}
              </span>
            ))}
          </pre>
          <p>
            Rescan & review: approval updates the ASA snapshot, updates the rule
            scanner, and triggers an AI review of the updated snapshot.
          </p>
          <Notice value={applyTask.error} />
          <button
            className="primary"
            disabled={applyTask.busy || reviewBusy}
            onClick={() =>
              applyTask.act(async () => {
                await api(base + "/apply", { proposal: proposal.id });
                P(null);
                await refresh();
                notify("Snapshot updated. Running AI review on the updated snapshot…");
                await startAiReview();
              })
            }
          >
            {applyTask.busy ? "Applying…" : "Approve & review updated snapshot"}
          </button>
        </Dialog>
      )}
    </>
  );
}
