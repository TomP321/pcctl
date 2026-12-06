import { describe, expect, it, vi } from "vitest"
import { keepOnly } from "./column-filter"
import { fireEvent, render, screen, within } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { MemoryRouter, useLocation, useNavigate } from "react-router"
import type { ModelStats, Session, StatsReport } from "@/api/types"
import { SessionsTable } from "@/features/sessions/Sessions"
import { Stats } from "@/features/stats/Stats"

function LocationProbe() {
    const { search } = useLocation()
    const navigate = useNavigate()
    return (
        <>
            <output aria-label="Query">{search}</output>
            <button onClick={() => void navigate(-1)}>Back</button>
        </>
    )
}

const base: Session = {
    id: "fixture",
    active: false,
    client: "fixture",
    key: null,
    started: "2026-12-04T12:00:00Z",
    last: null,
    video: false,
    calls: 5,
}
const now = Date.parse("2026-12-06T00:00:00Z") / 1000
const sessions: Session[] = [
    { ...base, id: "first", client: "first", duration_s: 300, cost_usd: 0.5 },
    {
        ...base,
        id: "second",
        client: "second",
        started: "2026-12-05T12:00:00Z",
        duration_s: 100,
        cost_usd: 2,
        calls: 10,
    },
    { ...base, id: "missing", client: "missing", started: null, calls: null },
]

function sessionOrder() {
    return screen
        .getAllByRole("row")
        .slice(1)
        .map((row) => within(row).getByRole("checkbox").getAttribute("aria-label"))
}

describe("session sorting", () => {
    function view(path = "/") {
        render(
            <MemoryRouter initialEntries={[path]}>
                <LocationProbe />
                <SessionsTable sessions={sessions} now={now} canDelete />
            </MemoryRouter>,
        )
    }
    const first = "Select session first",
        second = "Select session second",
        missing = "Select session missing"
    it("defaults to newest first, toggles sort directions, keeps missing last and remembers history", () => {
        view("/?other=preserved")
        expect(sessionOrder()).toEqual([second, first, missing])
        expect(screen.getByRole("columnheader", { name: "Started" })).toHaveAttribute("aria-sort", "descending")
        fireEvent.click(screen.getByRole("checkbox", { name: first }))
        fireEvent.click(screen.getByRole("button", { name: "Duration" }))
        expect(sessionOrder()).toEqual([first, second, missing])
        expect(screen.getByLabelText("Query")).toHaveTextContent("?other=preserved&sort=duration&dir=desc")
        expect(screen.getByRole("checkbox", { name: first })).toBeChecked()
        fireEvent.click(screen.getByRole("button", { name: "Duration" }))
        expect(sessionOrder()).toEqual([second, first, missing])
        expect(screen.getByRole("columnheader", { name: "Duration" })).toHaveAttribute("aria-sort", "ascending")
        fireEvent.click(screen.getByRole("button", { name: "Back" }))
        expect(sessionOrder()).toEqual([first, second, missing])
        expect(screen.getByRole("columnheader", { name: "Duration" })).toHaveAttribute("aria-sort", "descending")
        fireEvent.change(screen.getByLabelText("Filter sessions"), { target: { value: "first" } })
        expect(sessionOrder()).toEqual([first])
        expect(screen.getByRole("checkbox", { name: first })).toBeChecked()
    })
    it("restores a URL sort and sorts cost, calls and started in either direction", () => {
        view("/?sort=cost&dir=asc")
        expect(sessionOrder()).toEqual([first, second, missing])
        fireEvent.click(screen.getByRole("button", { name: "Cost" }))
        expect(sessionOrder()).toEqual([second, first, missing])
        expect(screen.getByLabelText("Query")).toHaveTextContent("?sort=cost&dir=desc")
        fireEvent.click(screen.getByRole("button", { name: "Calls" }))
        expect(sessionOrder()).toEqual([second, first, missing])
        fireEvent.click(screen.getByRole("button", { name: "Calls" }))
        expect(sessionOrder()).toEqual([first, second, missing])
        fireEvent.click(screen.getByRole("button", { name: "Started" }))
        expect(sessionOrder()).toEqual([second, first, missing])
        fireEvent.click(screen.getByRole("button", { name: "Started" }))
        expect(sessionOrder()).toEqual([first, second, missing])
    })
})

