import path from "node:path"
import tailwindcss from "@tailwindcss/vite"
import react from "@vitejs/plugin-react"
import { defineConfig } from "vitest/config"

export default defineConfig({
    base: "/admin/",
    plugins: [react(), tailwindcss()],
    resolve: { alias: { "@": path.resolve(import.meta.dirname, "./src") } },
    server: {
        proxy: process.env.SANDBOX_URL ? { "/monitor": { target: process.env.SANDBOX_URL, secure: false } } : undefined,
    },
    test: { environment: "jsdom", setupFiles: ["./src/test/setup.ts"] },
})
