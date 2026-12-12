import { useCallback, useEffect, useState } from "react";
import { Badge, Heading, Notice, Panel, useTask } from "../components/UI";
import { useWorkspace } from "../context/WorkspaceContext";
import { api, keyStore } from "../services/api";
import type { Provider } from "../types";
export default function Settings() {
  const { data, base, user, refresh, notify } = useWorkspace(),
    p = data.project,
    c = p.config,
    task = useTask();
  const [tab, T] = useState("Model"),
    [name, N] = useState(p.name),
    [display, D] = useState(user.name),
    [stack, S] = useState(c.stack),
    [provider, V] = useState<Provider>(c.provider),
    [key, K] = useState(keyStore.get(p.id) || ""),
    [loc, G] = useState(c.serverLocation),
    [lat, A] = useState(String(c.lat ?? "")),
    [lng, B] = useState(String(c.lng ?? "")),
    [alerts, H] = useState(c.notifications),
    [compact, C] = useState(c.compact),
    [token, Z] = useState(""),
    [modelByProvider, setModelByProvider] = useState<Record<Provider, string>>({
      ollama: c.provider === "ollama" ? c.model : "",
      openai: c.provider === "openai" ? c.model : "",
    }),
    [models, setModels] = useState<string[]>([]),
    [cloudModels, setCloudModels] = useState<string[]>([]),
    [verifiedFlash, setVerifiedFlash] = useState<string[]>([]),
    [hasServerKey, setHasServerKey] = useState(false),
    [modelsLoading, setModelsLoading] = useState(false),
    [modelsError, setModelsError] = useState(""),
    [lastAction, setLastAction] = useState<"test" | "ollama" | "cloud" | null>(null),
    [testResult, setTestResult] = useState("");
  const model = modelByProvider[provider];
  const loadOllamaModels = useCallback(async () => {
    setLastAction("ollama");
    setModelsLoading(true);
    setModelsError("");
    try {
      const result = await api<{ models: string[] }>("/ai/ollama/models");
      setModels(result.models);
      setModelByProvider((current) =>
        current.ollama
          ? current
          : {
              ...current,
              ollama:
                result.models.find((tag) => tag === "qwen2.5:3b") ||
                result.models[0] ||
                "",
            },
      );
    } catch (e) {
      setModelsError(e instanceof Error ? e.message : "Could not load Ollama models.");
    } finally {
      setModelsLoading(false);
    }
  }, []);
  const loadCloudModels = useCallback(async (sessionKey: string) => {
    setLastAction("cloud");
    setModelsLoading(true);
    setModelsError("");
    try {
      const result = await api<{
        models: string[];
        verifiedFlash?: string[];
        defaultModel?: string;
      }>("/ai/openai/models", { apiKey: sessionKey.trim(), verify: true });
      setCloudModels(result.models || []);
      setVerifiedFlash(result.verifiedFlash || []);
      if (result.defaultModel) {
        setModelByProvider((current) =>
          current.openai ? current : { ...current, openai: result.defaultModel! },
        );
      }
    } catch (e) {
      setModelsError(e instanceof Error ? e.message : "Could not list cloud models.");
    } finally {
      setModelsLoading(false);
    }
  }, []);
  useEffect(() => {
    let active = true;
    api<{ openai?: { defaultModel?: string; hasServerKey?: boolean } }>("/ai/status")
      .then((res) => {
        if (!active) return;
        setHasServerKey(Boolean(res.openai?.hasServerKey));
        const defaultModel = res.openai?.defaultModel;
        if (defaultModel) {
          setModelByProvider((current) =>
            current.openai
              ? current
              : { ...current, openai: defaultModel },
          );
        }
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, []);
  useEffect(() => {
    if (provider === "ollama") void loadOllamaModels();
  }, [provider, loadOllamaModels]);
  useEffect(() => {
    if (provider === "openai" && (hasServerKey || key.trim())) {
      void loadCloudModels(key);
    }
  }, [provider, hasServerKey, loadCloudModels]);
  async function save() {
    if (tab === "Account") {
      const cleanDisplay = display.trim();
      if (!cleanDisplay) throw Error("Enter a display name.");
      await api("/profile", { name: cleanDisplay });
      window.dispatchEvent(new Event("asa-profile"));
    } else if (tab === "Project") {
      const cleanName = name.trim();
      if (!cleanName) throw Error("Enter a project name under 64 characters.");
      const parsedLat = lat.trim() === "" ? null : Number(lat);
      const parsedLng = lng.trim() === "" ? null : Number(lng);
      await api(base + "/settings", {
        scope: "project",
        name: cleanName,
        stack,
        serverLocation: loc,
        lat: parsedLat,
        lng: parsedLng,
      });
    } else if (tab === "Preferences") {
      await api(base + "/settings", {
        scope: "preferences",
        notifications: alerts,
        compact,
      });
    } else if (tab === "Model") {
      const cleanModel = model.trim();
      if (!cleanModel) {
        throw Error(
          provider === "ollama"
            ? "Select an installed Ollama model."
            : "Enter a valid model name.",
        );
      }
      await api(base + "/settings", {
        scope: "model",
        provider,
        model: cleanModel,
      });
      keyStore.set(p.id, key.trim());
    }
    await refresh();
    notify("Settings saved.");
  }
  async function testModel() {
    setLastAction("test");
    setTestResult("");
    const result = await api<{ ok: boolean; provider?: string; model: string }>("/ai/test", {
      provider,
      model,
      ...(provider === "openai" ? { apiKey: key.trim() } : {}),
    });
    if (!result.ok) throw Error("The model returned no response.");
    setTestResult(
      `${provider === "ollama" ? "Ollama" : "Gemini / Cloud"} model responded successfully (${result.provider || provider} / ${result.model}).`,
    );
  }
  return (
    <>
      <Heading
        title="Settings"
        sub="Manage project configuration, model access and workspace preferences."
      />
      <div className="tabs">
        {["Model", "Project", "Event source", "Preferences", "Account"].map(
          (t) => (
            <button
              key={t}
              className={t === tab ? "selected" : ""}
              onClick={() => {
                T(t);
                task.clear();
              }}
            >
              {t}
            </button>
          ),
        )}
      </div>
      <Panel title={tab === "Model" ? "AI provider" : tab}>
        <form
          className="settingsform"
          noValidate
          onSubmit={(e) => {
            e.preventDefault();
            void task.act(save);
          }}
        >
          {tab === "Model" && (
            <>
              <label>
                Inference provider
                <select
                  value={provider}
                  onChange={(e) => {
                    const v = e.target.value as Provider;
                    V(v);
                    setModelsError("");
                    task.clear();
                    setTestResult("");
                  }}
                >
                  <option value="ollama">Local · Ollama</option>
                  <option value="openai">Cloud · Gemini / OpenAI API</option>
                </select>
              </label>
              {provider === "ollama" ? (
                <>
                  <label>
                    Installed Ollama model
                    <select
                      required
                      value={model}
                      onChange={(e) => {
                        setModelByProvider((current) => ({
                          ...current,
                          ollama: e.target.value,
                        }));
                        task.clear();
                        setTestResult("");
                      }}
                    >
                      {!model && <option value="">Select an installed model</option>}
                      {model && !models.includes(model) && (
                        <option value={model}>{model} (not installed)</option>
                      )}
                      {models.map((tag) => (
                        <option key={tag} value={tag}>
                          {tag}
                        </option>
                      ))}
                    </select>
                  </label>
                  <div className="toolbar">
                    <button
                      type="button"
                      disabled={modelsLoading || task.busy}
                      onClick={() => void loadOllamaModels()}
                    >
                      {modelsLoading ? "Refreshing…" : "Refresh Models"}
                    </button>
                  </div>
                </>
              ) : (
                <>
                  {cloudModels.length > 0 && (
                    <label>
                      Verified account Flash / Cloud models
                      <select
                        value={cloudModels.includes(model) ? model : ""}
                        onChange={(e) => {
                          if (!e.target.value) return;
                          setModelByProvider((current) => ({
                            ...current,
                            openai: e.target.value,
                          }));
                          task.clear();
                          setTestResult("");
                        }}
                      >
                        <option value="">Select a discovered model or enter below</option>
                        {cloudModels.map((tag) => (
                          <option key={tag} value={tag}>
                            {tag}
                            {verifiedFlash.includes(tag) ? " (verified)" : ""}
                          </option>
                        ))}
                      </select>
                    </label>
                  )}
                  <label>
                    Model name
                    <input
                      required
                      value={model}
                      onChange={(e) => {
                        setModelByProvider((current) => ({
                          ...current,
                          openai: e.target.value,
                        }));
                        task.clear();
                        setTestResult("");
                      }}
                    />
                  </label>
                  <div className="toolbar">
                    <button
                      type="button"
                      disabled={modelsLoading || task.busy}
                      onClick={() => void loadCloudModels(key)}
                    >
                      {modelsLoading ? "Verifying…" : "Verify Flash Models"}
                    </button>
                    {verifiedFlash.length > 0 && (
                      <Badge tone="low">
                        {verifiedFlash.length} verified Flash ID(s)
                      </Badge>
                    )}
                  </div>
                </>
              )}
              {(task.error || modelsError) && (
                <div className="reviewerror">
                  <Notice value={task.error || modelsError} />
                  <button
                    type="button"
                    disabled={modelsLoading || task.busy}
                    onClick={() => {
                      if (lastAction === "ollama") void loadOllamaModels();
                      else if (lastAction === "cloud") void loadCloudModels(key);
                      else if (lastAction === "test") void task.act(testModel);
                      else void task.act(save);
                    }}
                  >
                    Retry
                  </button>
                </div>
              )}
              {provider === "openai" ? (
                <label>
                  API key
                  <input
                    type="password"
                    autoComplete="off"
                    placeholder="Use server key or enter a session key"
                    value={key}
                    onChange={(e) => {
                      K(e.target.value);
                      task.clear();
                      setTestResult("");
                    }}
                  />
                  <small>
                    Kept in browser memory and forwarded only for model
                    requests.
                  </small>
                </label>
              ) : (
                <p>
                  Install Ollama on the backend host and pull models manually.
                  Set OLLAMA_URL on the server for another model host.
                </p>
              )}
              <div className="toolbar">
                <button
                  type="button"
                  disabled={!model.trim() || task.busy}
                  onClick={() => void task.act(testModel)}
                >
                  Test Model
                </button>
              </div>
              {testResult && <p role="status">{testResult}</p>}
            </>
          )}
          {tab === "Project" && (
            <>
              <label>
                Project name
                <input
                  value={name}
                  required
                  onChange={(e) => N(e.target.value)}
                />
              </label>
              <label>
                Technology stack
                <input value={stack} onChange={(e) => S(e.target.value)} />
              </label>
              <label>
                Repository / source
                <input readOnly value={p.repo} />
              </label>
              <label>
                Protected server location
                <input value={loc} onChange={(e) => G(e.target.value)} />
              </label>
              <div className="twocol">
                <label>
                  Latitude
                  <input
                    type="number"
                    step="any"
                    min="-85"
                    max="85"
                    value={lat}
                    onChange={(e) => A(e.target.value)}
                  />
                </label>
                <label>
                  Longitude
                  <input
                    type="number"
                    step="any"
                    min="-180"
                    max="180"
                    value={lng}
                    onChange={(e) => B(e.target.value)}
                  />
                </label>
              </div>
            </>
          )}
          {tab === "Preferences" && (
            <>
              <label className="check">
                <input
                  type="checkbox"
                  checked={alerts}
                  onChange={(e) => H(e.target.checked)}
                />
                Show critical alert banner in Threat Monitor
              </label>
              <label className="check">
                <input
                  type="checkbox"
                  checked={compact}
                  onChange={(e) => C(e.target.checked)}
                />
                Compact workspace spacing
              </label>
            </>
          )}
          {tab === "Account" && (
            <>
              <label>
                Display name
                <input
                  required
                  value={display}
                  onChange={(e) => D(e.target.value)}
                />
              </label>
              <label>
                Email
                <input readOnly value={user.email} />
              </label>
              <small>
                Account access uses verified email and an HTTP-only session
                cookie.
              </small>
            </>
          )}
          {tab === "Event source" ? (
            <>
              <p>
                Configure your application or monitoring service to POST trusted
                event records. Supply coordinates when your source has an
                approximate location.
              </p>
              <pre>
                {"POST /api/ingest/" +
                  p.id +
                  "\nAuthorization: Bearer <token>\nContent-Type: application/json"}
              </pre>
              <button
                type="button"
                disabled={task.busy}
                onClick={() =>
                  task.act(async () => {
                    const r = await api<{ token: string }>(base + "/token", {});
                    Z(r.token);
                  })
                }
              >
                Issue new token
              </button>
              <small>
                Replaces the previous token. Copy the new token before leaving
                this page.
              </small>
              {token && (
                <textarea readOnly aria-label="Ingestion token" value={token} />
              )}
            </>
          ) : (
            <button className="primary" disabled={task.busy}>
              {task.busy ? "Saving…" : "Save changes"}
            </button>
          )}
          {tab !== "Model" && <Notice value={task.error} />}
        </form>
      </Panel>
    </>
  );
}
