import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, resolve } from "node:path";

const rootDir = resolve(import.meta.dirname, "..");
const frontendDir = resolve(rootDir, "frontend");
const backendDir = resolve(rootDir, "backend");
const pythonBin = resolve(backendDir, ".venv/bin/python");

if (!existsSync(pythonBin)) {
  console.error(
    "[ASA] Missing Python virtual environment at backend/.venv. Create it with:\n" +
      "  python3 -m venv backend/.venv && backend/.venv/bin/pip install -r backend/requirements.txt",
  );
  process.exit(1);
}

const args = new Set(process.argv.slice(2));
const backendOnly = args.has("--backend");
const prodStart = args.has("--start");

const specs = [
  {
    name: "backend",
    cmd: pythonBin,
    args: ["-m", "app.main"],
    cwd: backendDir,
    env: prodStart ? { ...process.env, ASA_DISABLE_RELOAD: "1" } : process.env,
  },
];

if (!backendOnly && !prodStart) {
  const requireFromFrontend = createRequire(resolve(frontendDir, "package.json"));
  const vitePkgDir = dirname(requireFromFrontend.resolve("vite/package.json"));
  const viteBin = resolve(vitePkgDir, "bin/vite.js");
  specs.push({
    name: "frontend",
    cmd: process.execPath,
    args: [viteBin],
    cwd: frontendDir,
  });
}

const children = specs.map((spec) => {
  const child = spawn(spec.cmd, spec.args, {
    cwd: spec.cwd,
    stdio: "inherit",
    env: spec.env || process.env,
  });
  child.on("exit", (code) => stop(code ?? 1));
  return child;
});

let closing = false;
function stop(code) {
  if (closing) return;
  closing = true;
  for (const child of children) {
    if (!child.killed) child.kill();
  }
  process.exit(code);
}

process.on("SIGINT", () => stop(0));
process.on("SIGTERM", () => stop(0));
