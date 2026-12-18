import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";

function manualChunks(id: string) {
  if (!id.includes("node_modules")) {
    return undefined;
  }
  if (
    id.includes("/react/") ||
    id.includes("/react-dom/") ||
    id.includes("/scheduler/")
  ) {
    return "react-vendor";
  }
  if (
    id.includes("@tanstack/react-router") ||
    id.includes("@tanstack/router-core") ||
    id.includes("@tanstack/history")
  ) {
    return "router-vendor";
  }
  if (
    id.includes("@tanstack/react-query") ||
    id.includes("@tanstack/query-core")
  ) {
    return "query-vendor";
  }
  return undefined;
}

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "");
  const port = Number(env.VITE_PORT ?? "5174");
  const proxyTarget = env.VITE_API_PROXY_TARGET ?? "http://127.0.0.1:8740";
  const host = env.VITE_HOST ?? "127.0.0.1";
  // Vite always accepts localhost, *.localhost and IP addresses. Other host
  // names must be listed explicitly (comma separated) in VITE_ALLOWED_HOSTS.
  const allowedHosts = (env.VITE_ALLOWED_HOSTS ?? "")
    .split(",")
    .map((entry) => entry.trim())
    .filter(Boolean);

  return {
    plugins: [react()],
    build: {
      rollupOptions: {
        output: {
          manualChunks,
        },
      },
    },
    server: {
      host,
      port,
      strictPort: true,
      allowedHosts,
      proxy: {
        "/api": proxyTarget,
        "/healthz": proxyTarget,
      },
    },
    test: {
      environment: "jsdom",
      setupFiles: "./src/test/setup.ts",
      include: ["src/**/*.test.{ts,tsx}"],
      exclude: ["e2e/**", "node_modules/**"],
      // The frontend suite has several async-heavy files that become flaky
      // under Vitest's default worker fan-out on this machine.
      maxWorkers: 2,
      testTimeout: 10000,
      hookTimeout: 10000,
    },
  };
});
