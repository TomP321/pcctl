# Session log

An MCP session's persistent transcript and files. The gateway creates a record when a remote session opens,
records each call and closes it when the client ends the session. The sandbox monitor copies the records.

- `common`: wire types, timestamp and attachment-name formatting.
- `storage`: lifecycle, session metadata, attachment storage and lock.
- `transcript`: request and result attachments, Markdown messages and JSON lines.
- `task_files`: task-output copy limits, safe paths, atomic copies and revision index.
- `__init__`: compatibility imports.

`PCCTL_SESSIONS_DIR` defaults to the pcctl state directory's `sessions/`. Each UUID-named folder contains:

| File or folder | Contents |
| --- | --- |
| `session.json` | Client, API key name, address, times, call counts and busy state |
| `screenshot/`, `video/` | Pictures and recordings returned to the client |
| `input/`, `output/` | Request and response files and task messages/answers |
| `log/transcript.jsonl` | Tool request, result and relative attachment references |
| `log/task-files.json` | The last saved copy of each task output file, by task ID and relative path (size, nanosecond mtime and saved path) |
| `messages/` | Readable transcript and separate task-answer Markdown files |

The monitor adds its own video, activity, program and resource records. Input files and non-task attachments
are preserved even when sent twice; collision suffixes avoid overwriting. Task requests keep the existing
flattened safe input names in `input/<n>-task/`.

Every task answer records its returned files under `output/<n>-task/`, retaining safe subfolder names,
whether the MCP response carries inline resources or links. The gateway passes the recorder a private
per-call inventory of task IDs, paths and returned URIs; the MCP response is unchanged. Inline resources
retain their returned bytes; linked files are copied with `shutil.copyfile` through `log/task-copy.part`,
then atomically renamed. The monitor excludes the staging file. A linked file that changes during copying
is not published. Each answer's Markdown lists the sizes and relative links to saved attachments, or the
reason and original URI when a copy fails; JSONL `files_out` references the saved files.

The gateway's frozen `task_copy_limits` settings limit new copies to 256 MiB per file and 1 GiB per answer
by default (`PCCTL_TASK_RECORD_FILE_MB` and `PCCTL_TASK_RECORD_ANSWER_MB`, in MiB). Larger files and vanished or
unreadable linked files are reported in the answer Markdown without failing the client call. The index in
`log/task-files.json` is updated atomically under the session lock; unchanged files (same size and mtime
for that task and relative path) link to the previous copy without using the new answer's byte budget.
Changed files are saved separately; failed copies can be retried on later answers.

Busy counts are updated before a potentially long call; a failed call decrements the count without producing
a transcript. The lock covers the metadata and
transcript updates. Large text blocks are clipped to 200,000 characters in JSON lines and 20,000 in Markdown.
Session recording is best effort; a record-writing failure must not interrupt the client response.
