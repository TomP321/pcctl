import { useState } from "react"
import { useNavigate } from "react-router"
import { CircleStop, Download, Pencil, Trash2 } from "lucide-react"
import { zipPath } from "@/api/client"
import type { Session } from "@/api/types"
import { Button } from "@/components/ui/button"
import { DeleteSessions } from "@/features/sessions/DeleteSessions"
import { RenameSession } from "@/features/sessions/RenameSession"
import { StopSession } from "@/features/sessions/StopSession"

type Open = "rename" | "stop" | "delete" | null

/** The buttons of a session's page: rename, stop, download and delete. */
export function SessionActions({
    id,
    session,
    canChange,
}: {
    id: string
    session: Session | undefined
    canChange: boolean
}) {
    const navigate = useNavigate()
    const [open, setOpen] = useState<Open>(null)
    const [stopping, setStopping] = useState(false)
    const close = () => setOpen(null)
    return (
        <div className="flex flex-wrap gap-2">
            {canChange && (
                <Button variant="outline" disabled={!session} onClick={() => setOpen("rename")}>
                    <Pencil /> Rename
                </Button>
            )}
            {session?.active && (
                <Button variant="outline" disabled={stopping} onClick={() => setOpen("stop")}>
                    <CircleStop /> {stopping ? "Stopping…" : "Stop session"}
                </Button>
            )}
            <Button asChild variant="outline">
                <a href={zipPath(id)} download={`session-${id.slice(0, 8)}.zip`}>
                    <Download /> Download session (.zip)
                </a>
            </Button>
            {canChange && (
                <span title={session?.active !== false ? "Active sessions cannot be deleted." : undefined}>
                    <Button
                        variant="destructive"
                        disabled={session?.active !== false}
                        onClick={() => setOpen("delete")}
                    >
                        <Trash2 /> Delete session
                    </Button>
                </span>
            )}
            {session && open === "rename" && <RenameSession session={session} onClose={close} />}
            {session && open === "stop" && (
                <StopSession session={session} onClose={close} onStopping={() => setStopping(true)} />
            )}
            {session && open === "delete" && (
                <DeleteSessions
                    sessions={[session]}
                    onClose={close}
                    onDeleted={(ids) => {
                        if (ids.length) void navigate("/")
                    }}
                />
            )}
        </div>
    )
}
