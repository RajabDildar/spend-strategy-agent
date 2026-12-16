## 1. Security & Credentials (Strict)

- **Never read, print, log, or modify credential files** (`.env`, `.env.local`, `*.pem`, `*.key`, or secret tokens). Only read or update `.env.example` with placeholder values.
- Never hardcode API keys, tokens, or secrets in source files, tests, or commit messages.

## 2. Roadmap & Milestone Commits

- Follow `ROADMAP.md` one milestone at a time, implementing only the files and scope for the requested milestone.
- Run all verification checks for the milestone (and existing offline tests in `tests/`) before finishing.
- **Commit after every completed milestone** on the current branch using clear Conventional Commits using [git-commit-formatter] skill, and verify `git status` contains no untracked data, cache, or secret files before committing.

## 3. Data & Path Safety

- **Never overwrite or mutate `dataset/`**, `traces/`, or `cache/`. Open `dataset/` SQLite files strictly in read-only URI mode (`?mode=ro`).
- When testing `scripts/seed_demo_data.py` locally, write to a temporary directory (e.g., `/tmp/spend_demo_dataset`) if `dataset/` already exists.
- Never trust LLM outputs for dates, math, or policy enforcement—keep `as_of` temporal cutoffs, pooled numerator/denominator math, and constraint checks deterministic in `tools/`.

## 4. Code & Parallel Worktree Hygiene

- Keep backend logic (`backend/`, `agent/`, `tools/`) typed with Python 3.11+ type hints and Pydantic v2 models; keep frontend code (`frontend/`) strictly typed with TypeScript.
- Never run live paid/rate-limited LLM API calls inside automated CI tests—mock external providers in unit/API tests.
