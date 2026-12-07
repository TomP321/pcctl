// pcctl plugin for OpenCode: tells the pcctl daemon what the agent does, for the journal, `pcctl agents` and the panel.
// Written by `pcctl ensure`; edits are overwritten. It only reports: a failure here is never OpenCode's problem.
import { Plugin } from "@opencode/plugin"
import { spawn } from "node:child_process"

const PCCTL = "__PCCTL__"
let queue = Promise.resolve()

// one report at a time, so the journal keeps the order in which things happened
function report(event, payload) {
  queue = queue.then(
    () =>
      new Promise((resolve) => {
        try {
          // detached: OpenCode kills its other children when a location shuts down
          const options = { stdio: ["pipe", "ignore", "ignore"], timeout: 5000, detached: true }
          const child = spawn(PCCTL, ["hook", event], options)
          child.on("error", resolve)
          child.on("close", resolve)
          child.stdin.on("error", () => {})
          child.stdin.end(JSON.stringify(payload))
        } catch {
          resolve()
        }
      }),
  )
}

// tool input without the bulk: a written file can be megabytes, the journal needs its size
function slim(input) {
  if (!input || typeof input !== "object") return {}
  const out = {}
  for (const [key, value] of Object.entries(input)) {
    if (typeof value === "string" && value.length > 50000) out[key] = value.slice(0, 50000)
    else if (typeof value !== "function") out[key] = value
  }
  return out
}

// the pcctl tools are recorded by the daemon; Code Mode calls are reported one by one, not as their wrapper
function ours(event, done) {
  const tool = String(event.tool ?? "")
  if (tool.startsWith("pc_")) return true
  if (tool !== "execute") return false
  return !done || (event.result?.output?.toolCalls ?? []).length > 0
}

export default Plugin.define({
  id: "pcctl",
  async setup(ctx) {
    const cwd = ctx.location?.directory
    const models = new Map()
    const said = new Map()
    const about = (sessionID) => ({ source: "opencode", session_id: sessionID, cwd, model: models.get(sessionID) })
    const call = (event) => ({
      ...about(event.sessionID),
      tool_name: event.tool,
      tool_input: slim(event.input),
      tool_use_id: event.id,
    })

    await ctx.session.hook("prompt", (event) => {
      try {
        if (!models.has(event.sessionID)) {
          models.set(event.sessionID, undefined)
          report("session-start", about(event.sessionID))
        }
        report("prompt", { ...about(event.sessionID), prompt: String(event.prompt?.text ?? "") })
      } catch {}
    })

    await ctx.tool.hook("execute.before", (event) => {
      try {
        if (!ours(event, false)) report("pre-tool", call(event))
      } catch {}
    })

    await ctx.tool.hook("execute.after", (event) => {
      try {
        if (ours(event, true)) return
        const output = event.result?.output
        const exit = event.result?.metadata?.exit ?? output?.exitCode ?? 0
        const payload = call(event)
        if (typeof output?.wallTimeSeconds === "number") payload.duration_ms = Math.round(output.wallTimeSeconds * 1000)
        if (event.status === "error") {
          payload.error = String(event.error?.message ?? "failed")
          report("tool-failed", payload)
        } else if (typeof exit === "number" && exit !== 0) {
          payload.error = `Exit code ${exit}\n${typeof output?.output === "string" ? output.output.slice(0, 400) : ""}`
          report("tool-failed", payload)
        } else {
          payload.tool_response = typeof output === "string" && output.startsWith("Created") ? { type: "create" } : {}
          report("post-tool", payload)
        }
      } catch {}
    })

    const controller = new AbortController()
    void (async () => {
      try {
        for await (const event of ctx.event.subscribe({ signal: controller.signal })) {
          const type = String(event?.type ?? "")
          const data = event?.data ?? {}
          if (type === "session.step.started") models.set(data.sessionID, data.model?.id)
          else if (type === "session.text.ended") said.set(data.sessionID, String(data.text ?? "").slice(0, 2000))
          else if (type === "permission.asked") {
            const what = `${data.action ?? "?"} ${Array.isArray(data.resources) ? data.resources.join(", ") : ""}`
            report("notify", {
              ...about(data.sessionID),
              notification_type: "permission_prompt",
              message: `OpenCode asks your permission: ${what.trim()}`,
            })
          } else if (type.startsWith("session.execution.") && type !== "session.execution.started") {
            report("stop", { ...about(data.sessionID), last_assistant_message: said.get(data.sessionID) })
            said.delete(data.sessionID)
          }
        }
      } catch {}
    })()
    // `opencode run` ends with its turn: the last reports must leave before the server does
    return async () => {
      controller.abort()
      await queue
    }
  },
})