const tokens = { input: 100, cache_read: 20, cache_write: 0, output: 50 }
const model: ModelStats = {
    harness: "codex",
    model: "model-a",
    sessions: 2,
    runs: 3,
    requests: 8,
    tokens,
    cost_usd: 6,
    avg_cost_per_session: 3,
    avg_duration_s: 75,
    efforts: { high: 2, unknown: 1 },
    share_of_cost: 0.75,
    cost_unknown_runs: 1,
}
const stats: StatsReport = {
    since: "2026-11-06",
    until: "2026-12-06",
    key: null,
    keys: [
        { name: "admin", sessions: 3 },
        { name: "ci", sessions: 1 },
    ],
    sessions: 4,
    sessions_without_usage: 2,
    prices: { updated: "2026-12-05", pending: 21 },
    total: {
        cost_usd: 8,
        duration_s: 1000,
        requests: 20,
        tokens: { ...tokens, input: 1000 },
        avg_cost_per_session: 2,
        avg_duration_s: 250,
    },
    models: [
        {
            ...model,
            harness: "claude-code",
            model: "model-b",
            cost_usd: 2,
            avg_cost_per_session: 1,
            share_of_cost: 0.25,
        },
        model,
    ],
    harnesses: [],
    days: [{ date: "2026-12-04", sessions: 4, cost_usd: 8, duration_s: 1000 }],
    session_list: [
        {
            id: "session-long",
            started: "2026-12-04T13:00:00Z",
            key: "ci",
            cost_usd: 2,
            cost_unknown_runs: 1,
            duration_s: 400,
            requests: 12,
            tokens: { input: 900, cache_read: 0, cache_write: 0, output: 0 },
            models: ["model-b"],
            harnesses: ["claude-code"],
        },
        {
            id: "session-cost",
            started: "2026-12-04T12:00:00Z",
            key: "admin",
            cost_usd: 6,
            cost_unknown_runs: 0,
            duration_s: 100,
            requests: 8,
            tokens,
            models: ["model-a"],
            harnesses: ["codex"],
        },
    ],
}

function statsView(report: StatsReport, path = "/stats") {
    const fetch = vi.fn<typeof globalThis.fetch>().mockImplementation(async () => new Response(JSON.stringify(report)))
    vi.stubGlobal("fetch", fetch)
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(
        <QueryClientProvider client={client}>
            <MemoryRouter initialEntries={[path]}>
                <LocationProbe />
                <Stats />
            </MemoryRouter>
        </QueryClientProvider>,
    )
    return fetch
}

