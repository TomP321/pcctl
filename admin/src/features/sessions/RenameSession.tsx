import { useState } from "react"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { api } from "@/api/client"
import type { Session } from "@/api/types"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"

/** The longest name the monitor accepts. */
const NAME_MAX = 80

export function RenameSession({ session, onClose }: { session: Pick<Session, "id" | "name">; onClose: () => void }) {
    const queryClient = useQueryClient()
    const [name, setName] = useState(session.name ?? "")
    const rename = useMutation({
        mutationFn: () => api.renameSession(session.id, name),
        onSuccess: (saved) => {
            queryClient.setQueryData<Session[]>(["sessions"], (old) =>
                old?.map((row) => (row.id === session.id ? { ...row, name: saved.name ?? undefined } : row)),
            )
            void queryClient.invalidateQueries({ queryKey: ["sessions"] })
            onClose()
        },
    })
    return (
        <Dialog open onOpenChange={(open) => !open && onClose()}>
            <DialogContent>
                <DialogHeader>
                    <DialogTitle>Rename session</DialogTitle>
                    <DialogDescription>Leave it empty to show the session’s identifier again.</DialogDescription>
                </DialogHeader>
                <form
                    className="space-y-4"
                    onSubmit={(event) => {
                        event.preventDefault()
                        rename.mutate()
                    }}
                >
                    <Input
                        autoFocus
                        aria-label="Session name"
                        placeholder={session.id.slice(0, 8)}
                        maxLength={NAME_MAX}
                        value={name}
                        onChange={(event) => setName(event.target.value)}
                    />
                    {rename.error && (
                        <p role="alert" className="text-sm text-destructive">
                            {rename.error.message}
                        </p>
                    )}
                    <div className="flex justify-end gap-2">
                        <Button type="button" variant="outline" onClick={onClose}>
                            Cancel
                        </Button>
                        <Button type="submit" disabled={rename.isPending}>
                            Save
                        </Button>
                    </div>
                </form>
            </DialogContent>
        </Dialog>
    )
}
