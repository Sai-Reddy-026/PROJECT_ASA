import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";
import { resolve } from "node:path";

export default defineConfig(({ mode }) => {
  const rootDir = resolve(import.meta.dirname, "..");
  const env = loadEnv(mode, rootDir, "");
  const backendHost = env.HOST || "127.0.0.1";
  const backendPort = env.PORT || "4010";
  const apiTarget =
    env.VITE_BACKEND_URL || `http://${backendHost}:${backendPort}`;

  return {
    envDir: "..",
    plugins: [react()],
    server: {
      host: "127.0.0.1",
      port: Number(env.VITE_PORT || 5173),
      proxy: {
        "/api": {
          target: apiTarget,
          changeOrigin: true,
        },
      },
    },
    build: {
      outDir: "dist",
      chunkSizeWarningLimit: 1300,
    },
  };
});
