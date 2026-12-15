# Sandbox admin

A React interface to review the sandbox monitor's records, and rename, stop and delete sessions.
Open `https://<host>[:port]/admin/` and sign in using username and password. No credentials or
records are embedded in the bundle or stored in session storage. The backend sets a secure,
HttpOnly session cookie. The sidebar lists **Sessions**, **Usage**, **Stats** and **Docs**, the signed-in user, Sign
out, and a Settings group with **Accounts**, **API keys**, **Users**, **Prices** and **Updates** (with the number of
suggestions). A session's journal, commands and
recordings are tabs of its page, so the sidebar has no separate pages for them.

## Accounts

Settings → **Accounts** chooses how Claude Code, Codex and OpenCode log in and with which model; a change applies
to the task and session containers created after it. The page shows a card per agent with what the sandbox reports about its
login (logged in, expiring within 3 days, expired or not; how: browser subscription login, token, API key; the
account, plan, expiry, last refresh, version with a link to Updates when a newer one is out; the plain lines under
"What the sandbox printed"; Refresh asks again; **Log out** on the card of an agent that has a login, below; when the launcher cannot be reached, its sentence instead), the switch **Agents act without
asking for permission**, and a card per agent: the login method (Subscription, API key, None), the API key as
`set (…abcd)` with Replace and Clear (clearing the key of the API key method selects None), Claude's optional
long-lived token, the model (a select: the models the account offers, then the others this release knows, with
the chosen one's description) and the effort (default, low, medium, high, xhigh, max). Save sends only the fields
that changed, with the CSRF header; secret values are never shown again. **Log in with the browser** (Subscription)
first saves that method if it is not the stored one, then starts the login in the sandbox container and opens a
dialog that polls every two seconds: the sign-in link (new tab), Codex's one-time code with a Copy button, and for
Claude the field "Paste the code shown after you approve". The dialog ends with success (and refreshes the status)
or the last lines of the output; Cancel stops the login.

**Log out** is on the login card of every agent the sandbox reports with a login (a browser login, a token, an
API key, Codex's `auth.json`, OpenCode's endpoint), whatever method is stored. It asks for confirmation, saying
what is removed, then calls `POST /api/admin/accounts/{agent}/logout`: for Claude Code and Codex the sandbox
forgets the login stored in its home and in the homes of its containers, and the stored token or key is
cleared; for OpenCode the endpoint's key is cleared and the base URL, model and context window stay. The login
method becomes None, and the page shows the backend's answer. New containers start without the account; a
container already running keeps its login until it ends. Choosing None and saving clears only what is stored
in these settings: a browser login stays in the sandbox's home until Log out.

OpenCode talks to an OpenAI-compatible endpoint, so its card differs: the login method is **OpenAI-compatible
endpoint** or **None**, and there is no browser login. With the endpoint the card shows the Base URL, the optional
API key (`set (…abcd)` with Replace and Clear like the other keys; no hint for a key shorter than 12 characters),
the Model as free text with the models the endpoint serves as suggestions when the sandbox reported them, the
Context window in tokens (emptying the field keeps the stored one) and the Effort; with None they are hidden and
the backend clears the key. The backend refuses the endpoint without a base URL or a model, in one sentence. Its
login card reads **Endpoint answers** or **Endpoint does not answer** (the sandbox asked the endpoint for its
models), shows the Base URL and what the sandbox says about it, and **Not in this image** when the sandbox's
report has no OpenCode, as from an image older than this admin. A backend that describes only two agents gets two
cards.

## Updates

Settings → **Updates** lists the suggestions of `GET /api/admin/updates`: a newer sandbox image or agent with the
command that takes it (Copy), and the models an account offers above the one in use (**Use** saves it, **Dismiss**
stops suggesting it); then the installed and published versions of the image, Claude Code, Codex and OpenCode
(no model is suggested for OpenCode: its models are its endpoint's), and the sources that did not answer. **Check
now** reads the sources again; otherwise the page and the sidebar ask at most every ten minutes.

## Docs

**Docs** shows how to connect a client: the connection sections of `sandbox/docs/clients/README.md`, imported as text at build time
(`src/features/docs/guides.ts`), so a change to it needs `make admin`, which CI checks. Its links to other files
open them on GitHub. In code HOST and KEY become the address and the key typed above the guide (the address starts
as this page's host; cloud clients need the public one); the key stays in the page. Each block has Copy.

## API keys and users

**API keys** lists the keys with their type, a prefix of the value, the allowed IPs and when they were last
used. **New key** asks for a name, the type chosen from the enum (**Sandbox (MCP)**: the sandbox's MCP tools,
files and monitor; **API**: the backend's `/api/v1` endpoints only) and optional IPs or networks; the full
value is shown once, with a Copy button. Each key can be disabled, enabled, edited (name, type, IPs) or
revoked; programs lose access within seconds. **Users** creates users (password of 12 or more characters,
typed twice), changes passwords, disables and deletes them; the signed-in user cannot disable or delete
themselves. Both pages call `/api/admin/` with the session cookie and the CSRF header.

## Prices

Settings → **Prices** lists the deployment's model prices in USD per million tokens, with a model
filter and the table's update date. **Update prices** refreshes the table from LiteLLM, lists added
models and old/new rates, and shows the number of sessions still being recomputed. The page polls
every three seconds while recomputation is pending and every thirty seconds otherwise. The Stats
price note links here. The update uses the same authenticated API and CSRF header as the other settings.

## Sessions and statistics

Above the Sessions table, All, 1 day, 1 week and 1 month keep the sessions started in that window (counted
back from now), and the API key select keeps those opened with one key, listing the keys of the window with
their count. Both stay in the address (`range`, `key`) with the sort.

Click the Started, Duration, Cost or Calls column header to sort the Sessions table, and click again
to reverse it. Sessions without a value stay at the end. The `sort` and `dir` URL parameters preserve
the order on reload and back navigation, independently of the filter and checkbox selection.

Usage opens with the account limits now: for each agent's subscription window, the percentage left, when
it resets and how old the reading is. Agents report their limits only while they work, so a reading can be
hours old: **Refresh** asks Claude Code and Codex now (`POST /api/admin/accounts/limits/refresh`, a few seconds,
no model call), says which agents answered and why another did not, and reads the cards again. When a window reset after the last reading, the card says Unknown: the account may also be
used outside the sandbox, so what is left is not guessed. The share used in the selected
period follows. The table below lists requests, input, output and cache tokens and estimated cost by session
or model; filter it by text, harness (`claude-code`, `codex`, `opencode`) and model (the totals above it follow
the filters) and sort any column.

The Conversation, Commands and Journal tabs of a session have a
**Copy all** button that copies the whole text, regardless of the line filter.

The **Network** tab of a session lists the HTTP requests made from its container and from the containers of
its tasks, by any program: an agent's own calls, `curl`, a script, the browser. Each row has the time, the
program, the method, the host, the path, the status, the duration and the size of the response; a failed one
is red, and a connection that could not be decrypted (HTTP/2 only, a pinned certificate, a host of
`SANDBOX_HTTP_TRACE_PASS`) shows as `TUNNEL`, not read. Filter by text or by any column. Clicking a request opens
its headers and the first part of its bodies, JSON indented; secret headers and credential fields are masked
by the recorder before they are written. The tab reloads every ten seconds and loads the newest 2000 requests.
A session that ran in the sandbox itself, without a container of its own, shows what the sandbox recorded
while it ran. `SANDBOX_HTTP_TRACE=0` in `.env` turns the recording off.

Stats shows completed sessions with cached usage reports. The period is chosen with Today, 7 days,
30 days (default), This month, Last month, All time, or Custom with From and To dates (inclusive, in the
browser's calendar; the monitor groups days in its own time zone). The API key filter lists the keys that
opened sessions in that period, with their count. Period and key stay in the address (`range`, or `from`
and `to`, and `key`).
It includes totals and averages, sortable model statistics, a daily cost chart (in the monitor's time
zone), and a table of every session of the period with its key, models, duration, requests, input,
output and cache tokens and cost, filtered by text, model and harness and sorted by any column (cost first).
The cards above give the period's input, output, cache read and cache write tokens; the model table splits
them the same way. Older completed sessions without
a usable report are counted separately and do not enter any totals or averages. Average session
duration uses the full session span; average model duration uses the model's runs. A model's average
cost per session divides its known cost by the distinct sessions in which it ran. Runs with unknown
prices contribute tokens, requests and duration, not cost; model rows flag their count. Costs are
estimated at API prices.

## Renaming and stopping sessions

**Rename** in a session's page gives it a name of at most 80 characters, shown as the page's title and in the Name
column of the Sessions table, which the text filter also searches; an empty name shows the identifier again. Only
the key names that can delete sessions can rename them. **Stop session**, shown while the session is active, shuts
down its container and those of the tasks it started, after a confirmation, also while an agent is working. The
session cannot be started again: its client is told to open a new one. The records remain.

## Deleting sessions

Only API key names in `SANDBOX_ADMIN_KEYS` (default `admin,admin-ui`) can delete sessions. Open a session and
choose **Delete session**, or select inactive rows in the Sessions table and choose **Delete N sessions**.
The confirmation lists the records removed and warns that deletion is permanent. The monitor retains the
shared sandbox records and a deletion audit event. The monitor also removes exclusive task folders; launcher-owned session container homes remain read-only. Deleted
sessions do not return after polling or restart. Bulk deletion proceeds one session at a time and reports
the outcome of each failed request.

## Session files

The Input and Output tabs show the recorded requests, answers and attachments rather than the live task
workspace. Output includes copies of linked and inline task files, retaining safe subfolders. An answer's
Markdown links to those copies (or earlier copies for unchanged files) and lists the reasons for omitted
files. The gateway limits new copies to 256 MiB per file and 1 GiB per answer by default.

The Files tab lists each task folder and the session container’s `work/` directory (not its home).
Expand folders and files for previews or use the download links. Each root and subfolder has a ZIP
download. The session header downloads a single ZIP with the recorded session under `record/` and
workspace roots under `workspace/`. Downloads are ordinary browser links authenticated by the
backend session cookie, not JavaScript blobs. The workspace is live and may change during downloads.
Symlinks, special files and multiply-linked regular files are excluded.

## Session replay

Sessions with a screen recording open on the Replay tab. Select a task's recording, play at 1×–8× speed,
or seek using the timeline or activity rows. The list follows the current frame until you scroll manually;
use Follow to resume. Filter journal actions, client calls, program starts (off by default), errors and text.
**Full screen** (button, `f` or a double click on the video) puts the video, the timeline and the event list in full screen together, so you
can still jump from one event to the next; the video's own full-screen button is removed from its controls for that reason.
The timeline uses the monitor's segment map to skip recording gaps; when original segments have been removed,
the earliest event in the selected window minus two seconds provides an approximate start. The Video tab
still provides the original recordings and downloads. Replay refreshes every ten seconds until completion.

The list beside the video has two tabs, **Activity** and **Network**, and one Follow for both. Network shows
the HTTP requests made from the container the selected recording shows (a task's, or the session's own), oldest
first, in step with the video: the row of the last request started is highlighted, and the requests still
waiting for their answer at that moment are tinted, so a long model call stays marked while the agent waits.
A row has the position in the video, the method, the host and path, the duration from one second up and the
status; a failed one is red and a connection that was not read shows as a tunnel. Clicking a row seeks the
video there; the button at its right end opens the same panel as the session's Network tab (headers and
bodies), also in full screen. Filter by text or to the failed ones. While this tab is open the timeline marks
the requests instead of the activity. The requests are loaded when the tab is first opened (the newest 2000 of
the session) and reloaded every ten seconds only while the session's replay is not complete.

## Development

Use Node 22 or newer and the locked dependencies:

```sh
npm ci
SANDBOX_URL=https://localhost:8443 npm run dev
```

Open the Vite address under `/admin/`. The development proxy forwards `/api/` to the
given sandbox with certificate verification disabled for local test certificates. Production
uses the sandbox's HTTPS proxy. Media and download links point to `/api/monitor/`.

## Structure and conventions

- `src/main.tsx`: router, query cache, tooltip and notification providers.
- `src/app/`: browser session guard, navigation, theme and status.
- `src/api/`: the typed monitor client and wire types. All requests go through this module.
- `src/features/`: session list with its rename, stop and delete dialogs, session detail and its request log, login, settings, usage and stats.
- `src/components/`: shared file previews, Markdown, log views and loading/error/empty states.
- `src/components/ui/`: shadcn/ui primitives, radix-nova style.
- `src/lib/`: formatting and pure helpers.
- `src/test/`: fixtures and browser-free tests with stubbed fetch.

Keep code in the owning feature, use strict types (no `any`) and named exports except tool configuration.
Use Tailwind classes with the shadcn theme variables for color; do not add arbitrary palettes or external
fonts/scripts. Recorded Markdown is rendered without raw HTML or external resources.

## Scripts

| Script                   | Purpose                           |
| ------------------------ | --------------------------------- |
| `dev`                    | Vite dev server                   |
| `build`                  | TypeScript and production bundle  |
| `preview`                | Preview the production bundle     |
| `typecheck`              | TypeScript project build check    |
| `lint`                   | oxlint                            |
| `format`, `format:check` | Prettier with Tailwind sorting    |
| `test`                   | Vitest, one run                   |
| `check`                  | Types, lint, formatting and tests |

From the repository root, `make admin` installs locked dependencies if needed, checks and builds the
application, and replaces `sandbox/docker/nginx/admin/` with the production bundle.
The bundle is tracked and included in the sandboxctl zipapp; deployment init, start and upgrade install it
under `docker/nginx/admin/` for the proxy image; `compose.dev.yaml` mounts the committed one into the proxy. Generated assets are replaced, not backed up.
