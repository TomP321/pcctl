import { useMutation, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"
import { admin } from "@/api/client"
import type { Session } from "@/api/types"
import {
    AlertDialog,
    AlertDialogCancel,
    AlertDialogContent,
    AlertDialogDescription,
    AlertDialogTitle,
} from "@/components/ui/alert-dialog"
import { Button } from "@/components/ui/button"

export function StopSession({
    session,
    onClose,
    onStopping,
}: {
    session: Pick<Session, "id" | "name">
    onClose: () => void
    onStopping: () => void
}) {
    const queryClient = useQueryClient()
    const stop = useMutation({
        mutationFn: () => admin.stopSession(session.id),
        onSuccess: ({ stopping }) => {
            toast.success(`Stopping ${stopping.length} ${stopping.length === 1 ? "container" : "containers"}`)
            onStopping()
            void queryClient.invalidateQueries({ queryKey: ["sessions"] })
        },
        onError: (error) => toast.error("The session was not stopped", { description: error.message }),
        onSettled: onClose,
    })
    return (
        <AlertDialog open onOpenChange={(open) => !open && !stop.isPending && onClose()}>
            <AlertDialogContent>
                <AlertDialogTitle className="text-lg font-semibold">Stop session?</AlertDialogTitle>
                <AlertDialogDescription className="space-y-2 text-sm text-muted-foreground">
                    <span className="block break-all">{session.name ?? session.id}</span>
                    <span className="block">
                        The session’s container and those of the tasks it started are shut down now, even while an agent
                        is working: the answer in progress is lost. What was recorded and the files already written
                        remain.
                    </span>
                    <strong className="block text-foreground">
                        This session cannot be started again: its client has to open a new one.
                    </strong>
                </AlertDialogDescription>
                <div className="flex justify-end gap-2">
                    <AlertDialogCancel asChild>
                        <Button variant="outline" disabled={stop.isPending}>
                            Cancel
                        </Button>
                    </AlertDialogCancel>
                    <Button variant="destructive" disabled={stop.isPending} onClick={() => stop.mutate()}>
                        Stop session
                    </Button>
                </div>
            </AlertDialogContent>
        </AlertDialog>
    )
}
