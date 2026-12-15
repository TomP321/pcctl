import { describe, it, expect, vi } from "vitest"
import { toast } from "sonner"
import { render, screen, fireEvent, waitFor } from "@testing-library/react"
import { MemoryRouter, Routes, Route } from "react-router"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { api, ApiError, authEvent } from "@/api/client"
import { Login } from "@/features/login/Login"
import { SessionsTable } from "@/features/sessions/Sessions"
import { OverviewPanel } from "@/features/session/Overview"
import { SessionDetail } from "@/features/session/Session"
import { FilePreview } from "@/components/FilePreview"
import { fileKind } from "@/lib/file-kind"
import { duration, money, bytes, count } from "@/lib/format"
import type { Session, SessionUsage } from "@/api/types"
const response = (body: unknown, status = 200) =>
    new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } })
function mockFetch(...responses: Response[]) {
    const fetch = vi.fn<typeof globalThis.fetch>()
    responses.forEach((r) => fetch.mockResolvedValueOnce(r))
    vi.stubGlobal("fetch", fetch)
    return fetch
}
const tokens = { input: 100, cache_read: 20, cache_write: 0, output: 50 }
const total = { duration_s: 252, requests: 4, tokens, cost_usd: 0.39 }
const usage: SessionUsage = {
    session: "fixture",
    client: "client",
    key: "admin",
    started: "2026-01-01T00:00:00Z",
    last: "2026-01-01T00:04:12Z",
    duration_s: 252,
    calls: { task: 2 },
    runs: [
        {
            task: "t-fixture",
            harness: "codex",
            model: "gpt-test",
            effort: "high",
            started: "2026-01-01T00:00:00Z",
            ended: "2026-01-01T00:04:12Z",
            ...total,
        },
    ],
    total,
}
const session: Session = {
    id: "fixture",
    client: "client",
    key: "admin",
    started: usage.started,
    last: usage.last,
    calls: 2,
    video: false,
    duration_s: 252,
    cost_usd: 0.39,
    runs: usage.runs,
}
function overview() {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    return render(
        <QueryClientProvider client={client}>
            <OverviewPanel id="fixture" />
        </QueryClientProvider>,
    )
}
describe("API client", () => {
    it("sends session credentials and handles errors", async () => {
        const fetch = mockFetch(
            response([]),
            response({ error: "unavailable" }, 503),
            new Response("plain", { status: 400 }),
        )
        await api.sessions()
        expect(fetch).toHaveBeenCalledWith(
            "/api/monitor/sessions",
            expect.objectContaining({ credentials: "same-origin" }),
        )
        await expect(api.sessions()).rejects.toEqual(new ApiError(503, "unavailable"))
        await expect(api.sessions()).rejects.toThrow("plain")
    })
    it("notifies the app on 401", async () => {
        mockFetch(response({ error: "wrong key" }, 401))
        const listener = vi.fn()
        window.addEventListener(authEvent, listener, { once: true })
        await expect(api.sessions()).rejects.toThrow("wrong key")
        expect(sessionStorage.getItem("sandbox_key")).toBeNull()
        expect(listener).toHaveBeenCalledOnce()
    })
})
describe("login", () => {
    it("logs in with username and password", async () => {
        const fetch = mockFetch(response({ username: "admin" }))
        const success = vi.fn()
        render(<Login onLogin={success} />)
        fireEvent.change(screen.getByLabelText("Username"), { target: { value: "admin" } })
        fireEvent.change(screen.getByLabelText("Password"), { target: { value: "fixture-password" } })
        fireEvent.click(screen.getByRole("button", { name: "Sign in" }))
        await waitFor(() => expect(success).toHaveBeenCalledWith({ username: "admin" }))
        expect(fetch).toHaveBeenCalledWith(
            "/api/auth/login",
            expect.objectContaining({
                method: "POST",
                credentials: "same-origin",
                body: JSON.stringify({ username: "admin", password: "fixture-password" }),
            }),
        )
        expect(sessionStorage.getItem("sandbox_key")).toBeNull()
    })
    it("shows rejected credentials", async () => {
        mockFetch(response({ detail: "Invalid credentials" }, 401))
        render(<Login onLogin={vi.fn()} />)
        fireEvent.change(screen.getByLabelText("Username"), { target: { value: "admin" } })
        fireEvent.change(screen.getByLabelText("Password"), { target: { value: "bad" } })
        fireEvent.click(screen.getByRole("button", { name: "Sign in" }))
        expect(await screen.findByText("Invalid credentials")).toBeVisible()
    })
})
it("renders and filters sessions", () => {
    render(
        <MemoryRouter>
            <SessionsTable sessions={[session]} now={1796500000} />
        </MemoryRouter>,
    )
    expect(screen.getByText("client")).toBeVisible()
    expect(screen.getByText("codex · gpt-test · high")).toBeVisible()
    fireEvent.change(screen.getByLabelText("Filter sessions"), { target: { value: "not present" } })
    expect(screen.getByText("No matching sessions.")).toBeVisible()
})
it("renders report and handles old monitor", async () => {
    mockFetch(response(usage))
    const result = overview()
    expect(await screen.findByText("gpt-test")).toBeVisible()
    for (const label of ["codex", "high", "4 min 12 s", "$0.39"]) expect(screen.getByText(label)).toBeVisible()
    result.unmount()
    mockFetch(response({ error: "not found" }, 404), new Response("Old usage report"))
    overview()
    expect(await screen.findByText("Old usage report")).toBeVisible()
})
it("chooses file viewers", () => {
    const result = render(<FilePreview url="/api/monitor/image.png" name="image.png" size={12} />)
    expect(screen.getByRole("img")).toHaveAttribute("src", "/api/monitor/image.png")
    result.rerender(<FilePreview url="/api/monitor/video.mp4" name="video.mp4" size={12} />)
    expect(result.container.querySelector("video")).toHaveAttribute("preload", "metadata")
    result.rerender(<FilePreview url="/api/monitor/file.pdf" name="file.pdf" size={12} />)
    expect(screen.getByRole("link")).toHaveAttribute("target", "_blank")
    expect(fileKind("README.md", 999)).toBe("markdown")
    expect(fileKind("README.md", 1000001)).toBe("download")
})
it("formats values", () => {
    expect(duration(252)).toBe("4 min 12 s")
    expect(money(0.39)).toBe("$0.39")
    expect(money(null)).toBe("—")
    expect(bytes(1024)).toBe("1.0 KB")
    expect(count(1200000)).toBe("1.2 M")
})

