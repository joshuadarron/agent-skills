---
name: roundtable
description: Convene a committee of persona agents (seven standing seats plus guest seats picked per question, one subagent per seat, on mixed models) that each research independently, write memos, cross-examine each other, vote on a ballot, get a cold read, and are synthesized by a chair who reports who said what and why. Use when asked for a roundtable, committee, council, panel of experts, or board to debate a decision, strategy, plan, or document.
compatibility: "The committee needs a host that can spawn subagents, and a web search tool for the seats' research. Without them it runs as labeled sequential analysis."
metadata:
  committee-requires: "subagents,web-search"
  fallback: "sequential-labeled"
---

# Roundtable

A committee of persona agents that debates a hard question and reports who said what and why. Modeled on Napoleon Hill's council of wise figures, run as independent agents so the seats don't anchor on each other.

## Shape

- Seven standing seats plus two guest seats chosen for this question: nine voices without nine fixed ones.
- One agent per seat. Never let one agent voice several seats; that is where bias creeps in.
- You are the chair. You build the fact base, frame the question, run the rounds, and write the report. You do not vote.
- A cold reader on the cheapest model reads only the final recommendation. It does not vote.
- Seats start fresh for every new question so an earlier committee's conclusions don't anchor them.

## Step 1: Build the fact base

Before seating anyone, gather what the committee needs from memory, connected apps (Notion, Drive, Slack, GitHub), attached files, and the conversation. Make a folder for this run, `committee/<date>-<short-slug>/`, and write every file of the run inside it; the paths below are relative to it. Never write into another run's folder. Write `brief.md` with facts only and mark what is unknown. Seats get no other company-specific evidence, so anything left out of the brief does not exist for them.

Then write `question.md`:

- The question in one or two sentences.
- Any directions or proposals on the table, each written as a statement of where its author thinks the value is, not a pitch. Withhold authorship so ideas are judged on their merits.
- "What the committee must decide": 2 to 4 numbered decisions.

## Step 2: Seat the committee

Pick seats by expertise, one distinct discipline per seat. Check the roster before running:

- No two seats share a main value. If two would agree on most things, cut one or move it to the guest bench.
- The roster covers the question's own words. A go-to-market question needs a GTM seat. A product question needs a seat that speaks for the customer.
- Not everyone is the same shape of person. Seven founders and investors all pull toward "focus and cut".
- Guests are chosen for this question (a rewrite question seats an engineer).

If the user names the seats, use them, then say in one line which gaps you see and offer a swap. Never change their roster silently.

Default standing roster for business and strategy questions:

| Seat | Person | Lens |
| --- | --- | --- |
| Product | Steve Jobs | Start from the experience, ruthless focus, one clear sentence of what it is |
| Customer | Clayton Christensen | Jobs to be done, disruption, nonconsumption as the first market |
| GTM and positioning | Geoffrey Moore | Beachhead segment, the whole product, positioning statement |
| Finance and moat | Warren Buffett | Unit economics, pricing power, moats, where a toll can be charged |
| AI science | Geoffrey Hinton | What models absorb versus what lasts, control of self-modifying systems |
| Agents | Michael Wooldridge | Specification, verification, the gap between agent hype and what works |
| AI industry | Dario Amodei | Enterprise trust, evals before claims, auditability as a commercial asset |

Guest bench: Linus Torvalds (open source, rewrites, maintainability), Andy Grove (execution, strategic inflection points), Sam Altman (early-stage growth), Elon Musk (business from first principles), John D. Rockefeller (operations), Leonardo da Vinci (art and engineering).

For other domains (a resume, a talk, a technical design, a hire), build a domain roster the same way. A resume review might seat an ATS screening lead, a hiring manager, a bar raiser, and a recruiter.

Show the roster as a table (seat, person, why this person, model) and wait for a go-ahead before launching, unless the user said to just run it. A full committee is nine agents over two rounds.

## Step 3: Assign models

Don't put every seat on the same model. Using the models available in the session:

- Split the pairs most likely to agree onto different models.
- Put the strongest models on the seats where the evidence is thinnest (inferring a customer from little data, judging verification).
- The cheapest model is the cold reader only.

With fewer than three models, seats share models and the cold reader runs on the cheapest one available: mark this in the roster table and flag the correlation in the report.

Same-family models only partly break correlation. Independent research (Step 4) separates the views more than model choice does.

