---
name: opinion-essay
description: Plan, draft and review an opinion essay (a thought-leadership post, a take on a trend, a contrarian argument) for developers, engineering leaders and technical buyers, published under a named person or on the company blog. Use when asked to write an opinion piece, a thought-leadership post, a take, an essay arguing a position, or to review one before it ships.
---

# Opinion Essay

Write an essay that argues one claim a reasonable engineer could disagree with, backed by our own work, fair to the other side, and plain enough to read aloud. The rules below come from a review of widely read tech essays (Paul Graham, Sean Goedecke, Dan Luu, Charity Majors, Andrej Karpathy, Simon Willison, Nikita Prokopov), writing guidance (Orwell, Paul Graham, The OpEd Project, university writing centers, the Toulmin model), Hacker News guidelines, and Wikipedia's guide to signs of AI writing.

## Hard rules and judgment calls

The evidence behind these rules is uneven, so they come in two tiers.

| Hard rules (every essay) | Judgment calls (decide per essay, say which way you went) |
| --- | --- |
| One disputable claim, stated in the title or by the second paragraph | How contrarian to be |
| Every factual or causal claim has visible support | Whether to mention the product, and where |
| The argument still stands with the product name deleted | Byline: a named person or the company |
| The strongest opposing view appears, attributed and fairly stated | Length and headings |
| No attack on a named company or person | Whether to end with any call to action |
| No hype words, no stock phrases, plain words | Title wording beyond "honest and specific" |
| Never solicit votes, comments or shares | |

## Inputs

Ask once for anything missing that changes the essay:

- The topic, or the position the author already holds
- The author (who will sign it) and what they have actually done that bears on it
- The audience (developers, engineering leaders, technical buyers) and the channel (blog, Hacker News, LinkedIn, newsletter)
- How the topic relates to our product, if at all

If the author has no first-hand work behind the position, say so and suggest a different format (an explainer or a build write-up) or a different author. An opinion essay without real work behind it is the weakest version of this format.

## Step 1: Find the claim

Write the thesis as one sentence. Then test it:

- **Disputable:** would a reasonable, informed engineer disagree? If nobody would, it is an observation, not a thesis.
- **True as stated:** is it as strong as it can be while still true? Keep only the qualifiers that make it true; drop blanket hedges.
- **New:** does it tell the reader something they could not get from the obvious sources?
- **Ours:** does it come from something we built, ran, measured or broke?

If the claim fails any test, revise it before outlining. It is fine to discover the claim while drafting, but the published essay must state it plainly.

## Step 2: Gather the support

List every point the essay will make. For each, record its support: our own measurement, a named incident from our work, a code or config example, a linked source, or a named example from elsewhere. Anything with no support gets cut, narrowed to the author's own experience, or sourced.

## Step 3: Map the other side

Find the strongest version of the opposing view and who actually holds it (a linked post, talk or named person). Write down what that side gets right. The essay will concede that point.

## Step 4: Outline

Default skeleton, to adapt rather than obey:

1. **Title:** the claim itself, or a specific, honest label for it. No superlatives, no gratuitous numbers, no bait.
2. **Opening:** a concrete moment from our work or the claim stated outright. The thesis lands by the second paragraph.
3. **Reasons:** two to four, each led by its point and backed by its support from Step 2.
4. **The other side:** the strongest objection in its own short paragraph, what it gets right, and why the claim still holds.
5. **So what:** what the reader should do or watch for if the claim is true.
6. **Ending:** land on a practical takeaway. A soft pointer to the product is allowed only if it passes the product test in Step 6.

Length follows the argument. Widely read essays in the review ran from a few hundred words to several thousand, with a median around 1,500 to 2,000. Use headings past about 1,200 words.

## Step 5: Draft

- First person, in the author's voice, as if explaining to a smart colleague.
- Plain, short words. Active voice. Technical terms only where the audience uses them.
- Concrete over abstract: numbers, names, commands, dates.
- Write a fast rough draft, then rewrite. Read it aloud before review.

## Step 6: Review

Run every check and report each result.

**Claim**
- [ ] The thesis can be quoted as one sentence someone could disagree with.
- [ ] The headline's boldest implied claim is the same claim the body defends. If the body only defends a safer version, either defend the bold one or retitle to the safe one.

**Support**
- [ ] Every factual or causal claim is marked with its support. No "studies show", "experts say" or "many believe" without a link or a name.
- [ ] No universal words (always, never, everyone, dead) unless literally true.

**Fairness**
- [ ] Every opposing view is attributed to a real person or source, and its best advocate would recognise the description.
- [ ] The essay concedes at least one point the other side gets right.
- [ ] No named company or person is attacked. Disagree with ideas and practices, not people.

**Product**
- [ ] Delete the product name everywhere. The argument still stands and still interests a reader who will never buy.
- [ ] If the product appears, it appears late, as one example, with its trade-offs stated, and the author's interest is clear from the byline or a line of disclosure.

**Language**
- [ ] Every praising adjective or verb (seamless, powerful, revolutionary, unlock, empower, game-changing) either points at something checkable or is cut.
- [ ] Orwell pass: no stock metaphors, no long word where a short one works, nothing cuttable left, active voice where the actor is known, no needless jargon.
- [ ] Machine-prose pass. Clusters of these patterns make writing read as machine-generated, so rewrite each as a plain statement with a concrete fact, or cut it:
  - "not X, it's Y" and "not just X, but Y" constructions
  - reflexive groups of three
  - "delve", "tapestry", "testament", "pivotal", "underscores", "stands as", "serves as"
  - sentences ending in an "-ing" clause that asserts importance ("highlighting its significance")
  - vague attributions
  - "despite these challenges" or "the future looks bright" closers
  - Title Case headings, bold sprinkled through sentences, emoji

  Single hits are weak signals. Use this as an editing pass, never as an accusation.
- [ ] No em-dashes.

## Step 7: Risk check

- Would the author be comfortable if a critic quoted the title back at them?
- Does the essay make legal, security or financial claims about another company? If so, route it to the owner of that risk before publishing.
- Is the stance one the company is willing to hold publicly for a year? A sharp take can win readers who agree and lose those who do not; decide that on purpose.

## Step 8: Publish and respond

- Post with the original, accurate title. On Hacker News, never ask anyone to upvote, comment or submit it, and do not seed the thread.
- The author answers comments personally, starting with the strongest criticism, and concedes valid points in public.
- Draft short replies to the three most likely objections before posting.

## Output

Return:

1. The thesis sentence and the support list
2. The outline
3. The draft
4. The review report: each checklist item marked pass or fix, with the fixes made, and the judgment calls taken and why

## What the evidence does and does not show

- **Well supported:** plain language, cutting words, concrete first-hand evidence, a clearly stated claim, a fair concession paragraph, and Hacker News norms on titles and promotion.
- **Thin:** that contrarian takes drive reach (mostly one writer's own account), that a named author raises credibility (expert opinion plus a survey sponsored by LinkedIn), and that calls to action hurt (no direct test).
- **Not found:** reliable evidence on length, timing, or LinkedIn and X tactics. The skill gives no rules for these.
- **Counterweight:** a founder's sharp public attack on a competitor can backfire badly, with lawsuits and staff departures in one well-documented case. That case is why this skill bans attacks on named companies and makes contrarianism a judgment call.
