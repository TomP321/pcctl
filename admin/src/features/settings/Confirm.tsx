import type { ReactNode } from "react"
import {
    AlertDialog,
    AlertDialogCancel,
    AlertDialogContent,
    AlertDialogDescription,
    AlertDialogTitle,
} from "@/components/ui/alert-dialog"
import { Button } from "@/components/ui/button"

export function Confirm({
    title,
    action,
    children,
    onConfirm,
    onClose,
}: {
    title: string
    action: string
    children: ReactNode
    onConfirm: () => void
    onClose: () => void
}) {
    return (
        <AlertDialog open onOpenChange={(open) => !open && onClose()}>
            <AlertDialogContent>
                <AlertDialogTitle className="text-lg font-semibold">{title}</AlertDialogTitle>
                <AlertDialogDescription className="text-sm text-muted-foreground">{children}</AlertDialogDescription>
                <div className="flex justify-end gap-2">
                    <AlertDialogCancel asChild>
                        <Button variant="outline">Cancel</Button>
                    </AlertDialogCancel>
                    <Button
                        variant="destructive"
                        onClick={() => {
                            onConfirm()
                            onClose()
                        }}
                    >
                        {action}
                    </Button>
                </div>
            </AlertDialogContent>
        </AlertDialog>
    )
}
