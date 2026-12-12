import { api } from "./api";
import type { ImportLimits, Source } from "../types";

export const DEFAULT_IMPORT_LIMITS: ImportLimits = {
  maxFiles: 1000,
  maxFileBytes: 512 * 1024,
  maxTotalBytes: 20 * 1024 * 1024,
  requestLimitBytes: Math.ceil(20 * 1024 * 1024 * 1.75) + 1000 * 512,
};

type SourceSelection = {
  files: Source[];
  totalBytes: number;
  excludedCount: number;
};

export function formatLimitsSummary(limits: ImportLimits): string {
  return `Up to ${limits.maxFiles.toLocaleString()} files · ${formatBytes(limits.maxFileBytes)} per file · ${formatBytes(limits.maxTotalBytes)} total`;
}

export function formatSelectionSummary(
  fileCount: number,
  totalBytes: number,
  excludedCount: number,
  limits: ImportLimits,
): string {
  const excludedNote = excludedCount
    ? `, ${excludedCount.toLocaleString()} excluded`
    : "";
  return `${fileCount.toLocaleString()} supported files selected (${formatBytes(totalBytes)} / ${formatBytes(limits.maxTotalBytes)} max${excludedNote})`;
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) {
    return `${(bytes / 1024).toFixed(1).replace(/\.0$/, "")} KB`;
  }
  return `${(bytes / (1024 * 1024)).toFixed(2).replace(/\.?0+$/, "")} MB`;
}

export async function fetchImportLimits(): Promise<ImportLimits> {
  return api<ImportLimits>("/import/limits");
}

function relativePath(file: File): string {
  return file.webkitRelativePath
    ? file.webkitRelativePath.split("/").slice(1).join("/") || file.name
    : file.name;
}

export async function readSources(
  list: FileList | null,
  limits: ImportLimits = DEFAULT_IMPORT_LIMITS,
  onProgress?: (status: string) => void,
): Promise<SourceSelection> {
  const allFiles = Array.from(list || []);
  const candidates: { file: File; rel: string }[] = [];
  for (const file of allFiles) {
    const rel = relativePath(file);
    const eligible =
      rel.length <= 260 &&
      /\.(jsx?|tsx?|mjs|cjs|py|json)$/i.test(file.name) &&
      !file.name.toLowerCase().endsWith("lock.json") &&
      !rel
        .split(/[\\/]/)
        .some(
          (segment) =>
            !segment ||
            segment.startsWith(".") ||
            ["node_modules", "dist", "build", "vendor"].includes(segment),
        );
    if (eligible) candidates.push({ file, rel });
  }
  const excludedCount = Math.max(0, allFiles.length - candidates.length);

  if (!candidates.length) {
    throw Error(
      "No supported source files found (hidden paths, lockfiles, and build/dependency folders are excluded).",
    );
  }
  if (candidates.length > limits.maxFiles) {
    throw Error(
      `Selected ${candidates.length.toLocaleString()} supported files, which exceeds the ${limits.maxFiles.toLocaleString()} file limit.`,
    );
  }

  const oversized = candidates.find((c) => c.file.size > limits.maxFileBytes);
  if (oversized) {
    throw Error(
      `File "${oversized.rel}" is ${formatBytes(oversized.file.size)}, which exceeds the ${formatBytes(limits.maxFileBytes)} per-file limit.`,
    );
  }

  const totalBytes = candidates.reduce((sum, c) => sum + c.file.size, 0);
  if (totalBytes > limits.maxTotalBytes) {
    throw Error(
      `Selected ${candidates.length.toLocaleString()} files totaling ${formatBytes(totalBytes)}, which exceeds the ${formatBytes(limits.maxTotalBytes)} total limit.`,
    );
  }

  const files: Source[] = [];
  const batchSize = 40;
  for (let i = 0; i < candidates.length; i += batchSize) {
    const chunk = candidates.slice(i, i + batchSize);
    onProgress?.(
      `Reading ${Math.min(i + chunk.length, candidates.length).toLocaleString()} / ${candidates.length.toLocaleString()} files (${formatBytes(totalBytes)})…`,
    );
    const loaded = await Promise.all(
      chunk.map(async ({ file, rel }) => ({
        path: rel,
        body: await file.text(),
      })),
    );
    files.push(...loaded);
  }

  const estimatedPayloadBytes = new Blob([JSON.stringify({ files })]).size;
  if (estimatedPayloadBytes > limits.requestLimitBytes) {
    throw Error(
      `Encoded upload size (${formatBytes(estimatedPayloadBytes)}) exceeds the ${formatBytes(limits.requestLimitBytes)} JSON request limit.`,
    );
  }

  return { files, totalBytes, excludedCount };
}
