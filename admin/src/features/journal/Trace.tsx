import { useSearchParams } from "react-router"
import { useQuery } from "@tanstack/react-query"
import { api } from "@/api/client"
import { Heading } from "@/app/heading"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { QueryState, EmptyState } from "@/components/states"
import { CodeBlock } from "@/components/CodeBlock"
import { CopyButton } from "@/components/CopyButton"
import { date } from "@/lib/format"
function Lines({ text }: { text: string }) {
    return (
        <div className="space-y-3">
            <div className="flex justify-end">
                <CopyButton text={text} label="Copy all" />
            </div>
            <CodeBlock text={text} />
        </div>
    )
}
export function Trace({ kind }: { kind: "log" | "exec" }) {
    const [params, setParams] = useSearchParams()
    const set = (name: string, value: string) => {
        const next = new URLSearchParams(params)
        if (value) next.set(name, value)
        else next.delete(name)
        setParams(next, { replace: true })
    }
    const query = useQuery({
        queryKey: ["trace", kind, params.toString()],
        queryFn: () => api.trace(kind, params),
        refetchInterval: 10000,
    })
    const fields = kind === "log" ? ["since", "agent", "kinds", "grep"] : ["since", "grep"]
    return (
        <>
            <Heading
                title={kind === "log" ? "Journal" : "Commands"}
                description={
                    kind === "log"
                        ? "Activity across all sessions and workers."
                        : "Program starts across the sandbox and workers."
                }
            />
            <div className="flex flex-wrap items-end gap-3 rounded-lg border p-4">
                {fields.map((field) => (
                    <div key={field} className="space-y-2">
                        <Label htmlFor={field}>{field[0].toUpperCase() + field.slice(1)}</Label>
                        <Input
                            id={field}
                            placeholder={field === "since" ? "e.g. 2h" : field === "kinds" ? "shell,file" : undefined}
                            value={params.get(field) ?? ""}
                            onChange={(e) => set(field, e.target.value)}
                        />
                    </div>
                ))}
                {kind === "log" &&
                    ["changes", "errors"].map((field) => (
                        <label className="flex items-center gap-2 pb-2 text-sm" key={field}>
                            <input
                                type="checkbox"
                                checked={params.get(field) === "1"}
                                onChange={(e) => set(field, e.target.checked ? "1" : "")}
                            />
                            {field === "changes" ? "Changes only" : "Errors only"}
                        </label>
                    ))}
            </div>
            <QueryState query={query}>
                {(records) =>
                    typeof records === "string" ? (
                        <Lines text={records} />
                    ) : records.length ? (
                        <Lines
                            text={records
                                .map(
                                    (r) =>
                                        `${date(r.t)}  ${"cmd" in r ? `pid ${r.pid} (parent ${r.ppid}, uid ${r.uid}) ${r.cwd} $ ${r.cmd}` : JSON.stringify(r)}`,
                                )
                                .join("\n")}
                        />
                    ) : (
                        <EmptyState>No matching records.</EmptyState>
                    )
                }
            </QueryState>
        </>
    )
}
