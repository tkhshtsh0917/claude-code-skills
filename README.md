# claude-code-skills

Skills and agents for [Claude Code](https://code.claude.com/docs), for machine learning, search and recommendation, NLP and backend work: design and code review, paper surveys, offline evaluation, performance analysis, equivalence proofs, and knowledge base upkeep.

They are grouped into bundles that you copy into a project's `.claude/` folder or into `~/.claude/`. The bundles assume nothing beyond Claude Code itself; [claude-code-template](https://github.com/tkhshtsh0917/claude-code-template) is the safe setup they were written to run in.

## Bundles

| Bundle | Adds | Use |
| --- | --- | --- |
| `review` | `/design-review`, the `design-critic` agent, `rules/review.md` | Review a design document or ADR from five perspectives with read-only critics, and the standards that every review follows, the bundled `/code-review` included |
| `ml` | `/ml-review`, the `ml-reviewer` agent, `rules/ml.md` | Review a change for ML and IR correctness: numerics, leakage, metrics, sampling and evaluation claims |
| `research` | `/paper-survey`, the `paper-scout` agent, `rules/research.md` | Survey the literature and verify every reference against arXiv, Crossref, OpenAlex or Semantic Scholar before a note may cite it |
| `evaluation` | `/evaluation-design`, the `evaluation-auditor` agent, `rules/evaluation.md` | Design an offline evaluation before results are seen, have the user lock it, audit it with a read-only agent, compare runs with paired tests and intervals, and measure a model judge against human labels (PPI++) |
| `performance` | `/performance-analysis`, the `performance-analyst` agent, `rules/performance.md` | Find where a command spends its time with timing and profiling scripts, have a read-only analyst rank what to change, and judge a candidate version against an improvement fixed before measuring |
| `proof` | `/equivalence-proof`, `rules/proof.md` | Prove in Lean 4 with Mathlib that two definitions agree (a rewrite and its original, or a paper and its implementation), or find a counterexample; the user approves and locks the claim first, and a bundled script checks the proof offline and rejects `sorry` and nonstandard axioms |
| `knowledge` | `/knowledge-maintenance` | Audit an Obsidian vault with a read-only script and apply only the fixes you approve |

Every skill runs only when you call it (`disable-model-invocation: true`). The agents are read-only: none can edit files or run commands.

## Install

Clone this repository, then run the installer in your own terminal (needs Python 3.9 or later):

```sh
python3 tools/install.py --list
python3 tools/install.py --project ../your-repo review ml            # show what would change
python3 tools/install.py --project ../your-repo review ml --write    # apply it
python3 tools/install.py --user knowledge --write                    # into ~/.claude, for every project
```

- Nothing is overwritten. A file that already exists and differs is kept and reported; nothing is written through a symbolic link. A skill with hooks (`paper-survey`) is installed only when all its files are the bundle's: if one of them is kept or is a link, its `SKILL.md` is left out, so its hook cannot run that file.
- To bring installed bundles up to a newer version of this repository, pull it and run the installer again with `--update` (`--update --write` to apply). The bundles' skills and agents become the new version's: files that differ are replaced, and files a skill no longer ships are removed. Rules are kept, since you trim them; those that differ are listed to compare by hand. Skills and agents a bundle dropped are listed for you to remove. A skill or agent of yours with the same name as a bundle's counts as the bundle's, and nothing is written or removed through a link. In a project it runs only when every file it changes is tracked by git and unchanged, so review the result with `git diff` and commit it; in `~/.claude` it first copies them to a new backup folder beside it (`~/.claude.bundles-backup-<time>-<suffix>`).
- `--project` copies into the repository's `.claude/` and appends the entries a bundle needs to its `.gitignore`. Commit the copied files: your team and cloud sessions then get the same skills.
- `--user` copies into `~/.claude/` (or `CLAUDE_CONFIG_DIR`). `research`, `evaluation`, `performance` and `proof` are for projects only: `research`'s Stop hook and the lock command `evaluation` hands you look for their scripts under the project's `.claude/`, and `performance` keeps its measurements in the project.
- Rules are loaded into every session of the project (or, with `--user`, of every project). Trim `rules/review.md` and `rules/ml.md` to what your project wants; they are a starting point.

Run the installer yourself, not through Claude Code: a sandbox that protects `.claude/skills` and `.claude/agents`, as claude-code-template's does, refuses these writes.

## What a bundle needs

The installer prints this for the bundles you choose; it does not change settings.

- `research` contacts `export.arxiv.org`, `api.crossref.org`, `api.openalex.org` and `api.semanticscholar.org` from a script. Where the Bash sandbox limits hosts, allow these four. With claude-code-template's user settings (`strictAllowlist`), a project's own settings cannot add hosts: put them in your user settings, or in a file outside the repository that you pass with `claude --settings <file>`:

  ```json
  { "sandbox": { "network": { "allowedDomains": ["export.arxiv.org", "api.crossref.org", "api.openalex.org", "api.semanticscholar.org"] } } }
  ```

  It keeps its state in `.paper-survey/` in the project (the installer adds it to `.gitignore` and warns if git would still track it) and writes notes to `docs/papers` or the folder you name.
- `evaluation` compares runs with `ir-measures` and SciPy, and checks a judge with NumPy and SciPy, which its scripts import from the project's environment: `uv add --dev ir-measures scipy` (SciPy brings NumPy). Keep the confirm split's judgements outside the repository, deny Claude reading them as `rules/ml.md` shows, and run the lock and the confirmation in your own terminal; the scripts refuse to inside Claude Code.
- `performance` keeps its timing files and profiles in `.performance/` in the project (added to `.gitignore`; a measurement is never replaced, so delete old ones yourself). Its scripts run on macOS and Linux. `measure.py` runs the command it is given, without a shell: a command guard that reads Bash commands, such as claude-code-template's, sees `measure.py` and not what it starts, so the sandbox is what contains that command. Inside the sandbox on macOS a GPU (Metal) cannot be reached; the skill then hands you the commands to run in your own terminal.
- `proof` needs elan (https://lean-lang.org). Run `python3 -I .claude/skills/equivalence-proof/scripts/lean_store.py create` once in your own terminal: it downloads Mathlib (a few GB) into `~/.cache/claude-proof/mathlib-<revision>/` and makes it read-only, so that projects share one copy and nothing run from a project can change it. Proofs go in `proofs/`; commit its `lean-toolchain`, `lakefile.toml`, `lake-manifest.json` and `.lean` files, and leave `proofs/.lake/` out of git. Claude checks a proof with `lake env lean` inside the sandbox, without network. You approve a claim with `proof_check.py lock` in your own terminal; it refuses to run inside Claude Code.
- `knowledge` expects to run from the root of an Obsidian vault and never reads `.obsidian/`.
- `ml` asks you to keep the test split out of Claude's reach; `rules/ml.md` shows the two settings that enforce it, since a rule alone is only guidance.

## Before you add a skill, read it

A skill or agent changes what Claude may do, so read these files as you would read code, here and from anywhere else.

- `allowed-tools` in a skill pre-approves commands. Here, `paper-survey`, `knowledge-maintenance`, `evaluation-design`, `performance-analysis` and `equivalence-proof` use it, each for its own script and nothing else (`evaluation-design` only for reading a protocol's status, `performance-analysis` only for comparing two timing files, not for the script that runs commands, `equivalence-proof` only for checking a proof and reading a claim's status).
- `hooks` in a skill run outside the sandbox with your access. Here, only `paper-survey` has one: a Stop hook that keeps a session from ending while a note cites a reference its database record does not support. The hook only reads, and never through a link. If its script cannot start, the hook still blocks the stop with a message saying so; a hook that times out (30 s) does not block, and Claude Code limits how many times a Stop hook can keep a session going, so it cannot promise the session never ends unfinished. It guards against mistakes, not against a session set on getting past it: Claude can write the survey's state, so a session that rewrites it gets past the check.
- The scripts use only the Python standard library, except `evaluation`'s run comparison and judge check, which also need `ir-measures`, SciPy and NumPy.
- A folder with `.claude-plugin/plugin.json` under `.claude/skills/` is loaded as a plugin, with hooks and servers of its own. No bundle here contains one, and the checks fail if one appears.

## Layout

```
bundles/<name>/
  bundle.json     what the bundle is, where it may go, and what it needs
  skills/         copied to .claude/skills/
  agents/         copied to .claude/agents/
  rules/          copied to .claude/rules/
tools/            the installer and the checks
tests/            tests of the tools and of the bundles' scripts
```

`bundle.json` takes `description`, `scopes` (`project`, `user` or both) and the optional lists `gitignore`, `hosts`, `python` and `retired` (skills, agents or rules an earlier version shipped, as paths under `.claude/`).

## Maintaining this repository

`mise trust && mise install && mise run setup` installs the pinned tools and the git hook. `mise run check` runs everything CI runs: a secret scan of the history, a check that no tracked file is a personal settings file, token or key, formatting, lint, the bundles' manifests, the front matter of every skill, agent and rule, types, and the tests on Python 3.9 and the default `python3`.

## License

[MIT No Attribution](LICENSE): copy, change and relicense any part without keeping the notice.
