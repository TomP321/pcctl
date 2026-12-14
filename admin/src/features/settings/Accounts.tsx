import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"
import { admin } from "@/api/client"
import type { Accounts as AccountsDocument, AccountsChange, AgentAccountChange, AgentName } from "@/api/types"
import { Heading } from "@/app/heading"
import { QueryState } from "@/components/states"
import { agentTitles } from "./account-fields"
import { AgentCard } from "./AgentCard"
import { Confirm } from "./Confirm"
import { LoginDialog } from "./LoginDialog"
import { LoginStatus } from "./LoginStatus"
import { useUpdates } from "./update-check"

function failureMessage(error: unknown) {
    return error instanceof Error ? error.message : String(error)
}

/** The agents the backend describes, in the order of their titles: an older backend knows fewer. */
function agentsOf(accounts: AccountsDocument) {
    return (Object.keys(agentTitles) as AgentName[]).filter((agent) => accounts.agents[agent] !== undefined)
}

function Autonomous({ on, busy, onChange }: { on: boolean; busy: boolean; onChange: (on: boolean) => void }) {
    return (
        <label className="flex items-center gap-3 rounded-xl border bg-card p-4 text-sm">
            <button
                type="button"
                role="switch"
                aria-checked={on}
                aria-label="Agents act without asking for permission"
                disabled={busy}
                onClick={() => onChange(!on)}
                className="relative h-5 w-9 shrink-0 rounded-full bg-input transition-colors disabled:opacity-50 aria-checked:bg-primary"
            >
                <span
                    className={`absolute top-0.5 left-0.5 size-4 rounded-full bg-background transition-transform ${on ? "translate-x-4" : ""}`}
                />
            </button>
            <span>Agents act without asking for permission</span>
        </label>
    )
}

/** What a logout removes, said before it happens: OpenCode has an endpoint, the others an account. */
function logoutEffect(agent: AgentName) {
    if (agent === "opencode")
        return "Its login method becomes None and the endpoint's API key is removed; the base URL, the model and the context window stay. New task and session containers start without an endpoint."
    return "The sandbox forgets the login stored in its home and in the homes of its containers, and the token or key stored in these settings; the login method becomes None. New task and session containers start without an account; a container already running keeps its login until it ends."
}

export function Accounts() {
    const client = useQueryClient()
    const accounts = useQuery({ queryKey: ["admin", "accounts"], queryFn: admin.accounts })
    const updates = useUpdates()
    const [login, setLogin] = useState<{ agent: AgentName; id: string } | null>(null)
    const [leaving, setLeaving] = useState<AgentName | null>(null)
    const change = useMutation({
        mutationFn: (body: AccountsChange) => admin.changeAccounts(body),
        onSuccess: (document, body) => {
            client.setQueryData(["admin", "accounts"], document)
            const agents = (Object.keys(agentTitles) as AgentName[]).filter((agent) => body[agent])
            toast.success(agents.length ? `${agents.map((agent) => agentTitles[agent]).join(", ")} saved` : "Saved")
        },
        onError: (error) => toast.error(failureMessage(error)),
    })
    const start = useMutation({
        mutationFn: async (agent: AgentName) => {
            // the browser login stores a subscription: select that method first if it is not the saved one
            if (accounts.data?.agents[agent].login !== "subscription") {
                client.setQueryData(
                    ["admin", "accounts"],
                    await admin.changeAccounts({ [agent]: { login: "subscription" } }),
                )
            }
            return { agent, id: (await admin.startLogin(agent)).id }
        },
        onSuccess: (started) => setLogin(started),
        onError: (error) => toast.error(failureMessage(error)),
    })
    const logout = useMutation({
        mutationFn: (agent: AgentName) => admin.logOutAccount(agent),
        onSuccess: (document, agent) => {
            client.setQueryData(["admin", "accounts"], document)
            toast.success(`${agentTitles[agent]} logged out`)
        },
        onError: (error) => toast.error(failureMessage(error)),
    })
    return (
        <>
            <Heading
                title="Accounts"
                description="How Claude Code, Codex and OpenCode log in, and with which model. Changes apply to new task and session containers."
            />
            <QueryState query={accounts}>
                {(value) => (
                    <div className="space-y-4">
                        <LoginStatus
                            accounts={value}
                            software={updates.data?.software}
                            refreshing={accounts.isFetching}
                            onRefresh={() => void accounts.refetch()}
                            leaving={logout.isPending ? logout.variables : null}
                            onLogout={setLeaving}
                        />
                        <Autonomous
                            on={value.autonomous}
                            busy={change.isPending}
                            onChange={(on) => change.mutate({ autonomous: on })}
                        />
                        <div className="grid gap-4 lg:grid-cols-2">
                            {agentsOf(value).map((agent) => (
                                <AgentCard
                                    key={`${agent}-${JSON.stringify(value.agents[agent])}`}
                                    agent={agent}
                                    account={value.agents[agent]}
                                    saving={change.isPending && change.variables[agent] !== undefined}
                                    onSave={(agentChange: AgentAccountChange) =>
                                        change.mutate({ [agent]: agentChange })
                                    }
                                    onLogin={() => start.mutate(agent)}
                                />
                            ))}
                        </div>
                    </div>
                )}
            </QueryState>
            {login && <LoginDialog agent={login.agent} id={login.id} onClose={() => setLogin(null)} />}
            {leaving && (
                <Confirm
                    title={`Log out ${agentTitles[leaving]}?`}
                    action="Log out"
                    onConfirm={() => logout.mutate(leaving)}
                    onClose={() => setLeaving(null)}
                >
                    {logoutEffect(leaving)}
                </Confirm>
            )}
        </>
    )
}
