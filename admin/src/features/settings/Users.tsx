import { useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { KeyRound, Plus, Trash2 } from "lucide-react"
import { admin, type Identity } from "@/api/client"
import type { AdminUser } from "@/api/types"
import { Heading } from "@/app/heading"
import { QueryState } from "@/components/states"
import { Button } from "@/components/ui/button"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { date } from "@/lib/format"
import { Confirm } from "./Confirm"
import { UserDialog } from "./UserDialog"
import { useChange } from "./use-change"

function UserRows({ users, identity }: { users: AdminUser[]; identity: Identity }) {
    const [password, setPassword] = useState<AdminUser | null>(null)
    const [deleting, setDeleting] = useState<AdminUser | null>(null)
    const toggle = useChange(
        (user: AdminUser) => admin.changeUser(user.id, { enabled: !user.enabled }),
        (user) => `User ${user.username} ${user.enabled ? "disabled" : "enabled"}`,
    )
    const remove = useChange(
        (user: AdminUser) => admin.deleteUser(user.id),
        (user) => `User ${user.username} deleted`,
    )
    return (
        <>
            <div className="overflow-x-auto rounded-xl border">
                <Table>
                    <TableHeader>
                        <TableRow>
                            <TableHead>Username</TableHead>
                            <TableHead>Status</TableHead>
                            <TableHead>Last login</TableHead>
                            <TableHead>Created</TableHead>
                            <TableHead className="text-right">Actions</TableHead>
                        </TableRow>
                    </TableHeader>
                    <TableBody>
                        {users.map((user) => {
                            const self = user.username === identity.username
                            return (
                                <TableRow key={user.id} className={user.enabled ? undefined : "text-muted-foreground"}>
                                    <TableCell className="font-medium">
                                        {user.username}
                                        {self && <span className="ml-2 text-xs text-muted-foreground">(you)</span>}
                                    </TableCell>
                                    <TableCell>{user.enabled ? "Enabled" : "Disabled"}</TableCell>
                                    <TableCell>{date(user.last_login)}</TableCell>
                                    <TableCell>{date(user.created)}</TableCell>
                                    <TableCell className="space-x-1 text-right whitespace-nowrap">
                                        <Button
                                            size="sm"
                                            variant="outline"
                                            disabled={self}
                                            title={self ? "You cannot disable yourself" : undefined}
                                            onClick={() => toggle.mutate(user)}
                                        >
                                            {user.enabled ? "Disable" : "Enable"}
                                        </Button>
                                        <Button
                                            size="icon-sm"
                                            variant="ghost"
                                            aria-label={`Change the password of ${user.username}`}
                                            onClick={() => setPassword(user)}
                                        >
                                            <KeyRound />
                                        </Button>
                                        <Button
                                            size="icon-sm"
                                            variant="ghost"
                                            aria-label={`Delete ${user.username}`}
                                            disabled={self}
                                            title={self ? "You cannot delete yourself" : undefined}
                                            onClick={() => setDeleting(user)}
                                        >
                                            <Trash2 />
                                        </Button>
                                    </TableCell>
                                </TableRow>
                            )
                        })}
                    </TableBody>
                </Table>
            </div>
            {password && <UserDialog existing={password} onClose={() => setPassword(null)} />}
            {deleting && (
                <Confirm
                    title={`Delete ${deleting.username}?`}
                    action="Delete user"
                    onConfirm={() => remove.mutate(deleting)}
                    onClose={() => setDeleting(null)}
                >
                    They are signed out at once and can no longer sign in.
                </Confirm>
            )}
        </>
    )
}

export function Users({ identity }: { identity: Identity }) {
    const users = useQuery({ queryKey: ["admin", "users"], queryFn: admin.users })
    const [creating, setCreating] = useState(false)
    return (
        <>
            <Heading title="Users" description="Who may sign in to this admin.">
                <Button onClick={() => setCreating(true)}>
                    <Plus /> New user
                </Button>
            </Heading>
            <QueryState query={users}>{(value) => <UserRows users={value} identity={identity} />}</QueryState>
            {creating && <UserDialog onClose={() => setCreating(false)} />}
        </>
    )
}