describe("session tabs", () => {
    for (const hasVideo of [true, false]) {
        it(hasVideo ? "starts on Replay for a task video" : "starts on Overview without video", async () => {
            vi.stubGlobal(
                "fetch",
                vi.fn<typeof globalThis.fetch>().mockImplementation(async (input) => {
                    const path = String(input)
                    if (path.startsWith("/api/monitor/usage/session/")) return response(usage)
                    if (path === "/api/monitor/sessions") return response([session])
                    if (path.endsWith("/video"))
                        return response({
                            path,
                            entries: hasVideo ? [{ name: "screen-t-fixture.mp4", dir: false, size: 200 }] : [],
                        })
                    if (path.endsWith("/session.json")) return response({ started: 100, last: 130, ended: 130 })
                    if (path.endsWith("/monitor.json")) return response({ for_last: 130, video: "done" })
                    if (path.startsWith("/api/monitor/replay/"))
                        return response({
                            session: "fixture",
                            events: [],
                            videos: [
                                {
                                    name: "screen-t-fixture.mp4",
                                    path: "video/screen-t-fixture.mp4",
                                    task: "t-fixture",
                                    segments: [],
                                },
                            ],
                        })
                    return response({ path, entries: [] })
                }),
            )
            const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
            const view = render(
                <QueryClientProvider client={client}>
                    <MemoryRouter initialEntries={["/sessions/fixture"]}>
                        <Routes>
                            <Route path="/sessions/:id" element={<SessionDetail />} />
                        </Routes>
                    </MemoryRouter>
                </QueryClientProvider>,
            )
            await waitFor(() =>
                expect(screen.getByRole("tab", { name: hasVideo ? "Replay" : "Overview" })).toHaveAttribute(
                    "aria-selected",
                    "true",
                ),
            )
            expect(screen.getAllByRole("tab")[0]).toHaveTextContent(hasVideo ? "Replay" : "Overview")
            if (hasVideo) {
                await waitFor(() =>
                    expect(view.container.querySelector("video")).toHaveAttribute(
                        "src",
                        "/api/monitor/sessions/fixture/video/screen-t-fixture.mp4",
                    ),
                )
            } else {
                expect(screen.queryByRole("tab", { name: "Replay" })).toBeNull()
            }
        })
    }
})

