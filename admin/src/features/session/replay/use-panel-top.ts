import { useLayoutEffect, type RefObject } from "react"

/** Tells the panel where it starts on the page (--replay-top), so its height can fill the rest of the window. */
export function usePanelTop(panel: RefObject<HTMLDivElement | null>) {
    useLayoutEffect(() => {
        const element = panel.current
        if (!element) return
        function measure() {
            if (!element) return
            element.style.setProperty("--replay-top", `${element.getBoundingClientRect().top + window.scrollY}px`)
        }
        measure()
        window.addEventListener("resize", measure)
        const main = element.closest("main")
        const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(measure)
        if (main) observer?.observe(main)
        return () => {
            window.removeEventListener("resize", measure)
            observer?.disconnect()
        }
    }, [panel])
}
