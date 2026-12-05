import { describe, expect, it, vi } from "vitest"
import { fireEvent, render, screen, within } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { toast } from "sonner"
import { Prices } from "@/features/settings/Prices"

const table = {
    updated: "2026-12-05",
    source: "https://example.com/prices.json",
    models: [
        {
            model: "claude-example",
            input: 1,
            output: 5,
            cache_read: 0.0003,
            cache_write_5m: null,
            cache_write_1h: null,
        },
        { model: "gpt-example", input: 2, output: 6, cache_read: null, cache_write_5m: 2.5, cache_write_1h: null },
    ],
}
const report = {
    changed: true,
    updated: "2026-12-05",
    added: ["gpt-new"],
    changed_models: [{ model: "gpt-example", fields: { input: [3, 2] } }],
    kept: ["claude-example"],
}

function view(post: () => Promise<Response>, pending = 0) {
    const fetch = vi.fn<typeof globalThis.fetch>().mockImplementation(async (path, init) => {
        if (init?.method === "POST") return post()
        if (path === "/api/admin/prices") return Response.json(table)
        if (path === "/api/monitor/stats") return Response.json({ prices: { pending, updated: table.updated } })
        return new Response("{}", { status: 404 })
    })
    vi.stubGlobal("fetch", fetch)
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(
        <QueryClientProvider client={client}>
            <Prices />
        </QueryClientProvider>,
    )
    return fetch
}

describe("Prices", () => {
    it("lists and filters prices, with precise small rates", async () => {
        view(async () => Response.json(report))
        const row = (await screen.findByText("claude-example")).closest("tr")!
        expect(within(row).getByText("$0.0003")).toBeVisible()
        expect(within(row).getAllByText("—")).toHaveLength(2)
        expect(screen.getByText("Current table: 2026-12-05")).toBeVisible()
        expect(await screen.findByText("All sessions use the current prices.")).toBeVisible()
        fireEvent.change(screen.getByRole("textbox", { name: "Filter models" }), { target: { value: "gpt" } })
        expect(screen.queryByText("claude-example")).not.toBeInTheDocument()
        expect(screen.getByText("gpt-example")).toBeVisible()
    })

    it("posts with CSRF, disables the button and shows the changes and pending count", async () => {
        let finish: (value: Response) => void = () => {}
        const response = new Promise<Response>((resolve) => {
            finish = resolve
        })
        const fetch = view(() => response, 12)
        fireEvent.click(await screen.findByRole("button", { name: "Update prices" }))
        expect(await screen.findByRole("button", { name: "Updating…" })).toBeDisabled()
        finish(Response.json(report))
        expect(await screen.findByText("1 added, 1 changed")).toBeVisible()
        expect(screen.getByText("Added: gpt-new")).toBeVisible()
        expect(screen.getByText("Input: $3.00 → $2.00")).toBeVisible()
        expect(await screen.findByText("Recomputing 12 sessions with the new prices…")).toBeVisible()
        const [path, init] = fetch.mock.calls.find((call) => call[1]?.method === "POST")!
        expect(path).toBe("/api/admin/prices")
        expect(new Headers(init?.headers).get("X-Requested-With")).toBe("sandbox-admin")
    })

    it("shows an unchanged report", async () => {
        view(async () => Response.json({ ...report, changed: false, added: [], changed_models: [] }))
        fireEvent.click(await screen.findByRole("button", { name: "Update prices" }))
        expect(await screen.findByText("No changes.")).toBeVisible()
    })

    it("shows a failed update in the existing toast", async () => {
        const error = vi.spyOn(toast, "error")
        view(async () => Response.json({ detail: "Could not download prices" }, { status: 502 }))
        fireEvent.click(await screen.findByRole("button", { name: "Update prices" }))
        await vi.waitFor(() => expect(error).toHaveBeenCalledWith("Could not download prices"))
        expect(screen.getByRole("button", { name: "Update prices" })).toBeEnabled()
        error.mockRestore()
    })
})
