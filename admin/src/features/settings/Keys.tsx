import { useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { Pencil, Plus, Trash2 } from "lucide-react"
import { admin } from "@/api/client"
import { keyTypes, type ApiKey } from "@/api/types"
import { Heading } from "@/app/heading"
import { EmptyState, QueryState } from "@/components/states"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { date } from "@/lib/format"
import { Confirm } from "./Confirm"
import { KeyDialog } from "./KeyDialog"
import { useChange } from "./use-change"

function KeyRows({ keys }: { keys: ApiKey[] }) {
    const [editing, setEditing] = useState<ApiKey | null>(null)
    const [revoking, setRevoking] = useState<ApiKey | null>(null)
    const toggle = useChange(
        (key: ApiKey) => admin.changeKey(key.id, { enabled: !key.enabled }),
        (key) => `Key ${key.name} ${key.enabled ? "disabled" : "enabled"}`,
    )
    const revoke = useChange(
        (key: ApiKey) => admin.revokeKey(key.id),
        (key) => `Key ${key.name} revoked`,
    )
    if (!keys.length) return <EmptyState>No API keys yet.</EmptyState>
    return (
        <>
            <div className="overflow-x-auto rounded-xl border">
                <Table>
                    <TableHeader>
                        <TableRow>
                            <TableHead>Name</TableHead>
                            <TableHead>Type</TableHead>
                            <TableHead>Key</TableHead>
                            <TableHead>Allowed IPs</TableHead>
                            <TableHead>Last used</TableHead>
                            <TableHead>Created</TableHead>
                            <TableHead className="text-right">Actions</TableHead>
                        </TableRow>
                    </TableHeader>
                    <TableBody>
                        {keys.map((key) => (
                            <TableRow key={key.id} className={key.enabled ? undefined : "text-muted-foreground"}>
                                <TableCell className="font-medium">{key.name}</TableCell>
                                <TableCell>
                                    <Badge variant={key.type === "mcp" ? "default" : "secondary"}>
                                        {keyTypes[key.type].label}
                                    </Badge>
                                </TableCell>
                                <TableCell className="font-mono text-xs">{key.preview}</TableCell>
                                <TableCell className="text-xs">{key.allowed_ips.join(", ") || "Any"}</TableCell>
                                <TableCell>{date(key.last_used)}</TableCell>
                                <TableCell>{date(key.created)}</TableCell>
                                <TableCell className="space-x-1 text-right whitespace-nowrap">
                                    <Button
                                        size="sm"
                                        variant="outline"
                                        aria-label={`${key.enabled ? "Disable" : "Enable"} ${key.name}`}
                                        onClick={() => toggle.mutate(key)}
                                    >
                                        {key.enabled ? "Disable" : "Enable"}
                                    </Button>
                                    <Button
                                        size="icon-sm"
                                        variant="ghost"
                                        aria-label={`Edit ${key.name}`}
                                        onClick={() => setEditing(key)}
                                    >
                                        <Pencil />
                                    </Button>
                                    <Button
                                        size="icon-sm"
                                        variant="ghost"
                                        aria-label={`Revoke ${key.name}`}
                                        onClick={() => setRevoking(key)}
                                    >
                                        <Trash2 />
                                    </Button>
                                </TableCell>
                            </TableRow>
                        ))}
                    </TableBody>
                </Table>
            </div>
            {editing && <KeyDialog existing={editing} onClose={() => setEditing(null)} />}
            {revoking && (
                <Confirm
                    title={`Revoke ${revoking.name}?`}
                    action="Revoke key"
                    onConfirm={() => revoke.mutate(revoking)}
                    onClose={() => setRevoking(null)}
                >
                    Programs using this key lose access within seconds. This cannot be undone.
                </Confirm>
            )}
        </>
    )
}

export function Keys() {
    const keys = useQuery({ queryKey: ["admin", "keys"], queryFn: admin.keys })
    const [creating, setCreating] = useState(false)
    return (
        <>
            <Heading title="API keys" description="Who may open the sandbox and call the API.">
                <Button onClick={() => setCreating(true)}>
                    <Plus /> New key
                </Button>
            </Heading>
            <QueryState query={keys}>{(value) => <KeyRows keys={value} />}</QueryState>
            {creating && <KeyDialog onClose={() => setCreating(false)} />}
        </>
    )
}
