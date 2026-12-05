import ReactMarkdown from "react-markdown"
import remarkGfm from "remark-gfm"
export function Markdown({ text, base }: { text: string; base: string }) {
    return (
        <div className="space-y-3 rounded-lg border p-5 break-words [&_a]:underline [&_blockquote]:border-l-2 [&_blockquote]:pl-3 [&_h1]:text-xl [&_h2]:text-lg [&_h3]:font-semibold [&_img]:max-w-full [&_li]:ml-5 [&_li]:list-disc [&_p]:my-3 [&_pre]:overflow-auto [&_pre]:rounded-md [&_pre]:bg-muted [&_pre]:p-3 [&_td]:border [&_td]:p-2 [&_th]:border [&_th]:p-2">
            <ReactMarkdown
                remarkPlugins={[remarkGfm]}
                urlTransform={(url) => {
                    try {
                        const target = new URL(url, new URL(base, location.origin))
                        return target.origin === location.origin && target.pathname.startsWith("/api/monitor/")
                            ? target.pathname + target.search + target.hash
                            : ""
                    } catch {
                        return ""
                    }
                }}
                components={{
                    a: ({ href, children }) =>
                        href ? (
                            <a href={href} target="_blank" rel="noopener noreferrer">
                                {children}
                            </a>
                        ) : (
                            <span>{children}</span>
                        ),
                    img: ({ src, alt }) => (src ? <img src={src} alt={alt ?? ""} loading="lazy" /> : null),
                }}
            >
                {text}
            </ReactMarkdown>
        </div>
    )
}
