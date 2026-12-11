# Katzrin on the Mac

The resident deployment runs a loopback gateway on port 29070, the resident application on 29069, and native ARM64 Ollama on 29071. The application uses an isolated search index and one reviewed Katzrin edition. The original development services use their usual processes and data.

## Install the checked release

Open [install-katzrin.command](/Users/igor/.codex/worktrees/katzrin-mac/delivery/install-katzrin.command) in Terminal. It runs a package check, then uses your administrator prompt to install and start a local-only system daemon. The username is `katzrin`. The generated password is in `/Users/igor/.config/katzrin/preview-password`, readable by your account. The daemon stores its fingerprint and the GovMap browser key in restricted files. The URL is [http://127.0.0.1:29070/progress-timeline/](http://127.0.0.1:29070/progress-timeline/).

The initial data package is at `/Users/igor/.codex/worktrees/katzrin-mac/resident-release`. It includes a pinned catalog, original PDF and HTML files from the official Katzrin site, the resident map edition and the scoped browser responses. The renderer uses HTML source captures as plain text. The sample minutes and the late catalog addition were independently checked against their publisher files. Other archived source files were checked against their registered publisher URLs and SHA-256 digests. Two existing decision entries with only derivative PDF files are omitted, along with menu items whose evidence falls outside this edition.

The dedicated account is `_katzrin`. Code and release data are root-owned, readable by its private group. Models, logs and search state are separate from the development environment. Loopback sockets are accessible to local processes. The gateway is the only origin intended for the named tunnel.

## Operate and recover

```sh
ctl='/Library/Application Support/Katzrin/bin/katzrinctl'
sudo "$ctl" status
sudo "$ctl" logs
sudo "$ctl" stop
sudo "$ctl" start
sudo "$ctl" update "$new_release_dir"
sudo "$ctl" rollback
```

The daemon supervises the site and Ollama. The gateway returns Starting until the two pinned models are loaded on Metal, the original PDF passes the citation check, and the map record matches. Logs rotate in `/Library/Application Support/Katzrin/logs`. Stop removes the service listeners and disables automatic startup until Start enables it again.

For later releases, capture a new packing reference from the reviewed development site and use the matching raw exports with `build_resident.py`. The builder keeps the release unapproved until resident publication is reviewed. Use `verify-package` to check the release files before requesting an update.

`setup` and `update` run the deployment regression tests and compare the candidate with the running reviewed site at `http://127.0.0.1:8769`. Use `--reviewed-origin` when the reviewed site runs on a different loopback port. The comparison covers decision text, stories, timelines, menu order, saved answer text and citations, source catalogue IDs, and maps. The staged candidate then runs the full Ready gate and both Metal models under the service account on separate ports without a tunnel. An update switches traffic only after those checks pass. If the daemon fails to become Ready after a switch, the controller restores the prior release.

For an existing installation with an older controller, run the updated checkout's `development/municipal_website/deployment/macos/katzrinctl` for the first update. After it succeeds, use the installed controller under `/Library/Application Support/Katzrin/bin`.

## Publish the site without a visitor sign-in

Set `hostname` to the approved hostname in your Cloudflare zone. Set `cloudflared` to the supplied ARM64 client at `/Users/igor/.codex/worktrees/katzrin-mac/delivery/bin/cloudflared` or to the official Cloudflare macOS build. Sign in to Cloudflare as the operator and choose the zone. Create a locally managed named tunnel and set `credentials_file` to the path printed by the create command. Keep the account certificate in your profile.

```sh
"$cloudflared" tunnel login
"$cloudflared" tunnel create katzrin-mac
```

Configure only the approved hostname. The public route allows visitors without a username or password. Ensure that Cloudflare Access does not require login on this hostname. Use a hostname-specific cache bypass if existing Cloudflare Cache Rules override the gateway's `Cache-Control: private, no-store` header.

```sh
sudo "$ctl" stop
sudo "$ctl" configure-tunnel --public --hostname "$hostname" \
  --credentials "$credentials_file" --cloudflared "$cloudflared"
sudo "$ctl" start
# After DNS approval
"$cloudflared" tunnel route dns katzrin-mac "$hostname"
```

Test the site and GovMap on the exact HTTPS hostname in a fresh browser session. Check that a public citation opens and private routes are blocked. The connector serves the restricted gateway; the app and Ollama listen only on loopback. `stop` also stops the tunnel connector. [Cloudflare named tunnel setup](https://developers.cloudflare.com/tunnel/features/locally-managed-tunnels/create-local-tunnel/) · [Published applications](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/routing-to-tunnel/)

For a local-only installation without a browser login, use `sudo "$ctl" update --anonymous-local "$new_release_dir"` with a release that supports it. The gateway still binds to loopback. A rollback to a release from before this feature will ask for the original preview password.

For invited access, configure a Cloudflare Access application for the hostname. Call `configure-tunnel` with `--team "$team" --audience "$audience"` in place of `--public`. Visitors then need both Cloudflare Access and the local preview password.

## Sleep, restart and FileVault

The Mac is unavailable while it sleeps or is powered off. After waking, check the service status and the HTTPS hostname. After a restart, an authorized person may need to unlock FileVault before the system services can start. After unlock the enabled daemon runs its normal readiness checks. Keep FileVault enabled. [Apple FileVault guidance](https://support.apple.com/guide/security/sec8447f5049/web)
