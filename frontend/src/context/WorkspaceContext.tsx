import { useOutletContext } from "react-router-dom";
import type { AiReview, Workspace, User } from "../types";
export type WorkspaceContext = {
  data: Workspace;
  user: User;
  refresh: () => Promise<void>;
  base: string;
  notify: (s: string) => void;
  reviewBusy: boolean;
  reviewError: string;
  clearReviewError: () => void;
  startAiReview: () => Promise<AiReview | null>;
};
export const useWorkspace = () => useOutletContext<WorkspaceContext>();
