import { useState, type ReactNode } from "react"
import { Link } from "react-router"
import {
    CircleAlert,
    CircleCheck,
    CircleX,
    FileKey,
    Globe,
    KeyRound,
    LogOut,
    Plug,
    RefreshCw,
    Ticket,
} from "lucide-react"
import type { Accounts, AgentName, AgentReport, ReportedMethod, SoftwareVersion } from "@/api/types"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { date } from "@/lib/format"
import { cn } from "@/lib/utils"
import { agentTitles } from "./account-fields"
import { fromNow } from "./update-check"

// a login that ends within this many days is shown as expiring
const EXPIRING_DAYS = 3

const methods: Record<ReportedMethod, { icon: typeof Globe; title: string }> = {
    browser: { icon: Globe, title: "Subscription, logged in with the browser" },
    token: { icon: Ticket, title: "Subscription token set in these settings" },
    "api-key": { icon: KeyRound, title: "API key" },
    "auth-json": { icon: FileKey, title: "Codex login (auth.json) set in these settings" },
    endpoint: { icon: Plug, title: "OpenAI-compatible endpoint" },
    none: { icon: CircleX, title: "No login" },
}

const plans: Record<string, string> = { prolite: "Pro Lite", pro: "Pro", max: "Max", plus: "Plus", team: "Team" }

function where(agent: AgentName, report: AgentReport) {
    if (report.method === "none" && agent === "opencode") return "Set an OpenAI-compatible endpoint below."
    if (report.method === "none") return "Choose a login method below, or log in with the browser."
    if (report.source === "admin") return "Stored in these settings and given to every new container."
    if (report.method === "browser") return "Stored in the sandbox's home: every container uses and refreshes it."
    return "Stored in the sandbox's home."
}

function health(report: AgentReport, now: number) {
    if (report.method === "endpoint")
        return report.logged_in
            ? { icon: CircleCheck, text: "Endpoint answers", tone: "text-emerald-600 dark:text-emerald-400" }
            : { icon: CircleX, text: "Endpoint does not answer", tone: "text-destructive" }
    if (!report.logged_in) return { icon: CircleX, text: "Not logged in", tone: "text-destructive" }
    const left = report.expires ? (Date.parse(report.expires) - now) / 86400000 : null
    if (left !== null && left < 0) return { icon: CircleX, text: "Login expired", tone: "text-destructive" }
    if (left !== null && left < EXPIRING_DAYS)
        return { icon: CircleAlert, text: "Logged in, expiring soon", tone: "text-amber-600 dark:text-amber-400" }
    return { icon: CircleCheck, text: "Logged in", tone: "text-emerald-600 dark:text-emerald-400" }
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
    return (
        <>
            <dt className="text-muted-foreground">{label}</dt>
            <dd className="min-w-0 break-words">{children}</dd>
        </>
    )
}

function When({ value, now }: { value: string; now: number }) {
    return (
        <>
            {date(value)} <span className="text-muted-foreground">({fromNow(value, now)})</span>
        </>
    )
}