describe("session deletion", () => {
    function detail(canDelete: boolean, active = false) {
        let name: string | undefined
        const fetch = vi.fn<typeof globalThis.fetch>().mockImplementation(async (input, options) => {
            const path = String(input)
            if (options?.method === "PUT") {
                name = (JSON.parse(String(options.body)) as { name: string }).name
                return response({ session: session.id, name })
            }
            if (path.endsWith("/stop")) return response({ session: session.id, stopping: ["s-fixture"] })
            if (options?.method === "DELETE") return response({ deleted: session.id, tasks: [], bytes: 10 })
            if (path === "/api/monitor/status") return response({ can_delete: canDelete })
            if (path === "/api/monitor/sessions") return response([{ ...session, active, name }])
            if (path.startsWith("/api/monitor/usage/session/")) return response(usage)
            if (path.endsWith("/session.json")) return response({ started: 100, last: 130, ended: 130 })
            if (path.endsWith("/monitor.json")) return response({ for_last: 130, video: "none" })
            return response({ path, entries: [] })
        })
        vi.stubGlobal("fetch", fetch)
        const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
        render(
            <QueryClientProvider client={client}>
                <MemoryRouter initialEntries={["/sessions/fixture"]}>
                    <Routes>
                        <Route path="/sessions/:id" element={<SessionDetail />} />
                        <Route path="/" element={<h1>Sessions list</h1>} />
                    </Routes>
                </MemoryRouter>
            </QueryClientProvider>,
        )
        return fetch
    }

    it("hides deletion for a viewer", async () => {
        detail(false)
        await screen.findByText("gpt-test")
        expect(screen.queryByRole("button", { name: "Delete session" })).toBeNull()
    })

    it("disables deletion for an active session", async () => {
        detail(true, true)
        expect(await screen.findByRole("button", { name: "Delete session" })).toBeDisabled()
    })

    it("confirms the records to remove, sends the key and returns to the list", async () => {
        const fetch = detail(true)
        const button = await screen.findByRole("button", { name: "Delete session" })
        await waitFor(() => expect(button).toBeEnabled())
        fireEvent.click(button)
        const dialog = screen.getByRole("alertdialog")
        expect(dialog).toHaveTextContent("fixture")
        expect(dialog).toHaveTextContent("Started")
        expect(dialog).toHaveTextContent("This cannot be undone.")
        expect(dialog).toHaveTextContent("terminal recordings, journal, commands and usage records")
        fireEvent.click(screen.getByRole("button", { name: "Cancel" }))
        expect(screen.queryByRole("alertdialog")).toBeNull()
        fireEvent.click(button)
        fireEvent.click(screen.getAllByRole("button", { name: "Delete session" }).at(-1)!)
        expect(await screen.findByText("Sessions list")).toBeVisible()
        expect(fetch).toHaveBeenCalledWith(
            "/api/monitor/sessions/fixture",
            expect.objectContaining({
                method: "DELETE",
                credentials: "same-origin",
                headers: { "X-Requested-With": "sandbox-admin" },
            }),
        )
    })

    it("renames the session and shows the new name", async () => {
        const fetch = detail(true)
        const button = await screen.findByRole("button", { name: "Rename" })
        await waitFor(() => expect(button).toBeEnabled())
        fireEvent.click(button)
        fireEvent.change(screen.getByRole("textbox", { name: "Session name" }), { target: { value: "Bank 3D" } })
        fireEvent.click(screen.getByRole("button", { name: "Save" }))
        await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull())
        expect(fetch).toHaveBeenCalledWith(
            "/api/monitor/sessions/fixture/name",
            expect.objectContaining({ method: "PUT", body: JSON.stringify({ name: "Bank 3D" }) }),
        )
        expect(await screen.findByRole("heading", { name: "Bank 3D" })).toBeVisible()
    })

    it("stops an active session after a confirmation", async () => {
        const fetch = detail(false, true)
        fireEvent.click(await screen.findByRole("button", { name: "Stop session" }))
        expect(screen.getByRole("alertdialog")).toHaveTextContent("cannot be started again")
        expect(fetch).not.toHaveBeenCalledWith("/api/admin/sessions/fixture/stop", expect.anything())
        fireEvent.click(screen.getAllByRole("button", { name: "Stop session" }).at(-1)!)
        expect(await screen.findByRole("button", { name: "Stopping…" })).toBeDisabled()
        expect(fetch).toHaveBeenCalledWith(
            "/api/admin/sessions/fixture/stop",
            expect.objectContaining({ method: "POST" }),
        )
    })

    it("offers no stop for an inactive session", async () => {
        detail(true)
        await waitFor(() => expect(screen.getByRole("button", { name: "Delete session" })).toBeEnabled())
        expect(screen.queryByRole("button", { name: "Stop session" })).toBeNull()
    })

    it("selects visible inactive sessions and deletes them sequentially", async () => {
        const fetch = mockFetch(response({ deleted: "fixture", tasks: [], bytes: 10 }))
        let finish: (value: Response) => void = () => {
            throw new Error("Request has not started")
        }
        fetch.mockImplementationOnce(
            () =>
                new Promise((resolve) => {
                    finish = resolve
                }),
        )
        const notify = vi.spyOn(toast, "error")
        const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
        render(
            <QueryClientProvider client={client}>
                <MemoryRouter>
                    <SessionsTable
                        now={1796500000}
                        canDelete
                        sessions={[
                            { ...session, active: false },
                            { ...session, id: "second", active: false },
                            { ...session, id: "running", active: true },
                        ]}
                    />
                </MemoryRouter>
            </QueryClientProvider>,
        )
        expect(screen.getByRole("checkbox", { name: "Select session running" })).toBeDisabled()
        fireEvent.change(screen.getByLabelText("Filter sessions"), { target: { value: "second" } })
        fireEvent.click(screen.getByRole("checkbox", { name: "Select visible sessions" }))
        expect(screen.getByRole("button", { name: "Delete 1 session" })).toBeVisible()
        fireEvent.change(screen.getByLabelText("Filter sessions"), { target: { value: "" } })
        fireEvent.click(screen.getByRole("checkbox", { name: "Select visible sessions" }))
        fireEvent.click(screen.getByRole("button", { name: "Delete 2 sessions" }))
        expect(screen.getByRole("alertdialog")).toHaveTextContent("These 2 sessions")
        fireEvent.click(screen.getAllByRole("button", { name: "Delete 2 sessions" }).at(-1)!)
        await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("1 / 2"))
        finish(response({ error: "the session is active" }, 409))
        await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull())
        expect(notify).toHaveBeenCalledWith("1 deleted, 1 failed", { description: "second: the session is active" })
        notify.mockRestore()
        const calls = fetch.mock.calls.map(([path, options]) => [path, options?.method])
        expect(calls).toEqual([
            ["/api/monitor/sessions/fixture", "DELETE"],
            ["/api/monitor/sessions/second", "DELETE"],
        ])
    })
})

