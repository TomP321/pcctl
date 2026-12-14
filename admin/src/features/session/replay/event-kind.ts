import {
    AppWindow,
    Camera,
    FilePen,
    FilePlus,
    FileText,
    Keyboard,
    MessageSquare,
    MousePointer2,
    Plug,
    Terminal,
    Activity,
} from "lucide-react"
import type { ReplayEvent } from "@/api/types"
import type { Mark } from "./mapping"

export const EVENT_LEGEND = [
    ["Command", "bg-chart-4"],
    ["File", "bg-chart-3"],
    ["Desktop", "bg-chart-1"],
    ["Message", "bg-chart-2"],
    ["Call", "bg-chart-5"],
    ["Error", "bg-destructive"],
] as const

export function eventKind(event: ReplayEvent) {
    if (event.source === "call") return { icon: Plug, color: "bg-chart-5", label: "Call" }
    if (event.source === "exec" || event.op === "shell")
        return { icon: Terminal, color: "bg-chart-4", label: "Command" }
    if (["read", "search"].includes(event.op)) return { icon: FileText, color: "bg-chart-3", label: "File" }
    if (["create", "write", "edit"].includes(event.op)) {
        const icon = event.op === "create" || event.d?.kind === "create" ? FilePlus : FilePen
        return { icon, color: "bg-chart-3", label: "File" }
    }
    if (["prompt", "answer", "turn_end", "waiting"].includes(event.op))
        return { icon: MessageSquare, color: "bg-chart-2", label: "Message" }
    if (event.op === "screenshot") return { icon: Camera, color: "bg-chart-1", label: "Screenshot" }
    if (["key", "type", "keydown", "keyup"].includes(event.op))
        return { icon: Keyboard, color: "bg-chart-1", label: "Keyboard" }
    if (["click", "move", "scroll", "drag", "mousedown", "mouseup"].includes(event.op))
        return { icon: MousePointer2, color: "bg-chart-1", label: "Pointer" }
    if (["window", "windows"].includes(event.op)) return { icon: AppWindow, color: "bg-chart-1", label: "Window" }
    return { icon: Activity, color: "bg-chart-1", label: "Action" }
}

export function eventDetail(event: ReplayEvent) {
    const detail = event.d?.cmd ?? event.d?.text
    const command = typeof detail === "string" && detail !== event.text ? detail : null
    return [event.text, command, event.error].filter(Boolean).join("\n\n")
}

export function eventMark(event: ReplayEvent): Mark {
    return { t: event.t, title: event.text, color: event.error ? "z-[1] bg-destructive" : eventKind(event).color }
}
