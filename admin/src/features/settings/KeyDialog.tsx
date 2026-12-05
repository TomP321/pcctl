import { useState } from "react"
import { Copy } from "lucide-react"
import { toast } from "sonner"
import { admin } from "@/api/client"
import { keyTypes, type ApiKey, type KeyType } from "@/api/types"
import { Button } from "@/components/ui/button"
import {
    Dialog,
    DialogContent,
    DialogDescription,
    DialogFooter,
    DialogHeader,
    DialogTitle,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { useChange } from "./use-change"

function networks(text: string) {
    return text
        .split(/[\s,]+/)
        .map((value) => value.trim())
        .filter(Boolean)
}

function CreatedKey({ name, value, onClose }: { name: string; value: string; onClose: () => void }) {
    return (
        <>
            <DialogHeader>
                <DialogTitle>Key {name} created</DialogTitle>
                <DialogDescription>Copy it now: it will not be shown again.</DialogDescription>
            </DialogHeader>
            <code className="block rounded-md border bg-muted p-3 text-sm break-all" aria-label="New key">
                {value}
            </code>
            <DialogFooter>
                <Button
                    variant="outline"
                    onClick={() =>
                        void navigator.clipboard
                            .writeText(value)
                            .then(() => toast.success("Key copied"))
                            .catch(() => toast.error("Copy failed: select the key and copy it."))
                    }
                >
                    <Copy /> Copy
                </Button>
                <Button onClick={onClose}>Done</Button>
            </DialogFooter>
        </>
    )
}

/** Create a key, or edit the type and networks of an existing one. */
export function KeyDialog({ existing, onClose }: { existing?: ApiKey; onClose: () => void }) {
    const [name, setName] = useState(existing?.name ?? "")
    const [type, setType] = useState<KeyType>(existing?.type ?? "mcp")
    const [ips, setIps] = useState(existing?.allowed_ips.join("\n") ?? "")
    const create = useChange(admin.createKey, () => null)
    const change = useChange(
        (id: number) => admin.changeKey(id, { name, type, allowed_ips: networks(ips) }),
        () => `Key ${name} saved`,
    )
    const created = create.data?.result
    function submit(event: React.FormEvent) {
        event.preventDefault()
        if (existing) change.mutate(existing.id, { onSuccess: onClose })
        else create.mutate({ name, type, allowed_ips: networks(ips) })
    }
    return (
        <Dialog open onOpenChange={(open) => !open && onClose()}>
            <DialogContent>
                {created ? (
                    <CreatedKey name={created.key.name} value={created.value} onClose={onClose} />
                ) : (
                    <form className="grid gap-4" onSubmit={submit}>
                        <DialogHeader>
                            <DialogTitle>{existing ? `Edit key ${existing.name}` : "New API key"}</DialogTitle>
                            <DialogDescription>Letters, digits, '.', '_' and '-' in the name.</DialogDescription>
                        </DialogHeader>
                        <div className="grid gap-2">
                            <Label htmlFor="key-name">Name</Label>
                            <Input
                                id="key-name"
                                required
                                maxLength={40}
                                value={name}
                                onChange={(e) => setName(e.target.value)}
                            />
                        </div>
                        <div className="grid gap-2">
                            <Label htmlFor="key-type">Type</Label>
                            <select
                                id="key-type"
                                className="h-8 rounded-lg border border-input bg-background px-2 text-sm"
                                value={type}
                                onChange={(e) => setType(e.target.value as KeyType)}
                            >
                                {(Object.keys(keyTypes) as KeyType[]).map((value) => (
                                    <option key={value} value={value}>
                                        {keyTypes[value].label}
                                    </option>
                                ))}
                            </select>
                            <p className="text-xs text-muted-foreground">{keyTypes[type].description}</p>
                        </div>
                        <div className="grid gap-2">
                            <Label htmlFor="key-ips">Allowed IPs</Label>
                            <textarea
                                id="key-ips"
                                className="min-h-16 rounded-lg border border-input bg-transparent px-2.5 py-1 text-sm"
                                placeholder="Any address. Or one per line: 203.0.113.7, 10.0.0.0/8"
                                value={ips}
                                onChange={(e) => setIps(e.target.value)}
                            />
                        </div>
                        <DialogFooter>
                            <Button type="button" variant="outline" onClick={onClose}>
                                Cancel
                            </Button>
                            <Button type="submit" disabled={create.isPending || change.isPending}>
                                {existing ? "Save" : "Create key"}
                            </Button>
                        </DialogFooter>
                    </form>
                )}
            </DialogContent>
        </Dialog>
    )
}
