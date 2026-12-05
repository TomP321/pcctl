import { describe, expect, it, vi } from "vitest"
import { fireEvent, render, screen, within } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { MemoryRouter } from "react-router"
import type { ApiKey, AdminUser } from "@/api/types"
import { Keys } from "@/features/settings/Keys"
import { Users } from "@/features/settings/Users"

const key: ApiKey = {
    id: 1,
    name: "admin",
    type: "mcp",
    enabled: true,
    allowed_ips: [],
    created: 1796000000,
    last_used: null,
    preview: "sbx_abcd…",
}

function view(element: React.ReactNode, routes: Record<string, (init?: RequestInit) => unknown>) {
    const fetch = vi.fn<typeof globalThis.fetch>().mockImplementation(async (path, init) => {
        const answer = routes[`${init?.method ?? "GET"} ${String(path)}`]
        return answer
            ? new Response(JSON.stringify(answer(init)), { status: 200 })
            : new Response("{}", { status: 404 })
    })
    vi.stubGlobal("fetch", fetch)
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(
        <QueryClientProvider client={client}>
            <MemoryRouter>{element}</MemoryRouter>
        </QueryClientProvider>,
    )
    return fetch
}

describe("API keys", () => {
    it("creates a key of the chosen type and shows its value once", async () => {
        const fetch = view(<Keys />, {
            "GET /api/admin/keys": () => [key],
            "POST /api/admin/keys": (init) => ({
                key: { ...key, id: 2, ...JSON.parse(String(init?.body)) },
                value: "sbx_full_value_of_the_new_key",
            }),
        })
        const row = (await screen.findByText("admin")).closest("tr")!
        expect(within(row).getByText("Sandbox (MCP)")).toBeVisible()
        expect(within(row).getByText("Any")).toBeVisible()
        fireEvent.click(screen.getByRole("button", { name: "New key" }))
        const type = screen.getByLabelText("Type")
        expect(
            within(type)
                .getAllByRole("option")
                .map((option) => option.textContent),
        ).toEqual(["Sandbox (MCP)", "API"])
        fireEvent.change(screen.getByLabelText("Name"), { target: { value: "ci" } })
        fireEvent.change(type, { target: { value: "api" } })
        expect(screen.getByText(/backend's \/api\/v1 endpoints only/)).toBeVisible()
        fireEvent.change(screen.getByLabelText("Allowed IPs"), { target: { value: "203.0.113.7, 10.0.0.0/8\n" } })
        fireEvent.click(screen.getByRole("button", { name: "Create key" }))
        expect(await screen.findByLabelText("New key")).toHaveTextContent("sbx_full_value_of_the_new_key")
        const [path, init] = fetch.mock.calls.find((call) => call[1]?.method === "POST")!
        expect(path).toBe("/api/admin/keys")
        expect(JSON.parse(String(init?.body))).toEqual({
            name: "ci",
            type: "api",
            allowed_ips: ["203.0.113.7", "10.0.0.0/8"],
        })
        expect(new Headers(init?.headers).get("X-Requested-With")).toBe("sandbox-admin")
    })
    it("disables a key", async () => {
        const fetch = view(<Keys />, {
            "GET /api/admin/keys": () => [key],
            "PATCH /api/admin/keys/1": () => ({ ...key, enabled: false }),
        })
        fireEvent.click(await screen.findByRole("button", { name: "Disable admin" }))
        await vi.waitFor(() =>
            expect(fetch).toHaveBeenCalledWith(
                "/api/admin/keys/1",
                expect.objectContaining({ method: "PATCH", body: '{"enabled":false}' }),
            ),
        )
    })
})

describe("Users", () => {
    it("keeps the signed-in user from disabling or deleting themselves", async () => {
        const users: AdminUser[] = [
            { id: 1, username: "admin", enabled: true, created: 1796000000, last_login: null },
            { id: 2, username: "viewer", enabled: true, created: 1796000000, last_login: null },
        ]
        view(<Users identity={{ username: "admin" }} />, { "GET /api/admin/users": () => users })
        const own = (await screen.findByText("(you)")).closest("tr")!
        expect(within(own).getByRole("button", { name: "Disable" })).toBeDisabled()
        expect(within(own).getByRole("button", { name: "Delete admin" })).toBeDisabled()
        const other = screen.getByText("viewer").closest("tr")!
        expect(within(other).getByRole("button", { name: "Delete viewer" })).toBeEnabled()
        fireEvent.click(screen.getByRole("button", { name: "New user" }))
        fireEvent.change(screen.getByLabelText("Password"), { target: { value: "a-long-password" } })
        fireEvent.change(screen.getByLabelText("Repeat the password"), { target: { value: "different" } })
        expect(screen.getByText("The passwords differ.")).toBeVisible()
        expect(screen.getByRole("button", { name: "Create user" })).toBeDisabled()
    })
})
