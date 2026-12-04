import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The UI talks to the API through /api, so the browser never needs CORS and the
// API address can change (one instance now, nginx with two instances in S8).
const target = process.env.API_URL || "http://localhost:8000";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": { target, changeOrigin: true, rewrite: (p) => p.replace(/^\/api/, "") },
    },
  },
});
