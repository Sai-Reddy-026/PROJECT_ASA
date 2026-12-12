import { LoaderCircle, RotateCcw, Sparkles } from "lucide-react";
import { useWorkspace } from "../context/WorkspaceContext";
import { Badge, Notice } from "./UI";

export function AiReviewButton({ label = "Run AI Review" }: { label?: string }) {
  const { data, reviewBusy, startAiReview } = useWorkspace();
  const cfg = data.project.config;
  const missingModel = !cfg.model.trim();
  return (
    <button
      className="primary"
      disabled={reviewBusy || missingModel}
      title={
        missingModel
          ? "Select an AI model in Settings before running AI Review"
          : `${cfg.provider} / ${cfg.model}`
      }
      onClick={() => void startAiReview()}
    >
      {reviewBusy ? <LoaderCircle size={16} className="spin" /> : <Sparkles size={16} />}
      {reviewBusy ? "Running AI Review…" : label}
    </button>
  );
}

export function AiReviewProgressBanner() {
  const { data, reviewBusy, reviewError, startAiReview } = useWorkspace();
  const rev = data.review;
  const err = reviewError || (rev?.status === "failed" ? rev.error || "" : "");

  return (
    <>
      {rev?.status === "running" && (
        <div className="panel reviewprogress" role="status">
          <div className="spread">
            <span>
              <LoaderCircle size={16} className="spin" />{" "}
              <strong>{rev.progress?.message || "Running AI Review…"}</strong>
            </span>
            <Badge>
              {rev.provider} / {rev.model}
            </Badge>
          </div>
          {rev.progress?.totalUnits > 0 && (
            <>
              <progress
                value={rev.progress.completedUnits}
                max={rev.progress.totalUnits}
              />
              <small>
                {rev.progress.completedUnits} / {rev.progress.totalUnits} review scope unit(s)
                {rev.progress.currentScope ? ` · ${rev.progress.currentScope}` : ""}
              </small>
            </>
          )}
        </div>
      )}
      {err && !reviewBusy && (
        <div className="reviewerror">
          <Notice value={err} />
          <button
            type="button"
            disabled={reviewBusy}
            onClick={() => void startAiReview()}
          >
            <RotateCcw size={15} />
            Retry AI Review
          </button>
        </div>
      )}
    </>
  );
}