describe("Stats", () => {
    it("omits the recomputation note when prices are current", async () => {
        statsView({ ...stats, prices: { updated: "2026-12-05", pending: 0 } })
        expect(await screen.findByText(/Prices of 2026-12-05 \(LiteLLM\)/)).toBeVisible()
        expect(screen.queryByText(/Recomputing/)).not.toBeInTheDocument()
    })
    it("renders KPIs, model rankings, formatted averages, chart and links; changes period", async () => {
        statsView(stats)
        expect(await screen.findByText("Average cost per session")).toBeVisible()
        for (const [label, value] of [
            ["Sessions", "4"],
            ["Total cost", "$8.00"],
            ["Average cost per session", "$2.00"],
            ["Average duration", "4 min 10 s"],
            ["Input tokens", "1 K"],
            ["Output tokens", "50"],
            ["Cache read tokens", "20"],
            ["Cache write tokens", "0"],
        ]) {
            const card = screen.getByText(label, { selector: "p" }).parentElement!
            expect(within(card).getByText(value)).toBeVisible()
        }
        expect(screen.getByText(/Prices of 2026-12-05 \(LiteLLM\)/)).toHaveTextContent(
            "Recomputing 21 sessions with the new prices…",
        )
        const models = within(screen.getByRole("heading", { name: "Models" }).closest("section")!)
        const rows = models.getAllByRole("row")
        expect(rows[1]).toHaveTextContent("model-a")
        expect(rows[2]).toHaveTextContent("model-b")
        expect(rows[1]).toHaveTextContent("$3.00")
        expect(rows[1]).toHaveTextContent("1 min 15 s")
        expect(rows[1]).toHaveTextContent("75.0%")
        expect(rows[1]).toHaveTextContent("high (2), unknown (1)")
        expect(rows[1]).toHaveTextContent("1 unpriced")
        expect(rows[1]).toHaveTextContent("100")
        fireEvent.click(models.getByRole("button", { name: "Cost" }))
        expect(models.getAllByRole("row")[1]).toHaveTextContent("model-b")
        expect(models.getByRole("columnheader", { name: "Cost" })).toHaveAttribute("aria-sort", "ascending")
        expect(screen.getByText(/2 sessions have no cached usage report/)).toBeVisible()
        expect(screen.getByLabelText("2026-12-04: $8.00, 4 sessions")).toBeVisible()
        expect(screen.getAllByRole("link").map((link) => link.getAttribute("href"))).toEqual([
            "/settings/prices",
            "/sessions/session-cost",
            "/sessions/session-long",
        ])
    })
    it("lists every session in a table filtered by text and by the values of any column", async () => {
        statsView(stats)
        const table = within((await screen.findByRole("heading", { name: "Sessions" })).closest("section")!)
        const ids = () => table.getAllByRole("link").map((link) => link.textContent)
        expect(ids()).toEqual(["session-", "session-"])
        expect(table.getAllByRole("row")[1]).toHaveTextContent("$6.00")
        expect(table.getAllByRole("row")[2]).toHaveTextContent("1 unpriced")
        expect(table.getAllByRole("row")[2]).toHaveTextContent("900")
        keepOnly(table, "Models", "model-b")
        expect(table.getAllByRole("link").map((link) => link.getAttribute("href"))).toEqual(["/sessions/session-long"])
        expect(table.getByText("1 of 2 sessions")).toBeVisible()
        fireEvent.click(table.getByRole("button", { name: "Clear filters" }))
        fireEvent.change(table.getByLabelText("Filter sessions"), { target: { value: "admin" } })
        expect(table.getAllByRole("link").map((link) => link.getAttribute("href"))).toEqual(["/sessions/session-cost"])
        fireEvent.change(table.getByLabelText("Filter sessions"), { target: { value: "" } })
        keepOnly(table, "Harness", "claude-code")
        expect(table.getAllByRole("link").map((link) => link.getAttribute("href"))).toEqual(["/sessions/session-long"])
        fireEvent.click(table.getByRole("button", { name: "Clear filters" }))
        fireEvent.click(table.getByRole("button", { name: "Duration" }))
        expect(table.getAllByRole("link")[0]).toHaveAttribute("href", "/sessions/session-long")
    })
    it("filters numbers by ranges and keeps every value listed while filtering", async () => {
        statsView(stats)
        const table = within((await screen.findByRole("heading", { name: "Sessions" })).closest("section")!)
        const listed = (column: string) => {
            fireEvent.click(table.getByRole("button", { name: `Filter ${column}` }))
            const items = within(table.getByRole("dialog", { name: `${column} values` }))
                .getAllByRole("listitem")
                .map((item) => item.textContent)
            fireEvent.keyDown(document, { key: "Escape" })
            return items
        }
        expect(listed("Duration")).toEqual(["1 min – 5 min1", "5 min – 15 min1"])
        expect(listed("Input")).toEqual(["< 1k2"])
        keepOnly(table, "Duration", "5 min")
        expect(table.getAllByRole("link").map((link) => link.getAttribute("href"))).toEqual(["/sessions/session-long"])
        // the value left out by the duration stays listed, with no row
        expect(listed("Models")).toEqual(["model-a0", "model-b1"])
        expect(listed("Duration")).toEqual(["1 min – 5 min1", "5 min – 15 min1"])
        fireEvent.click(table.getByRole("button", { name: "Filter Duration" }))
        expect(table.getByLabelText(/^1 min – 5 min/)).not.toBeChecked()
        expect(table.queryByLabelText("Search Duration values")).toBeNull()
    })
    it("filters by preset, custom range and API key, keeping them in the address", async () => {
        vi.useFakeTimers({ toFake: ["Date"] })
        vi.setSystemTime(new Date(2026, 11, 5, 15, 0))
        const fetch = statsView(stats, "/stats?key=ci")
        expect(await screen.findByText("Average cost per session")).toBeVisible()
        const last = () => String(fetch.mock.calls.at(-1)![0])
        expect(last()).toBe("/api/monitor/stats?since=2026-11-06&until=2026-12-06&key=ci")
        expect(screen.getByLabelText("API key")).toHaveValue("ci")
        expect(screen.getByRole("option", { name: "admin (3)" })).toBeInTheDocument()
        fireEvent.click(screen.getByRole("button", { name: "7 days" }))
        await vi.waitFor(() => expect(last()).toBe("/api/monitor/stats?since=2026-11-29&until=2026-12-06&key=ci"))
        expect(screen.getByLabelText("Query")).toHaveTextContent("?key=ci&range=7d")
        fireEvent.change(screen.getByLabelText("API key"), { target: { value: "" } })
        await vi.waitFor(() => expect(last()).toBe("/api/monitor/stats?since=2026-11-29&until=2026-12-06"))
        fireEvent.click(screen.getByRole("button", { name: "Last month" }))
        await vi.waitFor(() => expect(last()).toBe("/api/monitor/stats?since=2026-11-01&until=2026-12-01"))
        fireEvent.click(screen.getByRole("button", { name: "Custom" }))
        fireEvent.change(screen.getByLabelText("From"), { target: { value: "2026-11-10" } })
        await vi.waitFor(() => expect(last()).toBe("/api/monitor/stats?since=2026-11-10&until=2026-12-01"))
        expect(screen.getByLabelText("Query")).toHaveTextContent("?from=2026-11-10&to=2026-11-30")
        fireEvent.click(screen.getByRole("button", { name: "All time" }))
        await vi.waitFor(() => expect(last()).toBe("/api/monitor/stats?"))
        vi.useRealTimers()
    })
    it("renders the empty period state", async () => {
        statsView({
            ...stats,
            sessions: 0,
            sessions_without_usage: 0,
            models: [],
            days: [],
            total: {
                cost_usd: 0,
                duration_s: 0,
                requests: 0,
                tokens: { input: 0, cache_read: 0, cache_write: 0, output: 0 },
                avg_cost_per_session: 0,
                avg_duration_s: 0,
            },
            session_list: [],
        })
        expect(await screen.findByText("No completed sessions with usage in this period.")).toBeVisible()
    })
})

