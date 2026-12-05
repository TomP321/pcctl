import { useState } from "react"
import { useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"
import { api } from "@/api/client"
import type { Session } from "@/api/types"
import {
    AlertDialog,
    AlertDialogContent,
    AlertDialogTitle,
    AlertDialogDescription,
    AlertDialogCancel,
} from "@/components/ui/alert-dialog"
import { Button } from "@/components/ui/button"
import { date } from "@/lib/format"

export function DeleteSessions({
    sessions,
    onClose,
    onDeleted,
}: {
    sessions: Pick<Session, "id" | "started">[]
    onClose: () => void
    onDeleted: (ids: string[]) => void
}) {
    const queryClient = useQueryClient()
    const [progress, setProgress] = useState<number | null>(null)
    const single = sessions.length === 1
    const label = single ? "Delete session" : `Delete ${sessions.length} sessions`
    async function remove() {
        setProgress(0)
        const deleted: string[] = []
        const failed: string[] = []
        for (const [index, session] of sessions.entries()) {
            try {
                await api.deleteSession(session.id)
                deleted.push(session.id)
            } catch (error) {
                failed.push(`${session.id}: ${error instanceof Error ? error.message : String(error)}`)
            }
            setProgress(index + 1)
        }
        queryClient.setQueryData<Session[]>(["sessions"], (old) => old?.filter((row) => !deleted.includes(row.id)))
        onDeleted(deleted)
        void queryClient.invalidateQueries()
        if (failed.length) {
            toast.error(`${deleted.length} deleted, ${failed.length} failed`, { description: failed.join("; ") })
        } else {
            toast.success(single ? "Session deleted" : `${deleted.length} sessions deleted`)
        }
        onClose()
    }
    return (
        <AlertDialog
            open
            onOpenChange={(open) => {
                if (!open && progress === null) onClose()
            }}
        >
            <AlertDialogContent
                onEscapeKeyDown={(event) => {
                    if (progress !== null) event.preventDefault()
                }}
            >
                <AlertDialogTitle className="text-lg font-semibold">{label}?</AlertDialogTitle>
                <AlertDialogDescription className="space-y-2 text-sm text-muted-foreground">
                    {single && (
                        <span className="block break-all">
                            {sessions[0].id} · Started {date(sessions[0].started)}
                        </span>
                    )}
                    <span className="block">
                        {single ? "This session’s" : `These ${sessions.length} sessions’`} conversation, files,
                        screenshots, videos, terminal recordings, journal, commands and usage records will be
                        permanently removed from the sandbox’s recorded data, along with exclusive task folders. Shared
                        sandbox records and session container homes are retained.
                    </span>
                    <strong className="block text-foreground">This cannot be undone.</strong>
                </AlertDialogDescription>
                {progress !== null && (
                    <p role="status">
                        Deleting sessions: {progress} / {sessions.length}
                    </p>
                )}
                <div className="flex justify-end gap-2">
                    <AlertDialogCancel asChild>
                        <Button variant="outline" disabled={progress !== null}>
                            Cancel
                        </Button>
                    </AlertDialogCancel>
                    <Button variant="destructive" disabled={progress !== null} onClick={() => void remove()}>
                        {label}
                    </Button>
                </div>
            </AlertDialogContent>
        </AlertDialog>
    )
}