/** One agent's login as the sandbox sees it: whether it works, how it was made, as whom and until when. */
export function AgentLogin({
    agent,
    report,
    update,
    now,
    leaving,
    onLogout,
}: {
    agent: AgentName
    report: AgentReport
    update?: SoftwareVersion
    now: number
    leaving: boolean
    onLogout: () => void
}) {
    const state = health(report, now)
    const method = methods[report.method] ?? methods.none
    const plan = report.plan ? (plans[report.plan] ?? report.plan.replace(/^./, (first) => first.toUpperCase())) : null
    const model = agent === "opencode" ? report.model || "not set" : (report.model ?? "its default")
    return (
        <article aria-label={`${agentTitles[agent]} login`} className="space-y-3 rounded-xl border bg-card p-4">
            <header className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="font-semibold">{agentTitles[agent]}</h3>
                <span className="flex flex-wrap items-center gap-1">
                    {report.version && <Badge variant="outline">v{report.version}</Badge>}
                    {update?.update && (
                        <Badge asChild>
                            <Link to="/settings/updates">{update.available} available</Link>
                        </Badge>
                    )}
                </span>
            </header>
            <p className={cn("flex items-center gap-2 text-base font-medium", state.tone)}>
                <state.icon className="size-5" aria-hidden />
                {state.text}
            </p>
            <div className="flex items-start gap-3 rounded-lg bg-muted/50 p-3 text-sm">
                <method.icon className="mt-0.5 size-4 shrink-0" aria-hidden />
                <div>
                    <p className="font-medium">{method.title}</p>
                    <p className="text-muted-foreground">{where(agent, report)}</p>
                </div>
            </div>
            <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
                {report.base_url && <Fact label="Base URL">{report.base_url}</Fact>}
                {report.email && <Fact label="Account">{report.email}</Fact>}
                {report.organization && <Fact label="Organization">{report.organization}</Fact>}
                {plan && <Fact label="Plan">{plan}</Fact>}
                {report.logged_in_at && (
                    <Fact label="Logged in">
                        <When value={report.logged_in_at} now={now} />
                    </Fact>
                )}
                {report.expires && (
                    <Fact label="Login expires">
                        <When value={report.expires} now={now} />
                    </Fact>
                )}
                {report.plan_until && (
                    <Fact label="Plan paid until">
                        <When value={report.plan_until} now={now} />
                    </Fact>
                )}
                {report.stored && (
                    <Fact label="Last refreshed">
                        <When value={report.stored} now={now} />
                    </Fact>
                )}
                {report.auth && report.method !== "none" && (
                    <Fact label={report.method === "endpoint" ? "Sandbox says" : "Agent says"}>{report.auth}</Fact>
                )}
                <Fact label="Model">
                    {model}
                    {report.effort ? `, ${report.effort} effort` : ""}
                </Fact>
            </dl>
            {report.method !== "none" && (
                <Button
                    size="sm"
                    variant="outline"
                    aria-label={`Log out ${agentTitles[agent]}`}
                    disabled={leaving}
                    onClick={onLogout}
                >
                    <LogOut /> {leaving ? "Logging out…" : "Log out"}
                </Button>
            )}
        </article>
    )
}

/** An agent the sandbox's report does not describe: its image is older than the agent. */
function AbsentAgent({ agent }: { agent: AgentName }) {
    return (
        <article aria-label={`${agentTitles[agent]} login`} className="space-y-3 rounded-xl border bg-card p-4">
            <h3 className="font-semibold">{agentTitles[agent]}</h3>
            <p className="flex items-center gap-2 text-base font-medium text-muted-foreground">
                <CircleAlert className="size-5" aria-hidden />
                Not in this image
            </p>
            <p className="text-sm text-muted-foreground">The sandbox runs an image older than this admin.</p>
        </article>
    )
}

/** The sandbox's view of every agent's login, with the plain lines of older images as a fallback. */
export function LoginStatus({
    accounts,
    software,
    refreshing,
    onRefresh,
    leaving,
    onLogout,
}: {
    accounts: Accounts
    software?: SoftwareVersion[]
    refreshing: boolean
    onRefresh: () => void
    leaving: AgentName | null
    onLogout: (agent: AgentName) => void
}) {
    const report = accounts.report
    const [now] = useState(Date.now)
    return (
        <section className="space-y-3" aria-label="Status in the sandbox">
            <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="font-semibold">Logins in the sandbox</h2>
                <Button size="sm" variant="outline" disabled={refreshing} onClick={onRefresh}>
                    <RefreshCw /> Refresh
                </Button>
            </div>
            {report ? (
                <div className="grid gap-4 lg:grid-cols-2">
                    {(Object.keys(agentTitles) as AgentName[]).map((agent) => {
                        const reported = report.agents[agent]
                        return reported ? (
                            <AgentLogin
                                key={agent}
                                agent={agent}
                                report={reported}
                                update={software?.find((item) => item.name === agentTitles[agent])}
                                now={now}
                                leaving={leaving === agent}
                                onLogout={() => onLogout(agent)}
                            />
                        ) : (
                            <AbsentAgent key={agent} agent={agent} />
                        )
                    })}
                </div>
            ) : accounts.status ? (
                <ul className="space-y-1 rounded-xl border bg-card p-4 font-mono text-xs">
                    {accounts.status.map((line, index) => (
                        <li key={index}>{line}</li>
                    ))}
                </ul>
            ) : (
                <p className="text-sm text-destructive">{accounts.status_error ?? "The status is not available."}</p>
            )}
            {report && (
                <details className="text-xs text-muted-foreground">
                    <summary className="cursor-pointer">What the sandbox printed</summary>
                    <ul className="mt-1 space-y-1 font-mono">
                        {accounts.status?.map((line, index) => (
                            <li key={index}>{line}</li>
                        ))}
                    </ul>
                </details>
            )}
        </section>
    )
}
