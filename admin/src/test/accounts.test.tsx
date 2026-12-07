import { describe, expect, it, vi } from "vitest"
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { toast } from "sonner"
import type { Accounts as AccountsDocument, AccountLogin } from "@/api/types"
import { Accounts } from "@/features/settings/Accounts"

function accounts(): AccountsDocument {
    return {
        autonomous: true,
        agents: {
            claude: {
                login: "api-key",
                model: "claude-opus-5-5",
                effort: "",
                secrets: {
                    claude_code_oauth_token: { set: false, hint: null },
                    anthropic_api_key: { set: true, hint: "…abcd" },
                },
            },
            codex: {
                login: "subscription",
                model: "gpt-6.2-sol",
                effort: "high",
                secrets: { openai_api_key: { set: false, hint: null }, codex_auth_json: { set: false, hint: null } },
                choices: [
                    { model: "gpt-6.2-sol", label: "GPT-6.2-Sol", description: "Everyday coding", offered: true },
                    { model: "gpt-fixture", label: null, description: "Most capable", offered: false },
                ],
            },
            opencode: {
                login: "endpoint",
                model: "fixture-model",
                effort: "",
                base_url: "http://endpoint.example/v1",
                context: 131072,
                secrets: { opencode_endpoint_key: { set: true, hint: "…-key" } },
                choices: [
                    { model: "fixture-model", label: null, description: null, offered: true },
                    { model: "fixture-other", label: null, description: null, offered: true },
                ],
            },
        },
        status: ["Claude Code: API key set in the admin settings", "Codex: Logged in using ChatGPT"],
        status_error: null,
    }
}

type Handler = (path: string, init: RequestInit | undefined) => Response | Promise<Response> | undefined

function view(handler: Handler = () => undefined, document = accounts()) {
    const fetch = vi.fn<typeof globalThis.fetch>().mockImplementation(async (input, init) => {
        const path = String(input)
        const answer = await handler(path, init)
        if (answer) return answer
        if (path === "/api/admin/accounts" && init?.method === "GET") return Response.json(document)
        if (path === "/api/admin/accounts" && init?.method === "PUT") return Response.json(document)
        return new Response("{}", { status: 404 })
    })
    vi.stubGlobal("fetch", fetch)
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(
        <QueryClientProvider client={client}>
            <Accounts />
        </QueryClientProvider>,
    )
    return fetch
}

function card(title: string) {
    return screen.getByText(title, { selector: "[data-slot=card-title]" }).closest("[data-slot=card]") as HTMLElement
}

function sent(fetch: ReturnType<typeof view>, method: string, path = "/api/admin/accounts") {
    const calls = fetch.mock.calls.filter(([input, init]) => String(input) === path && init?.method === method)
    return calls.map(([, init]) => ({
        body: init?.body ? (JSON.parse(String(init.body)) as unknown) : undefined,
        csrf: new Headers(init?.headers).get("X-Requested-With"),
    }))
}

