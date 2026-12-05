export function fileKind(name: string, size: number | null) {
    const ext = name.split(".").pop()?.toLowerCase() ?? ""
    if (["png", "jpg", "jpeg", "gif", "webp", "avif", "bmp", "svg"].includes(ext)) return "image"
    if (["mp4", "webm", "ogv", "mkv"].includes(ext)) return "video"
    if (["mp3", "wav", "ogg", "m4a", "flac"].includes(ext)) return "audio"
    if (ext === "pdf") return "pdf"
    if (
        [
            "md",
            "markdown",
            "txt",
            "log",
            "json",
            "jsonl",
            "csv",
            "tsv",
            "xml",
            "yaml",
            "yml",
            "py",
            "js",
            "ts",
            "sh",
            "css",
            "html",
            "cast",
            "toml",
            "ini",
            "sql",
            "readme",
            "license",
            "makefile",
            "dockerfile",
        ].includes(ext) &&
        size !== null &&
        size <= 1_000_000
    )
        return ["md", "markdown"].includes(ext) ? "markdown" : "text"
    return "download"
}
