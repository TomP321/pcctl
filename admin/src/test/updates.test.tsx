import { afterEach, describe, expect, it, vi } from "vitest"
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { MemoryRouter } from "react-router"
import type {
    AccountReport,
    Accounts as AccountsDocument,
    AgentName,
    AgentReport,
    Updates as UpdatesDocument,
} from "@/api/types"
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
            opencode: agent({
                version: "2.4.1",
                method: "endpoint",
                source: "admin",
                logged_in: true,
                auth: "the endpoint answers: 2 models",
                model: "fixture-model",
                base_url: "http://endpoint.example/v1",
            }),
        },
        autonomous: true,
        lines: ["Claude Code: login stored in the home"],
        checked: new Date().toISOString(),
    }
}

function accounts(reported = report()): AccountsDocument {
    const stored = { login: "subscription" as const, model: "", effort: "", secrets: {} }
    const endpoint = { ...stored, login: "endpoint" as const, base_url: "http://endpoint.example/v1", context: 131072 }
    return {
        autonomous: true,
        agents: { claude: stored, codex: stored, opencode: endpoint },
        status: ["Claude Code: login stored in the home"],
        report: reported,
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
            { name: "OpenCode", installed: "2.4.1", available: "2.4.5", update: true },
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

function view(page: "accounts" | "updates", document = accounts()) {
    const fetch = vi.fn<typeof globalThis.fetch>().mockImplementation(async (input) => {
        const path = String(input)
        if (path === "/api/admin/accounts") return Response.json(document)
        const left = /^\/api\/admin\/accounts\/(\w+)\/logout$/.exec(path)
        if (left) {
            const after = report()
            after.agents[left[1] as AgentName] = agent({})
            return Response.json(accounts(after))
        }
        if (path.startsWith("/api/admin/updates/dismiss")) return Response.json({ ...updates(), suggestions: [] })
        if (path.startsWith("/api/admin/updates")) return Response.json(updates())
        return new Response("{}", { status: 404 })
    })
    vi.stubGlobal("fetch", fetch)
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const rendered = render(
        <QueryClientProvider client={client}>
            <MemoryRouter>{page === "accounts" ? <Accounts /> : <Updates />}</MemoryRouter>
        </QueryClientProvider>,
    )
    return { fetch, unmount: rendered.unmount }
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

    it("shows the endpoint of OpenCode, whether it answers, and its newer version", async () => {
        view("accounts")
        const opencode = await screen.findByRole("article", { name: "OpenCode login" })
        expect(within(opencode).getByText("Endpoint answers")).toBeVisible()
        expect(within(opencode).getByText("OpenAI-compatible endpoint")).toBeVisible()
        expect(within(opencode).getByText("Stored in these settings and given to every new container.")).toBeVisible()
        expect(within(opencode).getByText("Base URL")).toBeVisible()
        expect(within(opencode).getByText("http://endpoint.example/v1")).toBeVisible()
        expect(within(opencode).getByText("the endpoint answers: 2 models")).toBeVisible()
        expect(within(opencode).getByText("fixture-model")).toBeVisible()
        expect(within(opencode).getByText("v2.4.1")).toBeVisible()
        expect(await within(opencode).findByRole("link", { name: "2.4.5 available" })).toBeVisible()
    })

    it("says when the endpoint does not answer, and when none is set", async () => {
        const silent = report()
        silent.agents.opencode = agent({
            method: "endpoint",
            source: "admin",
            auth: "the endpoint does not answer (timed out)",
            model: "fixture-model",
            base_url: "http://endpoint.example/v1",
        })
        const { unmount } = view("accounts", accounts(silent))
        const opencode = await screen.findByRole("article", { name: "OpenCode login" })
        expect(within(opencode).getByText("Endpoint does not answer")).toBeVisible()
        expect(within(opencode).getByText("the endpoint does not answer (timed out)")).toBeVisible()
        unmount()
        const unset = report()
        unset.agents.opencode = agent({ version: "2.4.1", model: "" })
        view("accounts", accounts(unset))
        const none = await screen.findByRole("article", { name: "OpenCode login" })
        expect(within(none).getByText("Not logged in")).toBeVisible()
        expect(within(none).getByText("Set an OpenAI-compatible endpoint below.")).toBeVisible()
        expect(within(none).getByText("not set")).toBeVisible()
    })

    it("logs an agent out after a confirmation, and offers it only where there is a login", async () => {
        const { fetch } = view("accounts")
        const logouts = () => fetch.mock.calls.filter(([input]) => String(input).endsWith("/logout"))
        const claude = await screen.findByRole("article", { name: "Claude Code login" })
        expect(screen.queryByRole("button", { name: "Log out Codex" })).toBeNull()
        fireEvent.click(screen.getByRole("button", { name: "Log out OpenCode" }))
        expect(await screen.findByText(/the endpoint's API key is removed/)).toBeVisible()
        fireEvent.click(screen.getByRole("button", { name: "Cancel" }))
        await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull())
        fireEvent.click(within(claude).getByRole("button", { name: "Log out Claude Code" }))
        const dialog = await screen.findByRole("alertdialog")
        expect(within(dialog).getByText("Log out Claude Code?")).toBeVisible()
        expect(within(dialog).getByText(/forgets the login stored in its home/)).toBeVisible()
        expect(logouts()).toEqual([])
        fireEvent.click(within(dialog).getByRole("button", { name: "Log out" }))
        await waitFor(() => expect(screen.queryByRole("button", { name: "Log out Claude Code" })).toBeNull())
        expect(within(screen.getByRole("article", { name: "Claude Code login" })).getByText("No login")).toBeVisible()
        const [[path, init]] = logouts() as [[string, RequestInit]]
        expect([path, init.method]).toEqual(["/api/admin/accounts/claude/logout", "POST"])
        expect(new Headers(init.headers).get("X-Requested-With")).toBe("sandbox-admin")
    })

    it("shows OpenCode as not in the image when an older image reports two agents", async () => {
        const older = report()
        delete older.agents.opencode
        view("accounts", accounts(older))
        const opencode = await screen.findByRole("article", { name: "OpenCode login" })
        expect(within(opencode).getByText("Not in this image")).toBeVisible()
        expect(within(opencode).queryByText("Not logged in")).toBeNull()
        expect(within(screen.getByRole("article", { name: "Codex login" })).getByText("Not logged in")).toBeVisible()
    })
})

describe("Updates", () => {
    it("lists the versions and suggests the image, with its command, and the models", async () => {
        const { fetch } = view("updates")
        expect(await screen.findByText("Sandbox image 1.9.0-cpu is published")).toBeVisible()
        expect(screen.getByText(/docker compose pull/)).toBeVisible()
        expect(screen.getAllByText("Update available")).toHaveLength(3)
        expect(screen.getByText("Up to date")).toBeVisible()
        const opencode = screen.getByRole("row", { name: /OpenCode/ })
        expect(within(opencode).getByText("2.4.1")).toBeVisible()
        expect(within(opencode).getByText("2.4.5")).toBeVisible()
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
        const { fetch } = view("updates")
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
