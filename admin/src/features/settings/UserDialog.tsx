import { useState } from "react"
import { admin } from "@/api/client"
import type { AdminUser } from "@/api/types"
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

/** Create a user, or set the password of an existing one. */
export function UserDialog({ existing, onClose }: { existing?: AdminUser; onClose: () => void }) {
    const [username, setUsername] = useState("")
    const [password, setPassword] = useState("")
    const [repeated, setRepeated] = useState("")
    const save = useChange(
        () => (existing ? admin.changeUser(existing.id, { password }) : admin.createUser({ username, password })),
        () => (existing ? `Password of ${existing.username} changed` : `User ${username} created`),
    )
    const mismatch = repeated !== "" && repeated !== password
    return (
        <Dialog open onOpenChange={(open) => !open && onClose()}>
            <DialogContent>
                <form
                    className="grid gap-4"
                    onSubmit={(event) => {
                        event.preventDefault()
                        if (!mismatch) save.mutate(undefined, { onSuccess: onClose })
                    }}
                >
                    <DialogHeader>
                        <DialogTitle>
                            {existing ? `Change the password of ${existing.username}` : "New user"}
                        </DialogTitle>
                        <DialogDescription>
                            At least 12 characters.{existing ? " Their other sessions are signed out." : ""}
                        </DialogDescription>
                    </DialogHeader>
                    {!existing && (
                        <div className="grid gap-2">
                            <Label htmlFor="user-name">Username</Label>
                            <Input
                                id="user-name"
                                required
                                maxLength={64}
                                autoComplete="off"
                                value={username}
                                onChange={(e) => setUsername(e.target.value)}
                            />
                        </div>
                    )}
                    <div className="grid gap-2">
                        <Label htmlFor="user-password">Password</Label>
                        <Input
                            id="user-password"
                            type="password"
                            required
                            minLength={12}
                            autoComplete="new-password"
                            value={password}
                            onChange={(e) => setPassword(e.target.value)}
                        />
                    </div>
                    <div className="grid gap-2">
                        <Label htmlFor="user-repeat">Repeat the password</Label>
                        <Input
                            id="user-repeat"
                            type="password"
                            required
                            autoComplete="new-password"
                            aria-invalid={mismatch}
                            value={repeated}
                            onChange={(e) => setRepeated(e.target.value)}
                        />
                        {mismatch && <p className="text-xs text-destructive">The passwords differ.</p>}
                    </div>
                    <DialogFooter>
                        <Button type="button" variant="outline" onClick={onClose}>
                            Cancel
                        </Button>
                        <Button type="submit" disabled={save.isPending || mismatch}>
                            {existing ? "Change password" : "Create user"}
                        </Button>
                    </DialogFooter>
                </form>
            </DialogContent>
        </Dialog>
    )
}
