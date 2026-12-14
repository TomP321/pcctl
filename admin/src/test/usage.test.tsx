import { describe, expect, it, vi } from "vitest"
import { keepOnly } from "./column-filter"
import { fireEvent, render, screen, waitFor } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { MemoryRouter } from "react-router"
import { toast } from "sonner"
import type { Limits } from "@/api/types"
import { CopyButton } from "@/components/CopyButton"
import { CurrentLimits } from "@/features/usage/Limits"
import { Usage } from "@/features/usage/Usage"
import { windowsNow } from "@/features/usage/limits"
import { span } from "@/lib/format"

const now = 1796500000
const limits: Limits = {
    summary: {
        claude: {
            five_hour: {
                start: 0,
                start_resets: null,
                used_pct: 63,
                resets_at: now - 60,
                at: now - 7200,
                period_used: 63,
            },
            seven_day: {
                start: 0,
                start_resets: null,
                used_pct: 14,
                resets_at: now + 2 * 86400,
                at: now - 60,
                period_used: 14,
            },
        },
    },
    readings: [],
}

function render_(element: React.ReactNode, fetch: typeof globalThis.fetch) {
    vi.stubGlobal("fetch", fetch)
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(
        <QueryClientProvider client={client}>
            <MemoryRouter>{element}</MemoryRouter>
        </QueryClientProvider>,
    )
}

describe("current limits", () => {
    it("computes what is left and does not guess after a reset", () => {
        const [five, week] = windowsNow(limits, undefined, now)
        expect(five).toMatchObject({ resetAt: now - 60, used: null, left: null, resetsAt: null })
        expect(week).toMatchObject({ resetAt: null, used: 14, left: 86, resetsAt: now + 2 * 86400 })
    })
    it("formats spans in their two largest units", () => {
        expect(span(2 * 86400 + 4 * 3600 + 120)).toBe("2 d 4 h")
        expect(span(35 * 60)).toBe("35 min")
        expect(span(20)).toBe("less than a minute")
    })
    it("shows the percentage left and warns about old readings", async () => {
        vi.spyOn(Date, "now").mockReturnValue(now * 1000)
        render_(
            <CurrentLimits since="1d" />,
            vi.fn<typeof globalThis.fetch>().mockImplementation(async () => new Response(JSON.stringify(limits))),
        )
        expect(await screen.findByText("86% left")).toBeVisible()
        expect(screen.getByText("Unknown")).toBeVisible()
        expect(screen.getByText(/after the last reading: what was used since is not known/)).toBeVisible()
        expect(screen.getByText(/resets in 2 d/)).toBeVisible()
        expect(screen.getByText(/agents report their limits only while they work/)).toBeVisible()
        vi.restoreAllMocks()
    })
})

describe("refresh", () => {
    it("asks the agents for their limits and reads the cards again", async () => {
        const refreshed = {
            agents: {
                claude: { windows: { five_hour: { used_pct: 40 } }, error: null },
                codex: { windows: {}, error: "Codex reported no subscription limits." },
            },
        }
        const fetch = vi.fn<typeof globalThis.fetch>().mockImplementation(async (input, init) => {
            if (String(input).includes("/usage/agents")) return new Response(JSON.stringify({ rows: [], limits: {} }))
            if (init?.method !== "POST") return new Response(JSON.stringify({ summary: {}, readings: [] }))
            return new Response(JSON.stringify(refreshed))
        })
        const posted = () => fetch.mock.calls.filter(([, init]) => init?.method === "POST").map(([input]) => input)
        const read = () => fetch.mock.calls.filter(([input]) => String(input).includes("/monitor/limits")).length
        const done = vi.spyOn(toast, "success"),
            warned = vi.spyOn(toast, "warning")
        render_(<Usage />, fetch)
        expect(await screen.findByText("No subscription readings in the last 30 days.")).toBeVisible()
        const before = read()
        fireEvent.click(screen.getByRole("button", { name: "Refresh" }))
        await waitFor(() => expect(done).toHaveBeenCalledWith("Limits read: Claude Code"))
        expect(warned).toHaveBeenCalledWith("Codex reported no subscription limits.")
        expect(posted()).toEqual(["/api/admin/accounts/limits/refresh"])
        await waitFor(() => expect(read()).toBeGreaterThan(before))
        vi.restoreAllMocks()
    })
})

describe("copy all", () => {
    it("puts the whole text on the clipboard", async () => {
        const writeText = vi.fn<(text: string) => Promise<void>>().mockResolvedValue()
        vi.stubGlobal("navigator", { clipboard: { writeText } })
        render(<CopyButton text={"line one\nline two"} label="Copy all" />)
        fireEvent.click(screen.getByRole("button", { name: "Copy all" }))
        await waitFor(() => expect(writeText).toHaveBeenCalledWith("line one\nline two"))
    })
})

describe("usage table", () => {
    it("filters the rows by text, harness and model, and sums only the rows left", async () => {
        const row = {
            agent: "claude" as const,
            session: "session-one",
            model: "model-a",
            requests: 3,
            cost_usd: 1,
            priced: true,
            first: now - 600,
            last: now - 300,
            input: 100,
            cache_read: 10,
            cache_write: 5,
            output: 40,
            tokens: 155,
        }
        const rows = [
            row,
            { ...row, agent: "codex" as const, session: "session-two", model: "model-b", requests: 4, output: 60 },
        ]
        render_(
            <Usage />,
            vi
                .fn<typeof globalThis.fetch>()
                .mockImplementation(async (input) =>
                    String(input).includes("/usage/agents")
                        ? new Response(JSON.stringify({ rows, limits: {} }))
                        : new Response(JSON.stringify({ summary: {}, readings: [] })),
                ),
        )
        expect(await screen.findByText("7 requests")).toBeVisible()
        expect(screen.getByText("100 output")).toBeVisible()
        keepOnly(screen, "Harness", "codex")
        expect(screen.getByText("4 requests")).toBeVisible()
        expect(screen.getByText("60 output")).toBeVisible()
        expect(screen.getByText("1 of 2 rows")).toBeVisible()
        fireEvent.click(screen.getByRole("button", { name: "Clear filters" }))
        fireEvent.change(screen.getByLabelText("Filter rows"), { target: { value: "session-one" } })
        expect(screen.getByText("3 requests")).toBeVisible()
        expect(screen.getByRole("link", { name: "session-one" })).toHaveAttribute("href", "/sessions/session-one")
        fireEvent.change(screen.getByLabelText("Filter rows"), { target: { value: "" } })
        keepOnly(screen, "Model", "model-a")
        expect(screen.getByText("40 output")).toBeVisible()
    })
})
