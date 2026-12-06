import { useEffect, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { ExternalLink } from "lucide-react"
import { toast } from "sonner"
import { admin } from "@/api/client"
import type { AccountLogin, AgentName } from "@/api/types"
import { CopyButton } from "@/components/CopyButton"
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
import { agentTitles } from "./account-fields"

function failureMessage(error: unknown) {
    return error instanceof Error ? error.message : String(error)
}

function lastLines(output: string, count = 12) {
    return output.trimEnd().split("\n").slice(-count).join("\n")
}

function PasteCode({ id }: { id: string }) {
    const [code, setCode] = useState("")
    const send = useMutation({
        mutationFn: (text: string) => admin.typeLogin(id, text),
        onSuccess: () => setCode(""),
        onError: (error) => toast.error(failureMessage(error)),
    })
    return (
        <form
            className="grid gap-2"
            onSubmit={(event) => {
                event.preventDefault()
                if (code.trim()) send.mutate(code.trim())
            }}
        >
            <Label htmlFor="login-code">Paste the code shown after you approve</Label>
            <div className="flex gap-2">
                <Input id="login-code" autoComplete="off" value={code} onChange={(e) => setCode(e.target.value)} />
                <Button type="submit" disabled={send.isPending || !code.trim()}>
                    Send
                </Button>
            </div>
        </form>
    )
}

function Progress({ id, login }: { id: string; login: AccountLogin }) {
    return (
        <div className="grid gap-4">
            {login.url ? (
                <p className="grid gap-1 text-sm">
                    <a
                        className="inline-flex items-center gap-1 font-medium underline"
                        href={login.url}
                        target="_blank"
                        rel="noopener noreferrer"
                    >
                        Open the sign-in page <ExternalLink className="size-3.5" />
                    </a>
                    <span className="break-all text-muted-foreground">{login.url}</span>
                </p>
            ) : (
                <p className="text-sm text-muted-foreground">Waiting for the sign-in link…</p>
            )}
            {login.agent === "codex" && login.code && (
                <div className="flex flex-wrap items-center gap-2">
                    <span className="text-sm">Enter this code on the page:</span>
                    <code className="rounded-md border bg-muted px-2 py-1 font-mono text-base" aria-label="Login code">
                        {login.code}
                    </code>
                    <CopyButton text={login.code} what="Code" />
                </div>
            )}
            {login.agent === "claude" && login.url && <PasteCode id={id} />}
        </div>
    )
}

function Outcome({ login }: { login: AccountLogin }) {
    if (login.state === "succeeded") return <p className="text-sm font-medium">Logged in.</p>
    if (login.state === "cancelled") return <p className="text-sm">The login was cancelled.</p>
    return (
        <div className="grid gap-2">
            <p className="text-sm font-medium text-destructive">The login failed (exit {login.exit ?? "unknown"}).</p>
            <pre
                className="max-h-56 overflow-auto rounded-md border bg-muted p-2 text-xs whitespace-pre-wrap"
                aria-label="Login output"
            >
                {lastLines(login.output) || "No output."}
            </pre>
        </div>
    )
}

/** Follow a subscription login that runs in the sandbox container, polling every two seconds. */
export function LoginDialog({ agent, id, onClose }: { agent: AgentName; id: string; onClose: () => void }) {
    const client = useQueryClient()
    const login = useQuery({
        queryKey: ["admin", "account-login", id],
        queryFn: () => admin.login(id),
        refetchInterval: (query) => (query.state.data && query.state.data.state !== "running" ? false : 2000),
    })
    const state = login.data?.state
    const running = state === undefined || state === "running"
    useEffect(() => {
        if (state === "succeeded") void client.invalidateQueries({ queryKey: ["admin", "accounts"] })
    }, [state, client])
    function close() {
        if (running) admin.cancelLogin(id).catch((error: unknown) => toast.error(failureMessage(error)))
        onClose()
    }
    return (
        <Dialog open onOpenChange={(open) => !open && close()}>
            <DialogContent>
                <DialogHeader>
                    <DialogTitle>Log in {agentTitles[agent]}</DialogTitle>
                    <DialogDescription>
                        Sign in on the page below with the account the sandbox should use.
                    </DialogDescription>
                </DialogHeader>
                {login.error ? (
                    <p className="text-sm text-destructive">{failureMessage(login.error)}</p>
                ) : login.data === undefined ? (
                    <p className="text-sm text-muted-foreground">Starting…</p>
                ) : running ? (
                    <Progress id={id} login={login.data} />
                ) : (
                    <Outcome login={login.data} />
                )}
                <DialogFooter>
                    <Button variant={running ? "outline" : "default"} onClick={close}>
                        {running ? "Cancel" : "Done"}
                    </Button>
                </DialogFooter>
            </DialogContent>
        </Dialog>
    )
}
