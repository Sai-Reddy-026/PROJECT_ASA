export type Provider = "ollama" | "openai";
export type Config = {
  stack: string;
  provider: Provider;
  model: string;
  lat: number | null;
  lng: number | null;
  serverLocation: string;
  compact: boolean;
  notifications: boolean;
};
export type AiReviewSummary = {
  id: number;
  time: string;
  duration?: number;
  status: "running" | "completed" | "partial" | "failed";
  score: number | null;
  count: number;
  partial: boolean;
  provider: string;
  model: string;
  snapshotHash?: string;
  snapshotStale: boolean;
  error?: string | null;
};
export type Project = {
  id: number;
  name: string;
  demo: boolean;
  repo: string;
  config: Config;
  last: { time: string; count: number; score: number } | null;
  aiReview?: AiReviewSummary | null;
};
export type User = { id: number; name: string; email: string };
export type Finding = {
  id: string;
  title: string;
  description?: string;
  severity: string;
  category: string;
  path: string;
  line: number;
  startLine?: number;
  endLine?: number;
  evidence: string;
  solution: string;
  suggestion?: string;
  securityImpact?: string | null;
  needsVerification?: boolean;
};
export type Scan = {
  id: number;
  time: string;
  duration: number;
  findings: Finding[];
  score: number;
};
export type ReviewedRange = {
  path: string;
  startLine: number;
  endLine: number;
  chunks: number;
};
export type SkippedEntry = { path: string; reason: string };
export type FailedEntry = {
  path: string;
  startLine: number | null;
  endLine: number | null;
  reason: string;
};
export type ReviewCoverage = {
  reviewed: ReviewedRange[];
  skipped: SkippedEntry[];
  failed: FailedEntry[];
  missingScope: string[];
  totalFilesInSnapshot: number;
  reviewedFileCount: number;
};
export type ScoreReason = {
  findingId: string;
  severity: string;
  securityImpact: string;
  usedInScore: boolean;
  reason: string;
};
export type ReviewProgress = {
  stage: string;
  message: string;
  completedUnits: number;
  totalUnits: number;
  currentScope: string;
};
export type AiReview = {
  id: number;
  project: number;
  snapshotHash: string;
  snapshotStale: boolean;
  time: string;
  duration: number;
  status: "running" | "completed" | "partial" | "failed";
  partial: boolean;
  provider: string;
  model: string;
  score: number | null;
  scoreExplanation: string | null;
  scoreReasons: ScoreReason[];
  progress: ReviewProgress;
  coverage: ReviewCoverage;
  findings: Finding[];
  error: string | null;
  scopeNote: string;
};
export type ExplainResult = {
  findingId: string;
  path: string;
  startLine: number;
  endLine: number;
  explanation: string;
  provider: string;
  model: string;
};
export type Run = Omit<Scan, "findings"> & { count: number };
export type Incident = {
  requests: number | null;
  id: number;
  time: string;
  ip: string;
  location: string;
  category: string;
  status: string;
  severity: string;
  source: string;
  lat: number | null;
  lng: number | null;
  target: string;
};
export type Message = {
  role: "user" | "assistant";
  content: string;
  provider?: string;
  model?: string;
};
export type Workspace = {
  project: Project;
  snapshotHash?: string;
  scan: Scan | null;
  history: Run[];
  review: AiReview | null;
  reviewHistory: AiReviewSummary[];
  files: string[];
  events: Incident[];
  chats: Message[];
};
export type Source = { path: string; body: string };
export type ImportLimits = {
  maxFiles: number;
  maxFileBytes: number;
  maxTotalBytes: number;
  requestLimitBytes: number;
};
export type Proposal = {
  id: number;
  path: string;
  original: string;
  updated: string;
  explanation: string;
  provider?: string;
  model?: string;
};
