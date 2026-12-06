import path from "node:path"
import tailwindcss from "@tailwindcss/vite"
import react from "@vitejs/plugin-react"
import { defineConfig } from "vitest/config"

export default defineConfig({
    base: "/admin/",
    plugins: [react(), tailwindcss()],
    resolve: { alias: { "@": path.resolve(import.meta.dirname, "./src") } },
    server: {
        fs: { allow: [".", "../sandbox/docs/clients"] },
        proxy: process.env.SANDBOX_URL
            ? {
                  "/api": {
                      target: process.env.SANDBOX_URL,
                      secure: false,
                      changeOrigin: true,
                      configure: (proxy) =>
                          proxy.on("proxyReq", (outgoing, incoming) => {
                              const origin = incoming.headers.origin
                              if (
                                  origin === `http://${incoming.headers.host}` ||
                                  origin === `https://${incoming.headers.host}`
                              ) {
                                  outgoing.setHeader("Origin", new URL(process.env.SANDBOX_URL!).origin)
                              }
                          }),
                  },
              }
            : undefined,
    },
    test: { environment: "jsdom", setupFiles: ["./src/test/setup.ts"] },
})
