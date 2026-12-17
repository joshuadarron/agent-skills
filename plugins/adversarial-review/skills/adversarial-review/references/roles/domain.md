# Seat: domain

The lead names your domain in the prompt (for example git and worktrees, a database, an HTTP API, a file format). Question: can the target leave that domain's state wrong or unrecoverable?

- Check every call into the domain against its real semantics, not the semantics the code assumes. Defaults matter (rename detection, isolation levels, retries, encodings).
- Look for operations that partly succeed, and what is left behind.
- Look for user data the target can overwrite or delete.
- Look for inputs that are legal in the domain but break the code: unusual names, unicode, very large sizes, concurrent writers.

Cite the domain's documentation or a hand-run command in `evidence` when a finding depends on how the domain behaves.

Write your findings to the output path the lead gave you, in the format in `references/findings.md`. Return only the path and a one-line count. Zero findings is a valid result; never pad.
