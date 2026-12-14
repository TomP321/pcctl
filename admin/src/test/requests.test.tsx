import { describe, expect, it, vi } from "vitest"
import { fireEvent, render, screen, within } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import type { RequestDetail, RequestRow } from "@/api/types"
import { Network } from "@/features/requests/Network"
import { address, bodyText, elapsed, failed, machineLabel, outcome } from "@/features/requests/request-rows"

const row: RequestRow = {
    id: "main~1796500000.5~0a0b0c0d",
    machine: "main",
    t: 1796500000.5,
    ms: 240,
    kind: "http",
    method: "POST",
    scheme: "https",
    host: "api.example.com",
    port: 443,
    path: "/v1/items?page=2",
    status: 201,
    program: "curl",
    pid: 77,
    request_size: 17,
    response_size: 2048,
}
const tunnel: RequestRow = {
    ...row,
    id: "s-cc136373-d463-4ebf-b05a-0d1426fce718~1796500010~01020304",
    machine: "s-cc136373-d463-4ebf-b05a-0d1426fce718",
    t: 1796500010,
    kind: "tunnel",
    method: null,
    scheme: null,
    host: "pinned.example.net",
    path: null,
    status: null,
    program: null,
    sent: 700,
    received: 5000,
    reason: "a client refused the recorder's certificate for this host",
}
const detail: RequestDetail = {
    ...row,
    command: "curl -d @body.json https://api.example.com/v1/items?page=2",
    request: {
        headers: [
            ["content-type", "application/json"],
            ["authorization", "Bearer [masked, 19 characters]"],
        ],
        size: 17,
        text: '{"hello":"world"}',
    },
    response: { headers: [["content-type", "image/png"]], size: 2048, base64: "iVBORw0KGgo=", clipped: true },
}

describe("request rows", () => {
    it("says what a row asked for, how it ended and which container it came from", () => {
        expect(address(row)).toBe("https://api.example.com/v1/items?page=2")
        expect(address({ ...row, port: 8443 })).toBe("https://api.example.com:8443/v1/items?page=2")
        expect(address(tunnel)).toBe("pinned.example.net:443")
        expect([outcome(row), outcome(tunnel), outcome({ ...row, status: null })]).toEqual([
            "201",
            "not read",
            "no answer",
        ])
        expect([failed(row), failed({ ...row, status: 404 }), failed({ ...tunnel, error: "refused" })]).toEqual([
            false,
            true,
            true,
        ])
        expect([machineLabel(tunnel.machine), machineLabel("main"), machineLabel("t-20261202-151937-8196")]).toEqual([
            "session",
            "sandbox",
            "task 8196",
        ])
        expect([elapsed(240), elapsed(2500), elapsed(12500)]).toEqual(["240 ms", "2.50 s", "12.5 s"])
        expect(bodyText({ headers: [], size: 9, text: '{"a":1}' })).toBe('{\n  "a": 1\n}')
        expect(bodyText({ headers: [], size: 9, text: "plain" })).toBe("plain")
        expect(bodyText({ headers: [], size: 9, base64: "AAEC" })).toBeNull()
    })
})

describe("network tab of a session", () => {
    it("lists the session's requests and opens one with its headers and bodies", async () => {
        const fetch = vi.fn<typeof globalThis.fetch>().mockImplementation(async (input) => {
            const url = String(input)
            if (url.includes("/api/monitor/requests/")) return new Response(JSON.stringify(detail))
            return new Response(JSON.stringify([row, tunnel]))
        })
        vi.stubGlobal("fetch", fetch)
        render(
            <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
                <Network id="cc136373-d463-4ebf-b05a-0d1426fce718" />
            </QueryClientProvider>,
        )
        expect(await screen.findByText("2 hosts")).toBeVisible()
        expect(screen.getByText("1 not read")).toBeVisible()
        expect(screen.getAllByRole("cell", { name: "session" })).toHaveLength(1)
        expect(screen.getAllByRole("cell", { name: "sandbox" })).toHaveLength(1)
        expect(String(fetch.mock.calls[0][0])).toBe(
            "/api/monitor/requests?session=cc136373-d463-4ebf-b05a-0d1426fce718&limit=2000&format=json",
        )
        fireEvent.click(screen.getByRole("button", { name: "/v1/items?page=2" }))
        const request = await screen.findByRole("region", { name: "Request" })
        expect(within(request).getByText("Bearer [masked, 19 characters]")).toBeVisible()
        expect(within(request).getByText(/"hello": "world"/)).toBeVisible()
        const response = screen.getByRole("region", { name: "Response" })
        expect(within(response).getByText(/only its first part was kept, not text: shown as base64/)).toBeVisible()
        expect(screen.getByText("curl (pid 77)")).toBeVisible()
        const asked = fetch.mock.calls.map(([input]) => String(input)).filter((url) => url.includes("/requests/"))
        expect(asked).toEqual(["/api/monitor/requests/main~1796500000.5~0a0b0c0d"])
        vi.unstubAllGlobals()
    })
})
