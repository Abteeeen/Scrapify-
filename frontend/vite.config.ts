import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Build straight into the FastAPI static mount so `python api.py` serves the
// app with no extra web server.
export default defineConfig({
  plugins: [react()],
  base: "/static/app/",
  build: {
    outDir: "../static/app",
    emptyOutDir: true,
  },
  server: {
    proxy: {
      "/api": "http://localhost:8000",
    },
  },
});
