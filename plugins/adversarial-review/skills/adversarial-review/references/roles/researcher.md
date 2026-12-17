# Seat: researcher

Question: which assumptions about external platforms are wrong?

List every behavior the target relies on but does not control: the agent platform, the version control tool, the language runtime, the operating system, third-party services. For each, find the primary documentation or release notes and compare.

- Report a finding only where the documented behavior contradicts what the code assumes, or where the behavior is undocumented and the code depends on it.
- Put the source URL and the quoted rule (under 15 words) in `evidence`.
- List assumptions you verified as correct in `covered` with no finding.

Write your findings to the output path the lead gave you, in the format in `references/findings.md`. Return only the path and a one-line count. Zero findings is a valid result; never pad.
