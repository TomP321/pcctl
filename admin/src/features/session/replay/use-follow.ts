import { useEffect, useRef } from "react"

/** Keeps a list's current row in view while Follow is on, and turns Follow off when the reader scrolls. */
export function useFollow<Row extends HTMLElement>(
    follow: boolean,
    setFollow: (follow: boolean) => void,
    current: number,
    rows: unknown,
) {
    const list = useRef<HTMLDivElement>(null)
    const active = useRef<Row>(null)
    const automaticScroll = useRef<number | null>(null)
    useEffect(() => {
        const row = active.current
        const container = list.current
        if (!follow || !row || !container) return
        const top = row.getBoundingClientRect().top - container.getBoundingClientRect().top
        if (top < 0 || top + row.offsetHeight > container.clientHeight) {
            container.scrollTop += top - (container.clientHeight - row.offsetHeight) / 2
            automaticScroll.current = container.scrollTop
        }
    }, [current, follow, rows])
    const scrolling = {
        onWheel: () => setFollow(false),
        onTouchMove: () => setFollow(false),
        onScroll: (event: React.UIEvent<HTMLDivElement>) => {
            if (event.currentTarget.scrollTop !== automaticScroll.current) setFollow(false)
            automaticScroll.current = null
        },
    }
    return { list, active, scrolling }
}
