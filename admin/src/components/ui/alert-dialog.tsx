import type { ComponentProps } from "react"
import { AlertDialog as Primitive } from "radix-ui"

function AlertDialogContent({ children, ...props }: ComponentProps<typeof Primitive.Content>) {
    return (
        <Primitive.Portal>
            <Primitive.Overlay className="fixed inset-0 z-50 bg-black/40" />
            <Primitive.Content
                className="fixed top-1/2 left-1/2 z-50 grid w-full max-w-[calc(100%-2rem)] -translate-x-1/2 -translate-y-1/2 gap-4 rounded-xl bg-popover p-5 text-popover-foreground shadow-lg ring-1 ring-foreground/10 sm:max-w-md"
                {...props}
            >
                {children}
            </Primitive.Content>
        </Primitive.Portal>
    )
}
const AlertDialog = Primitive.Root
const AlertDialogTitle = Primitive.Title
const AlertDialogDescription = Primitive.Description
const AlertDialogCancel = Primitive.Cancel
export { AlertDialog, AlertDialogContent, AlertDialogTitle, AlertDialogDescription, AlertDialogCancel }