describe("column filters", () => {
    it("list each column's values with the rows the other filters leave, and search the values", async () => {
        statsView(stats)
        const table = within((await screen.findByRole("heading", { name: "Sessions" })).closest("section")!)
        fireEvent.click(table.getByRole("button", { name: "Filter Key" }))
        const keys = within(table.getByRole("dialog", { name: "Key values" }))
        expect(keys.getAllByRole("checkbox").map((box) => box.closest("label")!.textContent)).toEqual(["admin1", "ci1"])
        fireEvent.change(keys.getByLabelText("Search Key values"), { target: { value: "ad" } })
        fireEvent.click(keys.getByRole("button", { name: "Only matches" }))
        expect(table.getByRole("button", { name: "Filter Key" })).toHaveAttribute("aria-pressed", "true")
        fireEvent.keyDown(document, { key: "Escape" })
        expect(table.queryByRole("dialog")).toBeNull()
        expect(table.getAllByRole("link").map((link) => link.getAttribute("href"))).toEqual(["/sessions/session-cost"])
        fireEvent.click(table.getByRole("button", { name: "Filter Models" }))
        const models = within(table.getByRole("dialog", { name: "Models values" }))
        expect(models.getAllByRole("checkbox").map((box) => box.closest("label")!.textContent)).toEqual([
            "model-a1",
            "model-b0",
        ])
        fireEvent.keyDown(document, { key: "Escape" })
        fireEvent.click(table.getByRole("button", { name: "Clear filters" }))
        expect(table.getAllByRole("link")).toHaveLength(2)
        expect(table.getByRole("button", { name: "Filter Key" })).toHaveAttribute("aria-pressed", "false")
    })
})
