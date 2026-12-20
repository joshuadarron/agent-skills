---
name: research-team
description: Run deep research with a lead agent and subagents that each have one specific job, namely scoped parallel researchers, a skeptic that hunts for disconfirming evidence, and an independent verifier that checks every load-bearing claim against its source, then a single-threaded synthesis with citations. Use when asked for deep research, a research team, a literature or market review, a landscape scan, or any question that needs many sources checked.
compatibility: "The full team needs a host that can spawn subagents and a web search or page-fetch tool. Without them it runs as labeled sequential analysis on supplied sources."
metadata:
  team-requires: "subagents,web-search"
  fallback: "sequential-labeled"
---

# Research Team

A lead agent plans and owns the answer. Subagents only read and report; they never write the final output. The design borrows from multi-agent research systems (orchestrator and parallel workers), systematic reviews (a protocol written first, independent double checks), intelligence analysis (competing hypotheses, red teams), and magazine fact-checking (every claim traced to its source).

## Roles

| Role | Job | Sees | Model |
| --- | --- | --- | --- |
| Lead (you) | Scope, plan, delegate, decide when done, write the answer | Everything | Strongest |
| Researchers (1 to 10) | Answer one sub-question each, with sources | The brief and their own task | Mid tier |
| Skeptic | Find disconfirming evidence and competing explanations | The brief and the findings only | Strong, different from the lead if possible |
| Verifier | Check each load-bearing claim against its cited source | The draft and the source list only | Strong |

Writes stay single-threaded: only the lead writes the final answer. Subagents return findings, not prose for the report.

## Step 1: Scope

Restate the question as a research brief and confirm anything that would change the work: the decision it feeds, the audience, time window, geography, depth, and what is out of scope. Ask at most one round of questions. If the user doesn't answer, take the most reasonable reading and say which you took.

## Step 2: Write the protocol before searching

Make a folder for this run, `research/<date>-<short-slug>/`, and keep every file of the run inside it. Never write into another run's folder; to build on an earlier run, name its folder and read from it.

Save `protocol.md` in the run folder before any search, so the plan survives a long run and the criteria can't drift to fit the results:

- The brief and the decision it feeds
- Sub-questions, drawn from distinct perspectives (who would ask about this topic, and what would each want to know)
- Inclusion rules: what counts as a source for this question, and the source hierarchy (primary documents, official data, peer-reviewed work, named experts, then reputable press; content farms and SEO listicles never carry a claim)
- Hypotheses on the table, including at least one you expect to be wrong
- Budget and stop condition

## Step 3: Scale effort to the question

| Question | Researchers | Tool calls each |
| --- | --- | --- |
| One fact | None; the lead answers with 1 to 3 searches, skips the protocol and Steps 4 to 6, and still runs Step 8 on the answer | 1 to 3 |
| A comparison of a few named things | 2 to 4, one per thing | 10 to 15 |
| Broad or open-ended | 5 to 10, one per sub-question | 10 to 20 |

Never spawn more researchers than there are distinct sub-questions. Overinvesting in simple questions is the most common failure.

## Step 4: Delegate with full task specs

Launch researchers in parallel. Each task spec has all of these, because a vague task produces duplicate work:

- **Objective:** the one sub-question, and why it matters to the brief
- **Boundaries:** what the other researchers cover, so it stays out of their lane
- **Sources:** where to look first and what to avoid
- **Method:** start with short broad queries, see what exists, then narrow. Run independent searches in parallel. Open the page before using any number from it; a snippet is not a source.
- **Output:** write to `findings/<name>.md` in the run folder and return only a short summary plus the file path. If it cannot write files, it returns the table in its reply and you save it. The file is a claims table: claim, source (title and URL), where in the source, source grade (primary, secondary, weak), and confidence. End with gaps and contradictions found.
- **Budget:** a tool-call cap and an instruction to stop and report if the source does not exist, instead of searching forever

## Step 5: Review the batch

Read the findings files. A researcher that returned nothing or no file is a named gap: rerun it once in the next batch, or carry it to the answer as a gap. Decide: enough, or a second batch for the gaps. There is at most one second batch, and it targets named gaps only. Update `protocol.md` with what changed and why.

## Step 6: Skeptic pass

Start a fresh agent with only the brief and the findings files (none of your reasoning). Its job:

- List the key assumptions the findings rest on and which are weakest
- Build a competing-hypotheses table: each plausible explanation as a column, each important piece of evidence as a row, marked consistent, inconsistent, or neutral. Set aside rows that fit every hypothesis the same way; they cannot tell them apart. On the rows left, the best-supported hypothesis is the one with the least inconsistent evidence. A hypothesis that is neutral on every remaining row predicts nothing and cannot win. If the remaining rows do not separate the leaders, say the question is open and name the evidence that would settle it.
- Search for the strongest evidence against the leading conclusion, with sources
- Flag single-source claims and claims that trace back to one original source repeated by others

## Step 7: Draft

The lead writes the answer alone, from the findings and the skeptic's report. Lead with the answer. Mark each claim's confidence. Keep disagreements visible rather than averaging them away.

## Step 8: Verify

Start a fresh verifier with only the draft and the source list. For every load-bearing claim (numbers, dates, names, quotes, causal claims), it opens the cited source, quotes the passage that supports or contradicts it, and marks the claim verified, wrong (with the correction), or unsupported. For the few figures the conclusion depends on, run two verifiers independently and settle disagreements yourself. Fix the draft and drop what can't be supported. Any claim you add or change while fixing goes back through the verifier before delivery.

## Step 9: Deliver

- The answer first, in one or two sentences
- Findings, each with its confidence and sources
- What the skeptic found and how it changed the answer
- Open questions and what would resolve them
- Method note: researchers used, sources opened, claims verified, claims dropped, and any step that was skipped or ran without a clean context
- Sources list

Offer the full findings files and protocol as a doc.

## Without subagents

If no agent-spawning tool is available, say so in one line and run the roles as separate passes in order. Write each role's output to its file, and start the skeptic and verifier passes by rereading only the files they are allowed to see. Those passes share your context, so they are not clean-context checks: start the method note with "Sequential analysis: one agent played every role."

## Without web access

If no search or page-fetch tool is available, say so before the answer. Work only from sources the user supplied, and mark every other claim "assumption, not sourced". Sourced facts and assumptions never share a sentence.

## Rules

- Every claim in the answer traces to a source that was opened. No claims from memory presented as sourced.
- Report contradictions between sources rather than picking one silently.
- Cost scales with agents: a full team uses many times the tokens of a chat, so use it for questions worth that.
- No em-dashes.
