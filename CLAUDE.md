# AsOfData: standing rules

- **This repo is public.** Never commit `HANDOFF.md`, `ARCHITECTURE.md` or `mockup/`. They hold the business plan, stay on our PCs only, and are in `.gitignore`. Never force-add them.
- Read the local `HANDOFF.md` at the start of every session. If it is missing, ask for it.
- **Commit email (hard rule):** every commit uses `asofdata@gmail.com`, for author and committer, whoever makes it (founder, Bishu or Claude). Names may differ: `AsOfData` on the founder's PC, `AsOfData Bishu` on Bishu's. No other email goes in a commit, including `Co-Authored-By` lines.
- **Pushes:** only to `github.com/AsOfData/asofdata`. Pulling, merging and pushing each other's commits is normal and allowed.
- Before any commit or push, show the git name, email and remote. Stop if the email is not `asofdata@gmail.com` or the remote is not our repo.
- Work on a branch for each task. Pull the latest `main` before starting.
- **`main` changes only through pull requests.** Never commit or push to `main` directly. Merge only when `ready-to-merge` is green, on GitHub, signed in as AsOfData, with **Create a merge commit** (not squash or rebase). `README.md` has the GitHub email settings. Claude never merges unless asked.
- Before asking to push, run the checks in `README.md` ("Checks") and show the results.
- If a check finds a real problem, show it. Never weaken or skip a check, or lower the coverage minimum, to get a pass.
- **Every feed goes in Feeds and the one Workbench.** No feed gets a page, tab or menu of its own. Follow "Adding a feed" in `README.md`. In a review, check this and look at the page; green CI is not enough.
- Tests and CI never call the live Vahan site. Use the saved data. Never edit `probe_export.xlsx` or its fingerprint in `ci/saved_data.sha256`.
- Never force-push.
- The checks in `.githooks/` enforce the email and the remote. Turn them on once per clone with `git config core.hooksPath .githooks`. Never bypass them with `--no-verify`.
- On the founder's PC, never use the `gh` CLI. It is logged in to a different account.
- Never commit secrets or personal details. The shared commit email is the one exception.
- At the end of a session, add a dated update to section 13 of the local `HANDOFF.md`.
