import clients from "../../../../sandbox/docs/clients/README.md?raw"

/** The connection part of sandbox/docs/clients, built into the admin so that it matches the release. */
export const GUIDE = clients.slice(clients.indexOf("## From a MacBook"), clients.indexOf("## The tools"))

export const REPOSITORY = "https://github.com/TomP321/pcctl/blob/main"

/**
 * Where a link of the guide leads: a heading of the page, or the file on GitHub.
 * @param href the link as written in the guide
 * @returns a #heading, the GitHub URL of a file of the repository, or the link itself
 */
export function linkTarget(href: string): string {
    if (href.startsWith("#")) return href
    let target: URL
    try {
        target = new URL(href, "https://repository/sandbox/docs/clients/")
    } catch {
        return href
    }
    return target.host === "repository" ? REPOSITORY + target.pathname + target.hash : href
}

/** The id a heading gets, as GitHub makes it: "From a MacBook, from scratch" becomes from-a-macbook-from-scratch. */
export function slug(text: string) {
    return text
        .toLowerCase()
        .replace(/[^\p{L}\p{N}\s-]/gu, "")
        .trim()
        .replace(/\s/g, "-")
}

/** The guide's commands with the address and, when typed, the key in place of HOST and KEY. */
export function filled(code: string, host: string, key: string) {
    const withHost = code.replace(/\bHOST\b/g, host)
    return key ? withHost.replace(/\bKEY\b/g, key) : withHost
}
