import type { SessionUsage } from "@/api/types"
import { count, date, duration, money, tokenSum } from "@/lib/format"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { CodeBlock } from "@/components/CodeBlock"
import { QueryState, EmptyState } from "@/components/states"
import { useSessionUsage } from "./use-session-usage"
export function Summary({ usage }: { usage: SessionUsage }) {
    return (
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            {[
                ["Duration", duration(usage.total.duration_s)],
                ["Estimated cost", money(usage.total.cost_usd)],
                ["Tokens", count(tokenSum(usage.total.tokens))],
                ["Agent runs", usage.runs.length],
            ].map(([label, value]) => (
                <Card key={label}>
                    <CardHeader>
                        <CardTitle className="text-xs font-medium text-muted-foreground">{label}</CardTitle>
                    </CardHeader>
                    <CardContent className="text-2xl font-semibold tabular-nums">{value}</CardContent>
                </Card>
            ))}
        </div>
    )
}
export function Overview({ result }: { result: { usage: SessionUsage | null; text: string | null } }) {
    if (!result.usage)
        return result.text ? (
            <CodeBlock text={result.text} />
        ) : (
            <EmptyState>Usage has not been recorded yet.</EmptyState>
        )
    const { runs, calls } = result.usage
    return (
        <div className="space-y-6">
            <h2 className="text-lg font-semibold">Agent runs</h2>
            {runs.length ? (
                <div className="overflow-x-auto rounded-lg border">
                    <Table>
                        <TableHeader>
                            <TableRow>
                                {[
                                    "Harness",
                                    "Model",
                                    "Effort",
                                    "Started",
                                    "Duration",
                                    "Requests",
                                    "Tokens",
                                    "Cost",
                                ].map((label) => (
                                    <TableHead key={label}>{label}</TableHead>
                                ))}
                            </TableRow>
                        </TableHeader>
                        <TableBody>
                            {runs.map((run, i) => (
                                <TableRow key={i}>
                                    <TableCell>
                                        {run.harness}
                                        <div className="text-xs text-muted-foreground">{run.task}</div>
                                    </TableCell>
                                    <TableCell>{run.model ?? "—"}</TableCell>
                                    <TableCell>{run.effort ?? "—"}</TableCell>
                                    <TableCell>{date(run.started)}</TableCell>
                                    <TableCell>{duration(run.duration_s)}</TableCell>
                                    <TableCell>{run.requests}</TableCell>
                                    <TableCell
                                        title={`Input ${run.tokens.input}; cache read ${run.tokens.cache_read}; cache write ${run.tokens.cache_write}; output ${run.tokens.output}`}
                                    >
                                        {count(tokenSum(run.tokens))}
                                    </TableCell>
                                    <TableCell>{money(run.cost_usd)}</TableCell>
                                </TableRow>
                            ))}
                        </TableBody>
                    </Table>
                </div>
            ) : (
                <EmptyState>No model requests recorded.</EmptyState>
            )}
            <h2 className="text-lg font-semibold">Calls by tool</h2>
            {Object.keys(calls).length ? (
                <div className="grid gap-2 sm:grid-cols-3">
                    {Object.entries(calls).map(([tool, n]) => (
                        <div key={tool} className="flex justify-between rounded-lg border p-3">
                            <span>{tool}</span>
                            <strong>{n}</strong>
                        </div>
                    ))}
                </div>
            ) : (
                <EmptyState />
            )}
        </div>
    )
}
export function OverviewPanel({ id }: { id: string }) {
    const query = useSessionUsage(id)
    return <QueryState query={query}>{(result) => <Overview result={result} />}</QueryState>
}
