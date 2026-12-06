import { describe, expect, it, vi } from "vitest"
import { fireEvent, render, screen, waitFor } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { MemoryRouter } from "react-router"
import type { Limits } from "@/api/types"
import { CopyButton } from "@/components/CopyButton"
import { Trace } from "@/features/journal/Trace"
import { CurrentLimits } from "@/features/usage/Limits"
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

describe("copy all", () => {
    it("puts the whole text on the clipboard", async () => {
        const writeText = vi.fn<(text: string) => Promise<void>>().mockResolvedValue()
        vi.stubGlobal("navigator", { clipboard: { writeText } })
        render(<CopyButton text={"line one\nline two"} label="Copy all" />)
        fireEvent.click(screen.getByRole("button", { name: "Copy all" }))
        await waitFor(() => expect(writeText).toHaveBeenCalledWith("line one\nline two"))
    })
    it("copies every journal line, not only the visible ones", async () => {
        const writeText = vi.fn<(text: string) => Promise<void>>().mockResolvedValue()
        render_(
            <Trace kind="log" />,
            vi.fn<typeof globalThis.fetch>().mockImplementation(async () => new Response("first\nsecond\n")),
        )
        vi.stubGlobal("navigator", { clipboard: { writeText } })
        fireEvent.click(await screen.findByRole("button", { name: "Copy all" }))
        await waitFor(() => expect(writeText).toHaveBeenCalledWith("first\nsecond\n"))
    })
})
