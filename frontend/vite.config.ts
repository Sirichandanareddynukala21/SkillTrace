/// <reference types="vitest/config" />
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig, loadEnv } from "vite";

export default defineConfig(({ mode }) => {
  // Ports live in the repo-root .env, shared with the backend.
  const env = loadEnv(mode, "..", "");
  return {
    plugins: [react(), tailwindcss()],
    server: {
      port: 5173,
      strictPort: true,
      // In Docker the backend is another container (BACKEND_URL); on the host it is localhost.
      proxy: { "/api": process.env.BACKEND_URL ?? `http://localhost:${env.BACKEND_PORT ?? "8010"}` },
    },
  };
});
