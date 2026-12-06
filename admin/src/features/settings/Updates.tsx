import { useState } from "react"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { ArrowUpCircle, CheckCircle2, Cpu, Package, RefreshCw, Sparkles } from "lucide-react"
import { toast } from "sonner"
import { admin } from "@/api/client"
import type { UpdateSuggestion, Updates as UpdatesDocument } from "@/api/types"
import { Heading } from "@/app/heading"
import { CopyButton } from "@/components/CopyButton"
import { QueryState } from "@/components/states"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { date } from "@/lib/format"
import { agentTitles } from "./account-fields"
import { fromNow, updatesKey, useUpdates } from "./update-check"

const icons = { image: Package, agent: Cpu, model: Sparkles }

function Suggestion({
    item,
    busy,
    onUse,
    onDismiss,
}: {
    item: UpdateSuggestion
    busy: boolean
    onUse: () => void
    onDismiss: () => void
}) {
    const Icon = icons[item.kind]
    return (
        <li className="flex gap-3 rounded-xl border bg-card p-4">
            <Icon className="mt-0.5 size-5 shrink-0 text-primary" aria-hidden />
            <div className="min-w-0 flex-1 space-y-2">
                <p className="font-medium">{item.title}</p>
                <p className="text-sm text-muted-foreground">{item.detail}</p>
                {item.command && (
                    <div className="flex flex-wrap items-start gap-2">
                        <code className="min-w-0 flex-1 rounded-md bg-muted px-2 py-1 font-mono text-xs break-all">
                            {item.command}
                        </code>
                        <CopyButton text={item.command} what="Command" />
                    </div>
                )}
                {item.kind === "model" && item.agent && item.model && (
                    <div className="flex flex-wrap gap-2">
                        <Button size="sm" disabled={busy} onClick={onUse}>
                            Use {item.model} for {agentTitles[item.agent]}
                        </Button>
                        <Button size="sm" variant="ghost" disabled={busy} onClick={onDismiss}>
                            Dismiss
                        </Button>
                    </div>
                )}
            </div>
        </li>
    )
}

function Body({ updates, checking, onCheck }: { updates: UpdatesDocument; checking: boolean; onCheck: () => void }) {
    const client = useQueryClient()
    const [now] = useState(Date.now)
    const use = useMutation({
        mutationFn: ({ agent, model }: UpdateSuggestion) =>
            admin.changeAccounts({ [agent!]: { model: model! } }).then(() => admin.updates()),
        onSuccess: (document, item) => {
            client.setQueryData(updatesKey, document)
            void client.invalidateQueries({ queryKey: ["admin", "accounts"] })
            toast.success(`${agentTitles[item.agent!]} now uses ${item.model}`)
        },
        onError: (error) => toast.error(error instanceof Error ? error.message : String(error)),
    })
    const dismiss = useMutation({
        mutationFn: ({ agent, model }: UpdateSuggestion) => admin.dismissModel(agent!, model!),
        onSuccess: (document) => client.setQueryData(updatesKey, document),
        onError: (error) => toast.error(error instanceof Error ? error.message : String(error)),
    })
    return (
        <div className="space-y-6">
            <div className="flex flex-wrap items-center gap-3 text-sm text-muted-foreground">
                <span>
                    Checked {date(updates.checked)} ({fromNow(updates.checked, now)})
                </span>
                <Button size="sm" variant="outline" disabled={checking} onClick={onCheck}>
                    <RefreshCw /> {checking ? "Checking…" : "Check now"}
                </Button>
            </div>
            <section className="space-y-3">
                <h2 className="font-semibold">Suggested</h2>
                {updates.suggestions.length ? (
                    <ul className="space-y-3">
                        {updates.suggestions.map((item) => (
                            <Suggestion
                                key={`${item.kind}-${item.agent}-${item.model}-${item.title}`}
                                item={item}
                                busy={use.isPending || dismiss.isPending}
                                onUse={() => use.mutate(item)}
                                onDismiss={() => dismiss.mutate(item)}
                            />
                        ))}
                    </ul>
                ) : (
                    <p className="flex items-center gap-2 text-sm">
                        <CheckCircle2 className="size-4 text-emerald-600 dark:text-emerald-400" aria-hidden />
                        Everything is up to date.
                    </p>
                )}
            </section>
            <section className="space-y-3">
                <h2 className="font-semibold">Versions</h2>
                <div className="rounded-xl border">
                    <Table>
                        <TableHeader>
                            <TableRow>
                                <TableHead>Software</TableHead>
                                <TableHead>In the sandbox</TableHead>
                                <TableHead>Published</TableHead>
                                <TableHead>State</TableHead>
                            </TableRow>
                        </TableHeader>
                        <TableBody>
                            {updates.software.map((item) => (
                                <TableRow key={item.name}>
                                    <TableCell className="font-medium">{item.name}</TableCell>
                                    <TableCell className="font-mono text-xs">{item.installed ?? "—"}</TableCell>
                                    <TableCell className="font-mono text-xs">{item.available ?? "—"}</TableCell>
                                    <TableCell>
                                        {item.update ? (
                                            <Badge>
                                                <ArrowUpCircle /> Update available
                                            </Badge>
                                        ) : item.installed && item.available ? (
                                            <Badge variant="outline">Up to date</Badge>
                                        ) : (
                                            <Badge variant="outline">Unknown</Badge>
                                        )}
                                    </TableCell>
                                </TableRow>
                            ))}
                        </TableBody>
                    </Table>
                </div>
            </section>
            {updates.errors.length > 0 && (
                <ul className="space-y-1 text-sm text-muted-foreground">
                    {updates.errors.map((error) => (
                        <li key={error}>{error}</li>
                    ))}
                </ul>
            )}
        </div>
    )
}

export function Updates() {
    const client = useQueryClient()
    const updates = useUpdates()
    const check = useMutation({
        mutationFn: () => admin.updates(true),
        onSuccess: (document) => client.setQueryData(updatesKey, document),
        onError: (error) => toast.error(error instanceof Error ? error.message : String(error)),
    })
    return (
        <>
            <Heading
                title="Updates"
                description="Newer sandbox images, agents and models than the sandbox runs, and how to take them."
            />
            <QueryState query={updates}>
                {(value) => <Body updates={value} checking={check.isPending} onCheck={() => check.mutate()} />}
            </QueryState>
        </>
    )
}
