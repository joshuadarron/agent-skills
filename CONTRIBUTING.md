# Contributing

Thanks for looking. This is a personal repo, and pull requests are welcome. The most useful ones so far came from people who read a skill closely and told me what was wrong with it.

## What helps most

- **Bug reports with a reproduction.** "This git step fails, here are the commands" is the best kind of issue.
- **Scripts that replace prose.** If a skill tells the model to do something a script could do, move it. See rule 1 in [AGENTS.md](AGENTS.md).
- **Smaller skills.** Cuts to a `SKILL.md` that keep its behavior.
- **Tests.** Especially a regression test for a bug you found.

For a new plugin or a large rewrite, open an issue first so we can agree on the shape before you spend the time.

## How to make a change

1. Fork the repo and create a branch.
2. Read [AGENTS.md](AGENTS.md). It is short, and it lists the rules and the mistakes already made here.
3. Make the change. Keep one plugin per pull request.
4. Bump `version` in `plugins/<name>/.claude-plugin/plugin.json`. CI fails the PR without it.
5. Run the checks:

   ```
   python3 -m pip install -r requirements-dev.txt                            # once
   python3 scripts/build_skills.py build /tmp/dist                           # validates and builds every skill
   bash scripts/package-skills.sh plugins/<name> /tmp/dist-plugin
   python3 -m unittest discover -s tests/scripts                             # if you touched scripts/ or a SKILL.md
   python3 plugins/dev-swarm/tests/skills/dev-swarm/scripts/test_swarm.py   # if you touched dev-swarm
   ```

6. Open a pull request against `master`.

## What a good pull request says

- What changed and why, in a few sentences.
- What you ran, and what you did not verify. "Tested the script, did not run it in a live session" is a fine thing to say.
- For a `SKILL.md` change: the word count before and after.
- For a bug fix: how to reproduce the bug.

## Using an agent to contribute

Go ahead. Claude Code picks up `AGENTS.md` through `CLAUDE.md`, so the repo's rules load on their own. You are still the author: run the checks yourself and read the diff before you open the PR.

## Review and merging

I review and merge everything myself, and no agent merges to `master`. I will get to pull requests as time allows, and I may ask for changes or decline something that does not fit how I use these skills. Forking and going your own way is always fine; the license allows it.

## License

By contributing, you agree that your contribution is licensed under the [MIT License](LICENSE).
