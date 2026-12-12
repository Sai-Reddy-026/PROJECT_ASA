const API_BASE = (import.meta.env.VITE_API_BASE_URL || "/api").replace(
  /\/$/,
  "",
);

export async function api<T>(path: string, data?: unknown): Promise<T> {
  const r = await fetch(
    API_BASE + path,
    data === undefined
      ? { credentials: "include" }
      : {
          method: "POST",
          credentials: "include",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(data),
        },
  );
  const text = await r.text();
  let result: T & { error?: string } = {} as T & { error?: string };
  if (text) {
    try {
      result = JSON.parse(text);
    } catch {
      if (r.ok) throw new Error("Invalid response from server.");
    }
  }
  if (!r.ok)
    throw new Error(result.error || "Request failed (HTTP " + r.status + ").");
  return result;
}
export const errorText = (e: unknown) =>
  e instanceof Error ? e.message : "Request failed.";
export const when = (s: string) =>
  new Date(s).toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
export const keyStore = new Map<number, string>();
