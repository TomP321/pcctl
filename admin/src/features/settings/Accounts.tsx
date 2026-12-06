import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { RefreshCw } from "lucide-react"
import { toast } from "sonner"
import { admin } from "@/api/client"
import type { Accounts as AccountsDocument, AccountsChange, AgentAccountChange, AgentName } from "@/api/types"
import { Heading } from "@/app/heading"
import { QueryState } from "@/components/states"
import { Button } from "@/components/ui/button"
import { agentTitles } from "./account-fields"
import { AgentCard } from "./AgentCard"
import { LoginDialog } from "./LoginDialog"

function failureMessage(error: unknown) {
    return error instanceof Error ? error.message : String(error)
}

function Status({
    accounts,
    refreshing,
    onRefresh,
}: {
    accounts: AccountsDocument
    refreshing: boolean
    onRefresh: () => void
}) {
    return (
        <section className="space-y-2 rounded-xl border bg-card p-4" aria-label="Status in the sandbox">
            <div className="flex items-center justify-between gap-2">
                <h2 className="font-semibold">Status in the sandbox</h2>
                <Button size="sm" variant="outline" disabled={refreshing} onClick={onRefresh}>
                    <RefreshCw /> Refresh
                </Button>
            </div>
            {accounts.status ? (
                <ul className="space-y-1 font-mono text-xs">
                    {accounts.status.map((line, index) => (
                        <li key={index}>{line}</li>
                    ))}
                </ul>
            ) : (
                <p className="text-sm text-destructive">{accounts.status_error ?? "The status is not available."}</p>
            )}
        </section>
    )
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

export function Accounts() {
    const client = useQueryClient()
    const accounts = useQuery({ queryKey: ["admin", "accounts"], queryFn: admin.accounts })
    const [login, setLogin] = useState<{ agent: AgentName; id: string } | null>(null)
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
    return (
        <>
            <Heading
                title="Accounts"
                description="How Claude Code and Codex log in, and with which model. Changes apply to new task and session containers."
            />
            <QueryState query={accounts}>
                {(value) => (
                    <div className="space-y-4">
                        <Status
                            accounts={value}
                            refreshing={accounts.isFetching}
                            onRefresh={() => void accounts.refetch()}
                        />
                        <Autonomous
                            on={value.autonomous}
                            busy={change.isPending}
                            onChange={(on) => change.mutate({ autonomous: on })}
                        />
                        <div className="grid gap-4 lg:grid-cols-2">
                            {(Object.keys(agentTitles) as AgentName[]).map((agent) => (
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
        </>
    )
}
