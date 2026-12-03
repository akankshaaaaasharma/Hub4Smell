HEAD
# Hub4Smell Agentic Data Discovery Prototype

Monthly pipeline: search papers -> screen -> read full text -> classify data access -> route ->
find author email -> draft email -> (approve) send -> read reply -> stage records. Everything is logged.

## One-time setup (VS Code)
1. Unzip this folder. In VS Code: File > Open Folder > choose `hub4smell`.
2. Open a terminal: Terminal > New Terminal.
3. Create the environment:
   - Windows: `python -m venv .venv` then `.venv\Scripts\activate`
   - Mac: `python3 -m venv .venv` then `source .venv/bin/activate`
4. `pip install -r requirements.txt`
5. Copy `.env.example` to `.env`, then paste your `ANTHROPIC_API_KEY` (and optionally `NCBI_API_KEY`).
6. Open `config.yaml` and fill in: keywords (ask the client), `openalex_mailto`, and the `sender` block.
7. Put YOUR OWN email in `sending.test_recipient` so no real author is ever emailed while testing.
8. `python -m src.db` creates the database. `python -m pytest` should pass.

## Run it
- `python -m src.discovery --dry-run`      print the queries without searching
- `python -m src.pipeline run --limit 5`   full run, max 5 papers per step (start here; it limits cost)
- `python -m src.pipeline status`          counts by status
- `python -m src.pipeline approve`         read each drafted email, y/n to send
- `python -m src.pipeline paste-reply 3`   paste an author reply for email id 3
- `python -m src.pipeline export`          write data/staged_records.csv
- `python -m src.evaluate --split dev`     score against gold/gold.csv

Output for the client: `data/staged_records.csv`. Full history: table `audit_log` in `data/hub4smell.db`
(open with the "SQLite Viewer" VS Code extension).

## Gold set
Fill `gold/gold.csv` (30-50 papers, two labelers, `split` = dev or test). access_type must be one of:
public_repository | in_paper | on_request | restricted | not_stated.
Tune prompts in `src/prompts.py` using dev only, bump `prompt_version`, and run test at milestones.

## Monthly schedule
Run `python -m src.pipeline run` once a month.
- Mac/Linux cron: `0 8 1 * * cd /path/to/hub4smell && .venv/bin/python -m src.pipeline run`
- Windows: Task Scheduler > Create Task > Monthly trigger > action runs `.venv\Scripts\python.exe -m src.pipeline run`
  with "Start in" set to the project folder.
Keep `sending_mode: approve_then_send`; the run stops at drafts and you approve with `approve`.

## Safety defaults
Never writes to the live Hub4Smell repo. Never sends without approval unless `full_auto`.
Evidence quotes must appear verbatim in the paper or the paper goes to manual review.
Max emails per run, no repeat emails to the same address within 90 days, test_recipient override.
=======
# Hub4Smell
 7843541544313d038f7de9a1caca6d8d04270684
