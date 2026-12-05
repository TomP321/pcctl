import { Copy } from "lucide-react"
import { toast } from "sonner"
import { Button } from "@/components/ui/button"
/** A button that puts text on the clipboard and says whether it worked. */
export function CopyButton({ text, label = "Copy", what = "Text" }: { text: string; label?: string; what?: string }) {
    return (
        <Button
            variant="outline"
            size="sm"
            onClick={() =>
                void navigator.clipboard
                    .writeText(text)
                    .then(() => toast.success(`${what} copied`))
                    .catch(() => toast.error("Copy failed: select the text and copy it."))
            }
        >
            <Copy /> {label}
        </Button>
    )
}
