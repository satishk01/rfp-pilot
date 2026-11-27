import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The SPA is served by FastAPI under /app (built output goes to ui/dist).
// In dev: VITE_API_URL=http://localhost:8080 npm run dev  (CORS-enabled backend).
export default defineConfig({
  plugins: [react()],
  base: "/app/",
  build: { outDir: "dist" },
});