describe("session files", () => {
    function detail(empty = false) {
        const task = "t-20261130-100000-aaaa"
        const base = "/api/monitor/workspace/fixture/" + task
        const fetch = vi.fn<typeof globalThis.fetch>().mockImplementation(async (input) => {
            const path = String(input)
            if (path === "/api/monitor/status") return response({ can_delete: false })
            if (path === "/api/monitor/sessions") return response([session])
            if (path.startsWith("/api/monitor/usage/session/")) return response(usage)
            if (path === "/api/monitor/sessions/fixture/workspace")
                return response(
                    empty
                        ? []
                        : [
                              { name: task, kind: "task", path: "/tasks/" + task, size: 1024, files: 2 },
                              { name: "session", kind: "session", path: "/workers/session/work", size: 12, files: 1 },
                          ],
                )
            if (path === base) return response({ path, entries: [{ name: "out files", dir: true, size: null }] })
            if (path === base + "/out%20files")
                return response({ path, entries: [{ name: "image #1.png", dir: false, size: 1024 }] })
            if (path === "/api/monitor/workspace/fixture/session")
                return response({ path, entries: [{ name: "script.py", dir: false, size: 12 }] })
            return response({ path, entries: [] })
        })
        vi.stubGlobal("fetch", fetch)
        const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
        render(
            <QueryClientProvider client={client}>
                <MemoryRouter initialEntries={["/sessions/fixture"]}>
                    <Routes>
                        <Route path="/sessions/:id" element={<SessionDetail />} />
                    </Routes>
                </MemoryRouter>
            </QueryClientProvider>,
        )
        return { task, base }
    }

    it("opens Files after Output and downloads with ordinary links", async () => {
        const { task, base } = detail()
        const tabs = screen.getAllByRole("tab")
        expect(tabs[tabs.findIndex((tab) => tab.textContent === "Output") + 1]).toHaveTextContent("Files")
        const header = screen.getByRole("link", { name: "Download session (.zip)" })
        expect(header).toHaveAttribute("href", "/api/monitor/zip/fixture")
        expect(header).toHaveAttribute("download", "session-fixture.zip")
        fireEvent.mouseDown(screen.getByRole("tab", { name: "Files" }), { button: 0 })
        expect(await screen.findByText(task)).toBeVisible()
        expect(screen.getByText("Session container")).toBeVisible()
        expect(screen.getByText("1.0 KB · 2 files")).toBeVisible()
        expect(screen.getByText("12 B · 1 file")).toBeVisible()
        const rootLinks = screen.getAllByRole("link", { name: "Download .zip" })
        expect(rootLinks.map((link) => link.getAttribute("href"))).toEqual([
            "/api/monitor/zip/fixture/" + task,
            "/api/monitor/zip/fixture/session",
        ])
        const folder = await screen.findByRole("button", { name: "out files" })
        expect(screen.getByRole("link", { name: "Download out files .zip" })).toHaveAttribute(
            "href",
            "/api/monitor/zip/fixture/" + task + "/out%20files",
        )
        fireEvent.click(folder)
        const file = await screen.findByRole("link", { name: "Download image #1.png" })
        expect(file).toHaveAttribute("href", base + "/out%20files/image%20%231.png")
        expect(file).toHaveAttribute("download", "image #1.png")
        fireEvent.click(screen.getByRole("button", { name: "image #1.png" }))
        expect(screen.getByRole("img", { name: "image #1.png" })).toHaveAttribute(
            "src",
            base + "/out%20files/image%20%231.png",
        )
        expect(await screen.findByRole("link", { name: "Download script.py" })).toHaveAttribute(
            "href",
            "/api/monitor/workspace/fixture/session/script.py",
        )
    })

    it("shows an empty state when there are no workspace roots", async () => {
        detail(true)
        fireEvent.mouseDown(screen.getByRole("tab", { name: "Files" }), { button: 0 })
        expect(await screen.findByText("No workspace files for this session.")).toBeVisible()
    })
})