## Step 4: Round 1, independent memos

Write `round1_instructions.md` for all seats. Launch every seat as its own subagent, in parallel, with a short seat prompt: the seat, the person, the person's publicly documented lens in 3 to 6 specifics, the core question for this seat, and its filename.

Shared rules for every seat:

- The seat reasons through the person's publicly documented thinking. It is a simulated lens, not the real person. No invented quotes, and never claim the person said anything about this company. Write in first person as "the <Name> seat".
- Read only `brief.md` and `question.md`. Don't invent numbers. Flag every assumption.
- Push your own discipline hard. Don't try to be balanced across disciplines; other seats cover those.
- Run 2 to 4 web searches on facts that matter to your discipline for this question, and cite each finding in one line with its source. If nothing useful turns up, say so.
- No em-dashes.

The memo is 450 to 650 words with these sections (adapt 2 to 4 to the question, keep 1, 5 and 6):

1. Evidence I gathered (3 to 5 one-line findings with sources)
2. Each direction on the table through my lens: strongest point, weakest point
3. My verdict on each decision the committee must make, and what evidence would reverse it
4. The smallest concrete version I would back: for whom, what it is, how it is delivered, how it is priced
5. The question nobody has answered yet that worries me most
6. What I expect the other seats to get wrong

Each seat writes to `round1/<filename>.md` and returns the full text. If a seat fails or returns nothing, rerun it once. If it fails again, continue without it and name the missing seat in the report.

## Step 5: Chair's notes

Read every memo. Write a short note that lists what all seats agree on, then the real disagreements as lettered items (a), (b), (c). Skip what is settled.

Then write the ballot: for each decision the committee must make, 3 or 4 options drawn from the disagreements, always including "neither" or "something else". Every seat votes on this same ballot.

## Step 6: Round 2, cross-examination and ballot

Continue each seat's own agent (send it a message rather than starting a new one), so it keeps its round 1 reasoning. If a seat's agent can't be continued, start a new one with its seat prompt and its own round 1 memo, and note it in the report. Write `round2_instructions.md`: read all round 1 memos, stay in your seat, same rules, and up to 2 more searches only to check a specific claim by another seat.

The round 2 memo is 350 to 500 words. When a seat agrees or disagrees with another, it names that seat and says why.

1. The seat I most disagree with, and why
2. The seat that changed my mind, on what, and why (or "none", with a reason)
3. My position on each lettered disagreement
4. The single test I would run in the next 30 days
5. Ballot: for each decision on the chair's ballot, pick exactly one of its options, written as given. End with the seat's confidence, as a percentage, that the recommended path reaches a stated outcome.

Check that every seat saw every memo whole. A truncated memo is a flaw to report.

## Step 7: Cold read

Write the recommendation in under 200 words of plain language to `recommendation.md`. Give it to the cold reader with the persona of the person it must land with (the buyer, the hiring manager, the audience) and access to that file only. Ask, in under 200 words:

1. In one sentence, what is being offered or said?
2. Which terms or steps are unclear?
3. What is the first question you would ask?
4. What would make you say no?

## Step 8: Chair's report

In the reply, or in a doc if the user asks:

- Lead with the verdict in one or two sentences.
- Ballot table: question, result with counts, who dissented and why. Count only votes for an option on the chair's ballot; list missing seats and invalid votes separately.
- Who said what: for each direction or proposal, the named seats and their reasons. Name the argument that moved the most seats.
- If the user points to an earlier run's folder on the same question, what changed from it.
- The 30-day test: merge the seats' tests into one numbered plan, crediting the seats.
- How the setup performed: where seats genuinely disagreed, how many named a seat that changed their mind, the cold read result, and flaws (truncated memos, seats that broke a rule, market figures nobody verified, which are leads, not facts).
- Offer the full round 1 and round 2 memos as a doc.

## Without subagents

If no agent-spawning tool is available, say so in one line. Run each seat as a separate pass in sequence with only the brief and question in view. Start the report with "Sequential analysis: one agent wrote every seat, so the views are correlated."

## Without web access

If no search tool is available, say so in the report's first lines. Seats skip their searches, cite only the brief and the user, and mark everything else as an assumption, not a sourced fact.

## Rules

- Facts come from the brief, the user, or the seats' cited research. The chair adds no new claims.
- Report attributions faithfully. Never merge two seats' arguments into one.
- No em-dashes anywhere.
