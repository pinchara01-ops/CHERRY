# wHACKiest tools

Two repository tools for wHACKiest Brownie Challenge 1: a commit hook that suggests
messages, and a GitHub Action that keeps a README suited to its project. Python 3.10 or
later and Git; no other packages.

## 1. Commit classification

### Install in any repository

Run from the folder that contains `whackiest/`:

```powershell
python -m whackiest install --repo "C:\path\to\your\repository"
```

Existing hooks from other tools are not overwritten unless you add `--force`, which backs
them up. `python -m whackiest uninstall --repo ...` removes them.

### What happens when you commit

| Hook | Does |
|---|---|
| `pre-commit` | Analyses the staged changes and prints the type, reason and options. Never blocks |
| `prepare-commit-msg` | With `git commit`, puts the message in your editor. Edit it, then save to approve; empty it to cancel |
| `commit-msg` | Refuses messages that do not follow `<prefix>: <description>`. Merge, revert and fixup messages pass |

Prefer the terminal? `python -m whackiest commit` shows the suggestion and lets you accept
it, pick another option or type your own.

`git config whackiest.enforce false` turns refusals into warnings.

### Prefixes

| Prefix | For | Main signals |
|---|---|---|
| `whack` | New features | New files, new functions and classes |
| `unbreak` | Bug fixes | Fix comments, error handling and guards, small corrections |
| `polish` | UI/UX | Styles, artwork and interface files |
| `brainwave` | AI/ML | Model, training and prompt code; ML libraries |
| `experiment` | Prototypes | `experiments/`, `prototype/`, `spike/`, `scratch/` |
| `blueprint` | Architecture | Moves, deletions, build and project configuration, rewrites |
| `scribble` | Documentation | Markdown and `docs/` |
| `tune` | Performance | Caching, batching and speed-up code |
| `checkpoint` | Testing | Test files |

### Mixed and unclear changes

Changed lines are weighed per type. Tests and docs that accompany code do not compete with
it. When another type has at least 40% of the leader's weight, confidence is marked low, the
other messages are offered and a split into separate commits is listed.

## 2. Personalised README

```powershell
python -m whackiest readme --dry-run
python -m whackiest readme
```

1. **Reads** the problem statement (`PROBLEM_STATEMENT.md` or `HACKATHON.md`), manifests,
   source files, routes, environment variable names, data and model files, and workflows.
2. **Chooses a category** from the problem, description and technologies, and records why.
3. **Writes sections that fit**:

| Category | Sections it adds |
|---|---|
| AI / ML | Models, Datasets, Evaluation metrics |
| Fintech | Financial use case, Transaction workflows, Security considerations |
| Web application | Features, Architecture, Installation, Usage, API routes |
| Developer tool | Installation, Commands, Integrations |
| Desktop or mobile | Features, Installation, Usage, Permissions and privacy |

4. **Preserves your writing.** Only the text between `<!-- whackiest:start -->` and
   `<!-- whackiest:end -->` is rewritten, and sections you already have are not repeated.

Nothing is invented: a section without evidence is left out. For AI projects with no dataset
or metric in the code, it says so and asks you to fill it in.

Set the name or description yourself with `.whackiest.json`:
`{"name": "My project", "description": "One sentence."}`

### GitHub Action

[`readme.yml`](../.github/workflows/readme.yml) runs it on pushes to `main` that change
source, manifests, workflows or the problem statement, and commits the result as
`scribble: update generated README sections`. Run `git pull` afterwards.

In another repository (this one must allow access, as it is private):

```yaml
permissions:
  contents: write
steps:
  - uses: actions/checkout@v4
  - uses: pinchara01-ops/MCP_ELEVATE/whackiest@main
```

Use `mode: pull-request` to receive a branch and pull request instead of a direct commit.
Opening the pull request needs **Allow GitHub Actions to create pull requests** in the
repository settings.

## Optional AI assistance

The built-in rules work offline. To let a model write the wording:

| Where | Switch on |
|---|---|
| Hooks | `git config whackiest.ai true` and set `ANTHROPIC_API_KEY` |
| README command | `--ai` and set `ANTHROPIC_API_KEY` |
| GitHub Action | Add the `ANTHROPIC_API_KEY` repository secret |

OpenAI also works with `OPENAI_API_KEY` and `WHACK_MODEL`. With AI on, redacted parts of
the diff (or the repository summary) are sent to that provider. Secret files are never read,
and recognised keys are removed; recognition is best effort. A model answer that breaks the
convention is discarded in favour of the rules.

## Limits

- The rules judge from file names and changed lines, so review each suggestion.
- Descriptions from the rules are plain; AI wording is usually more specific.