describe("Accounts", () => {
    it("shows the stored state without secrets and the sandbox status", async () => {
        view()
        expect(await screen.findByText("Claude Code: API key set in the admin settings")).toBeVisible()
        expect(screen.getByText("Codex: Logged in using ChatGPT")).toBeVisible()
        const claude = card("Claude Code")
        expect(within(claude).getByRole("radio", { name: "API key" })).toBeChecked()
        expect(within(claude).getByText("set (…abcd)")).toBeVisible()
        expect(within(claude).getByLabelText("Model")).toHaveValue("claude-opus-5-5")
        expect(within(claude).getByLabelText("Effort")).toHaveValue("")
        expect(within(claude).getByRole("button", { name: "Save Claude Code" })).toBeDisabled()
        const codex = card("Codex")
        expect(within(codex).getByRole("radio", { name: "Subscription" })).toBeChecked()
        expect(within(codex).getByLabelText("Effort")).toHaveValue("high")
        expect(within(codex).getByRole("button", { name: "Log in with the browser" })).toBeVisible()
        expect(screen.getByRole("switch", { name: "Agents act without asking for permission" })).toBeChecked()
    })

    it("saves only the changed fields with the CSRF header", async () => {
        const fetch = view()
        await screen.findByText("Codex: Logged in using ChatGPT")
        const codex = card("Codex")
        const model = within(codex).getByLabelText("Model")
        expect(
            within(model)
                .getAllByRole("option")
                .map((option) => option.textContent),
        ).toEqual(["GPT-6.2-Sol (gpt-6.2-sol)", "gpt-fixture"])
        expect(within(model).getByRole("group", { name: "Offered by the account" })).toBeInTheDocument()
        expect(within(codex).getByText("Everyday coding")).toBeVisible()
        fireEvent.change(model, { target: { value: "gpt-fixture" } })
        expect(within(codex).getByText("Most capable")).toBeVisible()
        fireEvent.change(within(codex).getByLabelText("Effort"), { target: { value: "high" } })
        fireEvent.click(within(codex).getByRole("button", { name: "Save Codex" }))
        await waitFor(() => expect(sent(fetch, "PUT")).toHaveLength(1))
        expect(sent(fetch, "PUT")[0]).toEqual({ body: { codex: { model: "gpt-fixture" } }, csrf: "sandbox-admin" })
        const claude = card("Claude Code")
        fireEvent.click(within(claude).getByRole("button", { name: "Replace" }))
        fireEvent.change(within(claude).getByLabelText("Anthropic API key"), { target: { value: "sk-ant-new" } })
        fireEvent.click(within(claude).getByRole("button", { name: "Save Claude Code" }))
        await waitFor(() => expect(sent(fetch, "PUT")).toHaveLength(2))
        expect(sent(fetch, "PUT")[1]!.body).toEqual({ claude: { secrets: { anthropic_api_key: "sk-ant-new" } } })
        fireEvent.click(screen.getByRole("switch", { name: "Agents act without asking for permission" }))
        await waitFor(() => expect(sent(fetch, "PUT")).toHaveLength(3))
        expect(sent(fetch, "PUT")[2]!.body).toEqual({ autonomous: false })
    })

    it("sets the endpoint of OpenCode and sends only what changed", async () => {
        const fetch = view()
        await screen.findByText("Codex: Logged in using ChatGPT")
        const opencode = card("OpenCode")
        const methods = within(opencode).getAllByRole("radio")
        expect(methods.map((method) => method.getAttribute("value"))).toEqual(["endpoint", "none"])
        expect(within(opencode).getByRole("radio", { name: "OpenAI-compatible endpoint" })).toBeChecked()
        expect(within(opencode).queryByRole("button", { name: "Log in with the browser" })).toBeNull()
        expect(within(opencode).getByLabelText("Base URL")).toHaveValue("http://endpoint.example/v1")
        expect(within(opencode).getByText("set (…-key)")).toBeVisible()
        const model = within(opencode).getByLabelText("Model")
        expect(model.tagName).toBe("INPUT")
        expect(model).toHaveValue("fixture-model")
        const suggested = Array.from(opencode.querySelectorAll("datalist option"))
        expect(suggested.map((option) => option.getAttribute("value"))).toEqual(["fixture-model", "fixture-other"])
        expect(within(opencode).getByLabelText("Context window")).toHaveValue(131072)
        expect(within(opencode).getByLabelText("Effort")).toHaveValue("")
        expect(within(opencode).getByRole("button", { name: "Save OpenCode" })).toBeDisabled()
        fireEvent.change(within(opencode).getByLabelText("Base URL"), {
            target: { value: " http://other.example:8080/v1 " },
        })
        fireEvent.change(model, { target: { value: "fixture-typed" } })
        fireEvent.change(within(opencode).getByLabelText("Context window"), { target: { value: "65536" } })
        fireEvent.click(within(opencode).getByRole("button", { name: "Replace" }))
        fireEvent.change(within(opencode).getByLabelText("API key (optional)"), { target: { value: "new-key" } })
        fireEvent.click(within(opencode).getByRole("button", { name: "Save OpenCode" }))
        await waitFor(() => expect(sent(fetch, "PUT")).toHaveLength(1))
        expect(sent(fetch, "PUT")[0]).toEqual({
            body: {
                opencode: {
                    model: "fixture-typed",
                    base_url: "http://other.example:8080/v1",
                    context: 65536,
                    secrets: { opencode_endpoint_key: "new-key" },
                },
            },
            csrf: "sandbox-admin",
        })
    })

    it("keeps the stored context window when the field is emptied, and None hides the endpoint", async () => {
        const fetch = view()
        await screen.findByText("Codex: Logged in using ChatGPT")
        const opencode = card("OpenCode")
        fireEvent.change(within(opencode).getByLabelText("Context window"), { target: { value: "" } })
        expect(within(opencode).getByRole("button", { name: "Save OpenCode" })).toBeDisabled()
        fireEvent.click(within(opencode).getByRole("radio", { name: "None" }))
        for (const label of ["Base URL", "Model", "Context window", "Effort"])
            expect(within(opencode).queryByLabelText(label)).toBeNull()
        expect(within(opencode).queryByText("set (…-key)")).toBeNull()
        fireEvent.click(within(opencode).getByRole("button", { name: "Save OpenCode" }))
        await waitFor(() => expect(sent(fetch, "PUT")).toHaveLength(1))
        expect(sent(fetch, "PUT")[0]!.body).toEqual({ opencode: { login: "none" } })
    })

    it("types the model of an endpoint the sandbox has not reported, and shows two cards to an older backend", async () => {
        const document = accounts()
        document.agents.opencode = {
            login: "none",
            model: "",
            effort: "",
            base_url: "",
            context: 131072,
            secrets: { opencode_endpoint_key: { set: false, hint: null } },
            choices: [],
        }
        const fetch = view(() => undefined, document)
        await screen.findByText("Codex: Logged in using ChatGPT")
        const opencode = card("OpenCode")
        expect(within(opencode).getByRole("radio", { name: "None" })).toBeChecked()
        fireEvent.click(within(opencode).getByRole("radio", { name: "OpenAI-compatible endpoint" }))
        expect(opencode.querySelectorAll("datalist option")).toHaveLength(0)
        expect(within(opencode).getByLabelText("API key (optional)")).toHaveAttribute("type", "password")
        fireEvent.change(within(opencode).getByLabelText("Base URL"), {
            target: { value: "http://endpoint.example/v1" },
        })
        fireEvent.change(within(opencode).getByLabelText("Model"), { target: { value: "fixture-model" } })
        fireEvent.click(within(opencode).getByRole("button", { name: "Save OpenCode" }))
        await waitFor(() => expect(sent(fetch, "PUT")).toHaveLength(1))
        expect(sent(fetch, "PUT")[0]!.body).toEqual({
            opencode: { login: "endpoint", model: "fixture-model", base_url: "http://endpoint.example/v1" },
        })
    })

    it("shows the two agents an older backend describes", async () => {
        const { claude, codex } = accounts().agents
        view(() => undefined, { ...accounts(), agents: { claude, codex } } as unknown as AccountsDocument)
        await screen.findByText("Codex: Logged in using ChatGPT")
        expect(card("Claude Code")).toBeVisible()
        expect(card("Codex")).toBeVisible()
        expect(screen.queryByText("OpenCode", { selector: "[data-slot=card-title]" })).toBeNull()
    })

    it("clears a key, which leaves the API key method", async () => {
        const fetch = view()
        await screen.findByText("Codex: Logged in using ChatGPT")
        const claude = card("Claude Code")
        fireEvent.click(within(claude).getByRole("button", { name: "Clear" }))
        expect(within(claude).getByRole("radio", { name: "None" })).toBeChecked()
        fireEvent.click(within(claude).getByRole("radio", { name: "API key" }))
        expect(within(claude).getByText("cleared when you save")).toBeVisible()
        fireEvent.click(within(claude).getByRole("radio", { name: "None" }))
        fireEvent.click(within(claude).getByRole("button", { name: "Save Claude Code" }))
        await waitFor(() => expect(sent(fetch, "PUT")).toHaveLength(1))
        expect(sent(fetch, "PUT")[0]!.body).toEqual({ claude: { login: "none", secrets: { anthropic_api_key: "" } } })
    })

    it("follows a Codex device login and a Claude login with a pasted code", async () => {
        const logins: Record<string, AccountLogin> = {
            "00000000000000c1": { agent: "codex", state: "running", output: "", url: null, code: null, exit: null },
            "00000000000000c2": { agent: "claude", state: "running", output: "", url: null, code: null, exit: null },
        }
        const fetch = view((path, init) => {
            if (path === "/api/admin/accounts/codex/login") return Response.json({ id: "00000000000000c1" })
            if (path === "/api/admin/accounts/claude/login") return Response.json({ id: "00000000000000c2" })
            const match = /^\/api\/admin\/accounts\/logins\/(\w+)(\/input)?$/.exec(path)
            if (match && init?.method === "POST") return Response.json({ ok: true })
            if (match && init?.method === "DELETE") return new Response(null, { status: 204 })
            if (match && init?.method === "GET") return Response.json(logins[match[1]!])
            return undefined
        })
        await screen.findByText("Codex: Logged in using ChatGPT")
        fireEvent.click(within(card("Codex")).getByRole("button", { name: "Log in with the browser" }))
        expect(await screen.findByText("Waiting for the sign-in link…")).toBeVisible()
        expect(sent(fetch, "POST", "/api/admin/accounts/codex/login")[0]!.csrf).toBe("sandbox-admin")
        expect(sent(fetch, "PUT")).toHaveLength(0)
        logins["00000000000000c1"] = {
            ...logins["00000000000000c1"]!,
            url: "https://auth.openai.com/codex/device",
            code: "ABCD-12345",
        }
        const link = await screen.findByRole("link", { name: /Open the sign-in page/ }, { timeout: 4000 })
        expect(link).toHaveAttribute("href", "https://auth.openai.com/codex/device")
        expect(link).toHaveAttribute("target", "_blank")
        expect(screen.getByLabelText("Login code")).toHaveTextContent("ABCD-12345")
        expect(screen.getByRole("button", { name: "Copy" })).toBeVisible()
        logins["00000000000000c1"] = { ...logins["00000000000000c1"]!, state: "succeeded", exit: 0 }
        expect(await screen.findByText("Logged in.", {}, { timeout: 4000 })).toBeVisible()
        const reads = () => sent(fetch, "GET")
        await waitFor(() => expect(reads().length).toBeGreaterThan(1))
        fireEvent.click(screen.getByRole("button", { name: "Done" }))
        expect(sent(fetch, "DELETE", "/api/admin/accounts/logins/00000000000000c1")).toHaveLength(0)

        fireEvent.click(within(card("Claude Code")).getByRole("radio", { name: "Subscription" }))
        fireEvent.click(within(card("Claude Code")).getByRole("button", { name: "Log in with the browser" }))
        await waitFor(() => expect(sent(fetch, "PUT")).toHaveLength(1))
        expect(sent(fetch, "PUT")[0]!.body).toEqual({ claude: { login: "subscription" } })
        logins["00000000000000c2"] = { ...logins["00000000000000c2"]!, url: "https://claude.ai/oauth/authorize?x=1" }
        const code = await screen.findByLabelText("Paste the code shown after you approve", {}, { timeout: 4000 })
        fireEvent.change(code, { target: { value: " pasted-code#state " } })
        fireEvent.click(screen.getByRole("button", { name: "Send" }))
        const input = "/api/admin/accounts/logins/00000000000000c2/input"
        await waitFor(() => expect(sent(fetch, "POST", input)).toHaveLength(1))
        expect(sent(fetch, "POST", input)[0]).toEqual({ body: { text: "pasted-code#state" }, csrf: "sandbox-admin" })
        fireEvent.click(screen.getByRole("button", { name: "Cancel" }))
        await waitFor(() =>
            expect(sent(fetch, "DELETE", "/api/admin/accounts/logins/00000000000000c2")).toHaveLength(1),
        )
        expect(screen.queryByRole("dialog")).not.toBeInTheDocument()
    }, 15000)

    it("shows the output of a failed login", async () => {
        view((path) => {
            if (path === "/api/admin/accounts/codex/login") return Response.json({ id: "00000000000000f1" })
            if (path === "/api/admin/accounts/logins/00000000000000f1")
                return Response.json({
                    agent: "codex",
                    state: "failed",
                    output: "line one\nError: the device code expired\n",
                    url: null,
                    code: null,
                    exit: 1,
                })
            return undefined
        })
        await screen.findByText("Codex: Logged in using ChatGPT")
        fireEvent.click(within(card("Codex")).getByRole("button", { name: "Log in with the browser" }))
        expect(await screen.findByText("The login failed (exit 1).")).toBeVisible()
        expect(screen.getByLabelText("Login output")).toHaveTextContent("Error: the device code expired")
    })

    it("reports what the launcher answered", async () => {
        const error = vi.spyOn(toast, "error")
        const unreachable = "The launcher cannot be reached at http://launcher:8767."
        view(
            (path) =>
                path === "/api/admin/accounts/codex/login"
                    ? Response.json({ detail: unreachable }, { status: 502 })
                    : undefined,
            { ...accounts(), status: null, status_error: unreachable },
        )
        expect(await screen.findByText(unreachable)).toBeVisible()
        fireEvent.click(within(card("Codex")).getByRole("button", { name: "Log in with the browser" }))
        await waitFor(() => expect(error).toHaveBeenCalledWith(unreachable))
        expect(screen.queryByRole("dialog")).not.toBeInTheDocument()
        error.mockRestore()
    })
})
