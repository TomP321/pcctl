import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"
import { admin, api } from "@/api/client"
import type { PriceField, PriceReport, PriceTable } from "@/api/types"
import { Heading } from "@/app/heading"
import { QueryState } from "@/components/states"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"

const fields: Record<PriceField, string> = {
    input: "Input",
    output: "Output",
    cache_read: "Cache read",
    cache_write_5m: "Cache write 5 min",
    cache_write_1h: "Cache write 1 h",
}
const columns = Object.keys(fields) as PriceField[]

// rates such as 0.125 must not be rounded to cents
function rate(value: number | null) {
    if (value === null) return "—"
    return new Intl.NumberFormat("en-US", {
        style: "currency",
        currency: "USD",
        minimumFractionDigits: 2,
        maximumFractionDigits: 6,
    }).format(value)
}

function Outcome({ report }: { report: PriceReport }) {
    return (
        <section className="space-y-2 rounded-xl border bg-card p-4" aria-live="polite">
            <h2 className="font-semibold">
                {report.changed
                    ? `${report.added.length} added, ${report.changed_models.length} changed`
                    : "No changes."}
            </h2>
            {report.added.length > 0 && <p className="text-sm">Added: {report.added.join(", ")}</p>}
            {report.changed_models.map(({ model, fields: changes }) => (
                <div key={model} className="text-sm">
                    <p className="font-medium">{model}</p>
                    <ul className="text-muted-foreground">
                        {Object.entries(changes).map(([field, [before, after]]) => (
                            <li key={field}>
                                {fields[field as PriceField] ?? field}: {rate(before)} → {rate(after)}
                            </li>
                        ))}
                    </ul>
                </div>
            ))}
        </section>
    )
}

function PriceRows({ table }: { table: PriceTable }) {
    const [filter, setFilter] = useState("")
    return (
        <section className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-3">
                <h2 className="text-lg font-semibold">Models · USD per million tokens</h2>
                <Input
                    className="w-full sm:w-64"
                    aria-label="Filter models"
                    placeholder="Filter models"
                    value={filter}
                    onChange={(event) => setFilter(event.target.value)}
                />
            </div>
            <div className="overflow-x-auto rounded-xl border">
                <Table>
                    <TableHeader>
                        <TableRow>
                            <TableHead>Model</TableHead>
                            {columns.map((field) => (
                                <TableHead key={field} className="text-right">
                                    {fields[field]}
                                </TableHead>
                            ))}
                        </TableRow>
                    </TableHeader>
                    <TableBody>
                        {table.models
                            .filter(({ model }) => model.toLowerCase().includes(filter.trim().toLowerCase()))
                            .map((model) => (
                                <TableRow key={model.model}>
                                    <TableCell className="font-medium">{model.model}</TableCell>
                                    {columns.map((field) => (
                                        <TableCell key={field} className="text-right tabular-nums">
                                            {rate(model[field])}
                                        </TableCell>
                                    ))}
                                </TableRow>
                            ))}
                    </TableBody>
                </Table>
            </div>
        </section>
    )
}

export function Prices() {
    const client = useQueryClient()
    const table = useQuery({ queryKey: ["admin", "prices"], queryFn: admin.prices })
    const stats = useQuery({
        queryKey: ["prices", "stats"],
        queryFn: () => api.stats(),
        refetchInterval: (query) => ((query.state.data?.prices?.pending ?? 0) > 0 ? 3000 : 30000),
    })
    const update = useMutation({
        mutationFn: admin.updatePrices,
        onSuccess: () => {
            void client.invalidateQueries({ queryKey: ["admin", "prices"] })
            void client.invalidateQueries({ queryKey: ["prices", "stats"] })
            void client.invalidateQueries({ queryKey: ["stats"] })
        },
        onError: (error) => toast.error(error instanceof Error ? error.message : String(error)),
    })
    const pending = stats.data?.prices?.pending
    return (
        <>
            <Heading title="Prices" description="API prices used to estimate costs, from LiteLLM.">
                <Button disabled={update.isPending} onClick={() => update.mutate()}>
                    {update.isPending ? "Updating…" : "Update prices"}
                </Button>
            </Heading>
            <p className="text-sm text-muted-foreground">Current table: {table.data?.updated ?? "Unknown date"}</p>
            {update.data && <Outcome report={update.data} />}
            <p className="text-sm text-muted-foreground" aria-live="polite">
                {stats.error
                    ? "Recomputation status unavailable."
                    : pending === undefined
                      ? "Checking recomputation status…"
                      : pending > 0
                        ? `Recomputing ${pending} sessions with the new prices…`
                        : "All sessions use the current prices."}
            </p>
            <QueryState query={table}>{(value) => <PriceRows table={value} />}</QueryState>
        </>
    )
}
