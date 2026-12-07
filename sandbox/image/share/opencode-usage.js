// Sandbox plugin for OpenCode: one line per model request in __FOLDER__/<session>.jsonl, which the monitor reads.
// Written by sandbox-accounts; edits are overwritten. A failure here is never OpenCode's problem.
import { Plugin } from "@opencode/plugin"
import { appendFileSync, mkdirSync } from "node:fs"

const FOLDER = "__FOLDER__"

export default Plugin.define({
  id: "sandbox-usage",
  async setup(ctx) {
    const models = new Map()
    const controller = new AbortController()
    void (async () => {
      try {
        mkdirSync(FOLDER, { recursive: true })
        for await (const event of ctx.event.subscribe({ signal: controller.signal })) {
          const data = event?.data ?? {}
          if (event?.type === "session.step.started") models.set(data.assistantMessageID, data.model)
          if (event?.type !== "session.step.ended") continue
          const model = models.get(data.assistantMessageID)
          models.delete(data.assistantMessageID)
          const line = {
            t: (event.created ?? Date.now()) / 1000,
            session: data.sessionID,
            message: data.assistantMessageID,
            model: model?.id,
            provider: model?.providerID,
            tokens: data.tokens,
            cost: data.cost,
          }
          const name = String(data.sessionID).replace(/[^A-Za-z0-9_-]/g, "")
          try {
            appendFileSync(`${FOLDER}/${name}.jsonl`, JSON.stringify(line) + "\n")
          } catch {}
        }
      } catch {}
    })()
    return () => controller.abort()
  },
})
