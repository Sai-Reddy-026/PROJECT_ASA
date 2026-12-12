import { useEffect, useState } from "react";
import { api } from "../services/api";
import {
  DEFAULT_IMPORT_LIMITS,
  fetchImportLimits,
  formatBytes,
  formatLimitsSummary,
  formatSelectionSummary,
  readSources,
} from "../services/source";
import { useWorkspace } from "../context/WorkspaceContext";
import type { ImportLimits, Source } from "../types";
import { Dialog, Notice, useTask } from "./UI";

export function SourceControl() {
  const { data, base, refresh, notify } = useWorkspace(),
    task = useTask(),
    [open, O] = useState(false),
    [limits, setLimits] = useState<ImportLimits>(DEFAULT_IMPORT_LIMITS),
    [mode, M] = useState("upload"),
    [repo, R] = useState(
      data.project.repo.includes("/") ? data.project.repo : "",
    ),
    [files, F] = useState<Source[]>([]),
    [totalBytes, setTotalBytes] = useState(0),
    [excludedCount, setExcludedCount] = useState(0),
    [progress, setProgress] = useState("");

  useEffect(() => {
    fetchImportLimits()
      .then(setLimits)
      .catch(() => {});
  }, []);

  return (
    <>
      <button
        onClick={() => {
          task.clear();
          F([]);
          setTotalBytes(0);
          setExcludedCount(0);
          setProgress("");
          R(data.project.repo.includes("/") ? data.project.repo : "");
          O(true);
        }}
      >
        Update source
      </button>
      {open && (
        <Dialog
          title="Update source snapshot"
          close={() => {
            if (task.busy) return;
            O(false);
            task.clear();
          }}
        >
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void task.act(async () => {
                setProgress(
                  mode === "github"
                    ? "Connecting to GitHub and fetching eligible source files…"
                    : `Uploading ${files.length.toLocaleString()} files (${formatBytes(totalBytes)}) and running scan…`,
                );
                try {
                  await api(base + "/source", { mode, repo, files });
                  await refresh();
                  O(false);
                  notify("Source replaced and scan completed.");
                } finally {
                  setProgress("");
                }
              });
            }}
          >
            <p>
              This replaces the stored source and starts a new scan. Prior scan
              reports remain available.
            </p>
            <label>
              Source
              <select
                disabled={task.busy}
                value={mode}
                onChange={(e) => {
                  M(e.target.value);
                  F([]);
                  setTotalBytes(0);
                  setExcludedCount(0);
                  setProgress("");
                  task.clear();
                }}
              >
                <option value="upload">Local project folder</option>
                <option value="github">Public GitHub repository</option>
              </select>
            </label>
            {mode === "github" ? (
              <label>
                Repository
                <input
                  required
                  disabled={task.busy}
                  value={repo}
                  onChange={(e) => R(e.target.value)}
                  placeholder="owner/repository or https://github.com/owner/repository"
                />
                <small>Limits: {formatLimitsSummary(limits)}</small>
              </label>
            ) : (
              <label>
                Folder
                <input
                  type="file"
                  multiple
                  disabled={task.busy}
                  ref={(el) => el?.setAttribute("webkitdirectory", "")}
                  onChange={(e) => {
                    F([]);
                    setTotalBytes(0);
                    setExcludedCount(0);
                    const inputEl = e.currentTarget;
                    const list = inputEl.files;
                    void task.act(async () => {
                      try {
                        const selected = await readSources(
                          list,
                          limits,
                          setProgress,
                        );
                        F(selected.files);
                        setTotalBytes(selected.totalBytes);
                        setExcludedCount(selected.excludedCount);
                      } finally {
                        setProgress("");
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
            {progress && <small role="status">{progress}</small>}
            <Notice value={task.error} />
            <button
              className="primary"
              disabled={task.busy || (mode === "upload" && !files.length)}
            >
              {task.busy
                ? progress || "Updating…"
                : "Replace snapshot & scan"}
            </button>
          </form>
        </Dialog>
      )}
    </>
  );
}
