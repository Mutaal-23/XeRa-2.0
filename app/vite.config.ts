import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Everything the adapter owns goes through the proxy. `npm run dev` must behave
// like the packaged app: one origin, no CORS, no absolute backend URLs.
const BACKEND = "http://127.0.0.1:8787";

const proxied = ["/api", "/health", "/ready", "/docs", "/openapi.json"];

export default defineConfig({
  plugins: [react()],
  build: {
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (
            id.includes("node_modules/three") ||
            id.includes("node_modules/@pixiv/three-vrm")
          ) {
            return "avatar";
          }
          if (id.includes("node_modules/react")) return "react";
        },
      },
    },
  },
  server: {
    port: 5173,
    proxy: Object.fromEntries(
      proxied.map((path) => [path, { target: BACKEND, changeOrigin: true }]),
    ),
  },
});
