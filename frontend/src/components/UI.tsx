import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { AlertCircle, LoaderCircle, X, FolderSearch } from "lucide-react";
import { errorText } from "../services/api";
export function Brand() {
  return (
    <div className="brand">
      <img src="/shield.svg" alt="" />
      <strong>ASA</strong>
      <span>
        Autonomous
        <br />
        Security Analyst
      </span>
    </div>
  );
}
export function Badge({
  children,
  tone = "",
}: {
  children: ReactNode;
  tone?: string;
}) {
  return (
    <span className={"badge " + tone.toLowerCase().replace(/ /g, "-")}>
      {children}
    </span>
  );
}
export function Heading({
  title,
  sub,
  action,
}: {
  title: string;
  sub?: string;
  action?: ReactNode;
}) {
  return (
    <header className="heading">
      <div>
        <h1>{title}</h1>
        {sub && <p>{sub}</p>}
      </div>
      {action}
    </header>
  );
}
export function Panel({
  title,
  action,
  children,
}: {
  title: string;
  action?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section className="panel">
      <div className="panelhead">
        <h2>{title}</h2>
        {action}
      </div>
      {children}
    </section>
  );
}
export function Empty({
  title,
  children,
}: {
  title: string;
  children?: ReactNode;
}) {
  return (
    <div className="empty">
      <FolderSearch size={32} />
      <h3>{title}</h3>
      {children && <p>{children}</p>}
    </div>
  );
}
export function useTask() {
  const [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const lock = useRef(false);
  async function act(f: () => Promise<void>) {
    if (lock.current) return;
    lock.current = true;
    setBusy(true);
    setError("");
    try {
      await f();
    } catch (e) {
      setError(errorText(e));
    } finally {
      lock.current = false;
      setBusy(false);
    }
  }
  return { busy, error, act, clear: () => setError("") };
}
export function Notice({ value }: { value: string }) {
  return value ? (
    <p role="alert" className="notice">
      <AlertCircle size={16} />
      {value}
    </p>
  ) : null;
}
export function Working() {
  return (
    <div role="status" className="loading">
      <LoaderCircle className="spin" /> Loading workspace…
    </div>
  );
}
export function Dialog({
  title,
  close,
  children,
}: {
  title: string;
  close: () => void;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = ref.current;
    d?.showModal();
    return () => d?.close();
  }, []);
  return (
    <dialog ref={ref} onCancel={close}>
      <div className="panelhead">
        <h2>{title}</h2>
        <button type="button" aria-label="Close" onClick={close}>
          <X size={18} />
        </button>
      </div>
      {children}
    </dialog>
  );
}
