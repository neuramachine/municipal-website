# Municipal website workflow

- Use `main` for routine Reader, backend and deployment work. On the hosting Mac the development checkout is `/Users/igor/.codex/worktrees/katzrin-dual/municipal-website`. Check the branch and local changes before editing. Preserve unfinished work and stage only the requested changes.
- The Mac checkout at `/Users/igor/Desktop/projects/DocSegmantation/municipal-website-release` supplies local data. Its local branch `codex/local-data` tracks `origin/main`. Keep routine source commits in the development checkout.
- Use a temporary branch for substantial work that needs isolation. Test it and integrate it into `main` before release. The former dual-site and Reader release branches are historical references.
- For Reader changes, verify the affected local flow and identify the checkout, data source and port tested. Distinguish the local preview, staged release and live site.
- For local website development, use the managed Reader on 127.0.0.1:31982 via `development/municipal_reader/start.command`. Before reporting success, run `development/municipal_website/deployment/macos/local-rag.command --check` from the active checkout, confirm the loaded source fingerprint and edition in **Dev**, and verify the affected behavior in a browser. Confirm automatic reload picked up the change. If a restart is needed, the user preapproves restarting the affected managed development backend, including a shared instance. Restart it, repeat the checks and leave it running. Protect active jobs and unrelated services.
- When I request only `GIT`, verify, commit and push only the requested changes. Skip data capture and deployment.

## Reader presentation

- Before changing anything that can affect a Reader screen, including content, data and logic, follow [the Reader UI rules](development/municipal_unified/UI.md). Capture the current desktop and phone views first. Keep the requested scope and reuse existing components.
- Run `check.cjs`, `check-brief.cjs` and the screenshot comparison in that guide. Inspect each difference and show Igor the affected before and after pairs. Report failures and pending approval separately. Only Igor can approve specific references or changes to the protected rules and checks. Never update a reference to clear a failure.

## Reader content work

- Keep writing and evidence updates in a separate worktree. On this Mac use `/Users/igor/.codex/worktrees/katzrin-dual/reader-content/website`. Check its status and base first. Preserve pending work and use another isolated worktree if it is occupied. Never point the shared preview at a content worktree or edit its attached data during drafting.
- Run `python3 /Users/igor/.codex/worktrees/katzrin-dual/website-updates/check-content.py` from that worktree before editing and before handoff. The check covers changes since the fork from `origin/main`, the index, working files and untracked files. For a separately authorized content commit, also run the same command with `--staged` from the receiving checkout. A failure blocks content handoff. Keep existing source, layout, browser and visual checks.
- A content assignment authorizes data and evidence only. If a label breaks the layout, report it with the affected screen. Only Igor can authorize that specific UI change separately. Keep UI code, design rules, test changes and reference images out of content submissions. A passing path check does not grant visual approval.
- When checking a candidate on the managed Reader, run `NODE_PATH="$(npm root -g)" node development/municipal_unified/check-brief.cjs` in addition to the existing checks. Verify the loaded content edition first. The test checks the displayed catalog for overlapping location and date fields, and exercises pin placement on desktop and phone.

## Production releases

- For an authorized production update, use a clean checkout of the verified `origin/main` commit and follow [the Mac release guide](development/municipal_website/deployment/macos/RELEASE.md). Keep Reader on both public addresses, verify the reviewed data and pass the release checks before switching traffic. If any required check fails, keep the current release serving.
