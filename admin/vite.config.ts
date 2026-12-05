import path from "node:path"
import tailwindcss from "@tailwindcss/vite"
import react from "@vitejs/plugin-react"
import { defineConfig } from "vitest/config"

export default defineConfig({
    base: "/admin/",
    plugins: [react(), tailwindcss()],
    resolve: { alias: { "@": path.resolve(import.meta.dirname, "./src") } },
    server: {
        proxy: process.env.SANDBOX_URL
            ? {
                  "/monitor": {
                      target: process.env.SANDBOX_URL,
                      secure: false,
                      changeOrigin: true,
                      // Sandboxes older than the admin accept the key only as a header: lift it from the cookie.
                      configure: (proxy) =>
                          proxy.on("proxyReq", (request) => {
                              const key = /(?:^|;\s*)sandbox_key=([^;]+)/.exec(
                                  request.getHeader("cookie")?.toString() ?? "",
                              )
                              if (
                                  key &&
                                  ["GET", "HEAD"].includes(request.method ?? "") &&
                                  !request.getHeader("authorization")
                              )
                                  request.setHeader("authorization", `Bearer ${decodeURIComponent(key[1])}`)
                          }),
                  },
              }
            : undefined,
    },
    test: { environment: "jsdom", setupFiles: ["./src/test/setup.ts"] },
})
