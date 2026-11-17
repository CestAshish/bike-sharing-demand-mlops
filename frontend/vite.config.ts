import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In development the browser calls /api/..., and Vite forwards it to FastAPI.
// In Docker, nginx does the same forwarding (docker/web.nginx.conf.template).
const apiTarget = process.env.API_PROXY_TARGET ?? "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react()],
  build: { chunkSizeWarningLimit: 800 },
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: apiTarget,
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, ""),
      },
    },
  },
});
