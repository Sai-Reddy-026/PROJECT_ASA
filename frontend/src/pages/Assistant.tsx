import { useEffect, useState } from "react";
import Markdown from "react-markdown";
import { Link, useSearchParams } from "react-router-dom";
import { RotateCcw, Send, Sparkles } from "lucide-react";
import {
  Badge,
  Empty,
  Heading,
  Notice,
  Panel,
  useTask,
} from "../components/UI";
import { useWorkspace } from "../context/WorkspaceContext";
import { api, keyStore } from "../services/api";
import type { Incident } from "../types";
export default function Assistant() {
  const { data, base, refresh } = useWorkspace(),
    [params, setParams] = useSearchParams(),
    [q, Q] = useState(params.get("q") || ""),
    task = useTask(),
    [copy, C] = useState(""),
    [incident, setIncident] = useState<Incident | null>(null),
    [incidentError, setIncidentError] = useState(""),
    [incidentLoading, setIncidentLoading] = useState(false);
  const rawIncidentId = params.get("incidentId"),
    incidentId =
      rawIncidentId && /^\d+$/.test(rawIncidentId)
        ? Number(rawIncidentId)
        : null,
    urlQ = params.get("q") ?? "";
  useEffect(() => {
    if (urlQ) Q(urlQ);
  }, [urlQ]);
  useEffect(() => {
    let active = true;
    setIncident(null);
    setIncidentError("");
    if (!rawIncidentId) {
      setIncidentLoading(false);
      return () => {
        active = false;
      };
    }
    if (!incidentId || !Number.isSafeInteger(incidentId)) {
      setIncidentLoading(false);
      setIncidentError("The attached incident ID is invalid.");
      return () => {
        active = false;
      };
    }
    setIncidentLoading(true);
    api<Incident>(base + "/events/" + incidentId)
      .then((event) => {
        if (active) setIncident(event);
      })
      .catch((e) => {
        if (active)
          setIncidentError(e instanceof Error ? e.message : "Incident unavailable.");
      })
      .finally(() => {
        if (active) setIncidentLoading(false);
      });
    return () => {
      active = false;
    };
  }, [base, incidentId, rawIncidentId]);
  async function send() {
    await api(base + "/chat", {
      question: q,
      ...(incidentId !== null ? { incidentId } : {}),
      apiKey: keyStore.get(data.project.id),
    });
    await refresh();
    Q("");
    if (params.has("q")) {
      setParams(
        (current) => {
          const next = new URLSearchParams(current);
          next.delete("q");
          return next;
        },
        { replace: true },
      );
    }
  }
  function clearIncident() {
    setParams(
      (current) => {
        const next = new URLSearchParams(current);
        next.delete("incidentId");
        next.delete("q");
        return next;
      },
      { replace: true },
    );
    setIncident(null);
    setIncidentError("");
  }
  return (
    <>
      <Heading
        title="AI Security Assistant"
        sub="Investigate project findings and recent event evidence."
        action={
          <Link className="btn" to={base + "/settings"}>
            Model settings
          </Link>
        }
      />
      <div className="dashboardgrid">
        <Panel
          title="Investigation thread"
          action={
            <Badge>
              {data.project.config.provider} / {data.project.config.model || "unset"}
            </Badge>
          }
        >
          <div className="messages">
            {!data.chats.length && (
              <>
                <Empty title="Start an investigation">
                  Choose a question or write your own.
                </Empty>
                <div className="chips">
                  {[
                    "Analyze the latest security scan.",
                    "Summarize recent incidents.",
                    "Suggest a remediation plan.",
                  ].map((s) => (
                    <button key={s} onClick={() => Q(s)}>
                      {s}
                    </button>
                  ))}
                </div>
              </>
            )}
            {data.chats.map((m, i) => (
              <article className={"message " + m.role} key={i}>
                <div className="spread">
                  <strong>{m.role === "user" ? "You" : "ASA analyst"}</strong>
                  {m.role === "assistant" && m.provider && m.model && (
                    <Badge>
                      {m.provider} / {m.model}
                    </Badge>
                  )}
                </div>
                <Markdown
                  components={{
                    pre: ({ children }) => (
                      <div className="codeblock">
                        <pre>{children}</pre>
                        <button
                          onClick={async (e) => {
                            try {
                              await navigator.clipboard.writeText(
                                e.currentTarget.parentElement?.querySelector(
                                  "pre",
                                )?.textContent || "",
                              );
                              C("Code copied.");
                            } catch {
                              C(
                                "Clipboard unavailable. Select the code to copy.",
                              );
                            }
                          }}
                        >
                          Copy code
                        </button>
                      </div>
                    ),
                  }}
                >
                  {m.content}
                </Markdown>
              </article>
            ))}
          </div>
          <small role="status">{copy}</small>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void task.act(send);
            }}
          >
            <label>
              Message
              <textarea
                required
                maxLength={4000}
                value={q}
                onChange={(e) => Q(e.target.value)}
                placeholder="Ask about this project…"
              />
            </label>
            <Notice value={task.error} />
            <div className="toolbar">
              <button
                className="primary"
                disabled={
                  !q.trim() ||
                  task.busy ||
                  (rawIncidentId !== null &&
                    (!incident || incidentLoading || Boolean(incidentError)))
                }
              >
                <Send />
                {task.busy ? "Awaiting model…" : "Send to model"}
              </button>
              {task.error && (
                <button
                  type="button"
                  disabled={!q.trim() || task.busy}
                  onClick={() => void task.act(send)}
                >
                  <RotateCcw size={15} />
                  Retry
                </button>
              )}
            </div>
          </form>
        </Panel>
        <Panel title="Investigation context">
          <Sparkles color="#5bdfff" />
          <h3>{data.project.name}</h3>
          {rawIncidentId && (
            <section aria-label="Attached incident">
              <h3>Attached incident</h3>
              {incidentLoading && <p>Loading incident evidence…</p>}
              {incidentError && <Notice value={incidentError} />}
              {incident && (
                <dl>
                  <dt>Event</dt>
                  <dd>#{incident.id} · {incident.source}</dd>
                  <dt>Category</dt>
                  <dd>{incident.category}</dd>
                  <dt>Severity</dt>
                  <dd>{incident.severity}</dd>
                  <dt>Approximate location</dt>
                  <dd>{incident.location || "Not supplied"}</dd>
                  <dt>Upstream-reported status</dt>
                  <dd>{incident.status}</dd>
                </dl>
              )}
              <button type="button" onClick={clearIncident}>
                Clear attached incident
              </button>
            </section>
          )}
          <dl>
            <dt>Provider</dt>
            <dd>{data.project.config.provider}</dd>
            <dt>Requested model</dt>
            <dd>{data.project.config.model || "Unset"}</dd>
            <dt>AI security score</dt>
            <dd>
              {data.review && data.review.score !== null
                ? `${data.review.score} / 100 (${data.review.provider} / ${data.review.model})`
                : "Not scored"}
            </dd>
            <dt>Scanner score</dt>
            <dd>{data.scan ? `${data.scan.score} / 100` : "Not scanned"}</dd>
            <dt>Evidence sent</dt>
            <dd>AI review context, up to 20 findings, and 10 recent events</dd>
          </dl>
          <p>
            Sending includes project evidence and recent conversation history.
            The selected provider generates the response.
          </p>
          {data.scan?.findings.slice(0, 3).map((f) => (
            <p key={f.id}>
              <Badge tone={f.severity}>{f.severity}</Badge> {f.path}:{f.line}
            </p>
          ))}
        </Panel>
      </div>
    </>
  );
}