it("shows users and keys for a signed-in administrator", async () => {
    vi.stubGlobal(
        "matchMedia",
        vi.fn(() => ({ matches: false, addEventListener: vi.fn(), removeEventListener: vi.fn() })),
    )
    const { Layout } = await import("@/app/Layout")
    mockFetch(response({ recording: { headless: true }, store: { free_gb: 20 }, sources: {}, now: 0 }))
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(
        <QueryClientProvider client={client}>
            <MemoryRouter>
                <Layout identity={{ username: "admin" }} />
            </MemoryRouter>
        </QueryClientProvider>,
    )
    expect(screen.getByRole("link", { name: "API keys" })).toHaveAttribute("href", "/settings/keys")
    expect(screen.getByRole("link", { name: "Users" })).toHaveAttribute("href", "/settings/users")
    expect(screen.queryByText("Users & keys")).toBeNull()
    expect(screen.getByText("admin")).toBeVisible()
})

it("returns to login when the authenticated monitor rejects the session", async () => {
    vi.stubGlobal(
        "matchMedia",
        vi.fn(() => ({ matches: false, addEventListener: vi.fn(), removeEventListener: vi.fn() })),
    )
    const { App } = await import("@/app/App")
    const fetch = vi.fn<typeof globalThis.fetch>().mockImplementation(async (path) => {
        return path === "/api/auth/me" ? response({ username: "admin" }) : response({ detail: "Sign in required" }, 401)
    })
    vi.stubGlobal("fetch", fetch)
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(
        <QueryClientProvider client={client}>
            <MemoryRouter>
                <App />
            </MemoryRouter>
        </QueryClientProvider>,
    )
    expect(await screen.findByLabelText("Username")).toBeVisible()
    expect(screen.getByText("Your session has expired. Sign in again.")).toBeVisible()
})
