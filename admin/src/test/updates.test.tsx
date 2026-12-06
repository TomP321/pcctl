import { afterEach, describe, expect, it, vi } from "vitest"
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { MemoryRouter } from "react-router"
import type { AccountReport, Accounts as AccountsDocument, AgentReport, Updates as UpdatesDocument } from "@/api/types"
import { Accounts } from "@/features/settings/Accounts"
import { Updates } from "@/features/settings/Updates"

const DAY = 86400000

function agent(overrides: Partial<AgentReport>): AgentReport {
    return {
        version: "1.0.0",
        method: "none",
        source: null,
        logged_in: false,
        auth: null,
        email: null,
        organization: null,
        plan: null,
        expires: null,
        plan_until: null,
        logged_in_at: null,
        stored: null,
        model: null,
        effort: null,
        models: [],
        ...overrides,
    }
}

function report(): AccountReport {
    return {
        agents: {
            claude: agent({
                version: "2.1.300",
                method: "browser",
                source: "home",
                logged_in: true,
                email: "user@example.com",
                plan: "max",
                expires: new Date(Date.now() + DAY).toISOString(),
                model: "claude-opus-5-5",
            }),
            codex: agent({ version: "0.174.0", auth: "Not logged in" }),
        },
        autonomous: true,
        lines: ["Claude Code: login stored in the home"],
        checked: new Date().toISOString(),
    }
}

function accounts(): AccountsDocument {
    const stored = { login: "subscription" as const, model: "", effort: "", secrets: {} }
    return {
        autonomous: true,
        agents: { claude: stored, codex: stored },
        status: ["Claude Code: login stored in the home"],
        report: report(),
        status_error: null,
    }
}

function updates(): UpdatesDocument {
    return {
        checked: new Date().toISOString(),
        software: [
            { name: "Sandbox image", installed: "owner/agent-sandbox:1.8.0-cpu", available: "1.9.0-cpu", update: true },
            { name: "Claude Code", installed: "2.1.300", available: "2.1.310", update: true },
            { name: "Codex", installed: "0.174.0", available: "0.174.0", update: false },
        ],
        suggestions: [
            {
                kind: "image",
                title: "Sandbox image 1.9.0-cpu is published",
                detail: "The sandbox runs owner/agent-sandbox:1.8.0-cpu.",
                agent: null,
                model: null,
                command: "cd /srv && git pull && docker compose pull && docker compose up -d",
            },
            {
                kind: "model",
                title: "Codex offers gpt-top",
                detail: "Most capable. It uses gpt-6.2-sol now.",
                agent: "codex",
                model: "gpt-top",
                command: null,
            },
        ],
        errors: ["The tags of owner/agent-sandbox on Docker Hub did not answer: it answered 503."],
    }
}

function view(page: "accounts" | "updates") {
    const fetch = vi.fn<typeof globalThis.fetch>().mockImplementation(async (input) => {
        const path = String(input)
        if (path === "/api/admin/accounts") return Response.json(accounts())
        if (path.startsWith("/api/admin/updates/dismiss")) return Response.json({ ...updates(), suggestions: [] })
        if (path.startsWith("/api/admin/updates")) return Response.json(updates())
        return new Response("{}", { status: 404 })
    })
    vi.stubGlobal("fetch", fetch)
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(
        <QueryClientProvider client={client}>
            <MemoryRouter>{page === "accounts" ? <Accounts /> : <Updates />}</MemoryRouter>
        </QueryClientProvider>,
    )
    return fetch
}

afterEach(() => vi.unstubAllGlobals())

describe("Logins in the sandbox", () => {
    it("shows how each agent logged in, as whom, until when, and a newer version", async () => {
        view("accounts")
        const claude = await screen.findByRole("article", { name: "Claude Code login" })
        expect(within(claude).getByText("Logged in, expiring soon")).toBeVisible()
        expect(within(claude).getByText("Subscription, logged in with the browser")).toBeVisible()
        expect(within(claude).getByText("user@example.com")).toBeVisible()
        expect(within(claude).getByText("Max")).toBeVisible()
        expect(within(claude).getByText("v2.1.300")).toBeVisible()
        expect(await within(claude).findByRole("link", { name: "2.1.310 available" })).toHaveAttribute(
            "href",
            "/settings/updates",
        )
        const codex = screen.getByRole("article", { name: "Codex login" })
        expect(within(codex).getByText("Not logged in")).toBeVisible()
        expect(within(codex).getByText("No login")).toBeVisible()
        expect(within(codex).queryByRole("link")).toBeNull()
    })
})

describe("Updates", () => {
    it("lists the versions and suggests the image, with its command, and the models", async () => {
        const fetch = view("updates")
        expect(await screen.findByText("Sandbox image 1.9.0-cpu is published")).toBeVisible()
        expect(screen.getByText(/docker compose pull/)).toBeVisible()
        expect(screen.getAllByText("Update available")).toHaveLength(2)
        expect(screen.getByText("Up to date")).toBeVisible()
        expect(screen.getByText(/Docker Hub did not answer/)).toBeVisible()
        fireEvent.click(screen.getByRole("button", { name: "Dismiss" }))
        await waitFor(() => expect(screen.getByText("Everything is up to date.")).toBeVisible())
        const dismissed = fetch.mock.calls.find(([input]) => String(input) === "/api/admin/updates/dismiss")!
        expect(JSON.parse(String(dismissed[1]!.body))).toEqual({ agent: "codex", model: "gpt-top" })
        fireEvent.click(screen.getByRole("button", { name: "Check now" }))
        await waitFor(() =>
            expect(fetch.mock.calls.some(([input]) => String(input) === "/api/admin/updates?refresh=true")).toBe(true),
        )
    })

    it("uses a suggested model", async () => {
        const fetch = view("updates")
        fireEvent.click(await screen.findByRole("button", { name: "Use gpt-top for Codex" }))
        await waitFor(() =>
            expect(
                fetch.mock.calls.some(
                    ([input, init]) => String(input) === "/api/admin/accounts" && init?.method === "PUT",
                ),
            ).toBe(true),
        )
        const put = fetch.mock.calls.find(
            ([input, init]) => String(input) === "/api/admin/accounts" && init?.method === "PUT",
        )!
        expect(JSON.parse(String(put[1]!.body))).toEqual({ codex: { model: "gpt-top" } })
    })
})
