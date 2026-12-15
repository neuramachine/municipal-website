# Municipal website workflow

- Use `main` for routine Reader, backend and deployment work. On the hosting Mac the development checkout is `/Users/igor/.codex/worktrees/katzrin-dual/municipal-website`. Check the current branch and local changes before editing. Preserve unfinished work and stage only the requested files.
- The Mac checkout at `/Users/igor/Desktop/projects/DocSegmantation/municipal-website-release` supplies local data. Its local branch `codex/local-data` tracks `origin/main`. Keep routine source commits in the development checkout.
- Use a temporary branch for substantial work that needs isolation. Test it and integrate it into `main` before release. The former dual-site and Reader release branches are historical references.
- A Git commit or push does not deploy the site. For an authorized production update, use a clean checkout of the verified `origin/main` commit and follow [the Mac release guide](development/municipal_website/deployment/macos/RELEASE.md). Keep Reader on both public addresses, verify the reviewed data and pass the release checks before switching traffic.
