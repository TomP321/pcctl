import { useCallback, useEffect, useState, type RefObject } from "react"

/** Full screen for the whole replay panel, so the timeline and the lists stay next to the video. */
export function useFullscreen(panel: RefObject<HTMLDivElement | null>) {
    const [element, setElement] = useState<HTMLElement | null>(null)
    useEffect(() => {
        const update = () =>
            setElement(panel.current && document.fullscreenElement === panel.current ? panel.current : null)
        document.addEventListener("fullscreenchange", update)
        return () => document.removeEventListener("fullscreenchange", update)
    }, [panel])
    const toggle = useCallback(() => {
        if (document.fullscreenElement) void document.exitFullscreen().catch(() => {})
        else void panel.current?.requestFullscreen().catch(() => {})
    }, [panel])
    useEffect(() => {
        function onKey(event: KeyboardEvent) {
            // f as on video sites, but never while typing in a field
            const target = event.target
            if (
                event.ctrlKey ||
                event.metaKey ||
                event.altKey ||
                (target instanceof Element && target.closest("input, textarea, select, [contenteditable]"))
            )
                return
            if (event.key === "f") toggle()
        }
        window.addEventListener("keydown", onKey)
        return () => window.removeEventListener("keydown", onKey)
    }, [toggle])
    return { element, toggle }
}
