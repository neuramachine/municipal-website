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

The daemon supervises the site and Ollama. The gateway returns Starting until the two pinned models are loaded on Metal, the original PDF passes the citation check, and the map record matches. An update uses another verified release directory. It preserves the previous Ready release and restores it if the candidate fails readiness. Logs rotate in `/Library/Application Support/Katzrin/logs`. Stop removes the service listeners and disables automatic startup until Start enables it again.

For later releases, export the previously reviewed preview via loopback and run `build_resident.py` for an explicit source and Git revision. The builder writes a release manifest that remains unapproved until the resident-scope and browser checks pass. Run `katzrinctl verify-package ABSOLUTE_RELEASE_DIR` before update. Retain the full package directory. The task ZIP might omit the original-source archive because of its size.

## Connect the named tunnel after hostname and DNS approval

Use the supplied ARM64 client at `/Users/igor/.codex/worktrees/katzrin-mac/delivery/bin/cloudflared` if present, or the official Cloudflare macOS build. Sign in to Cloudflare yourself and create a locally managed named tunnel called `katzrin-mac`. In Zero Trust, configure a self-hosted Access application on the specified HTTPS hostname and allow only the invited identities. Keep the account certificate in your profile. The deployment uses only the tunnel-specific credentials file.

With the daemon stopped, configure the connector using the Access team name and the application's audience value. The variables are the approved hostname, team, audience, tunnel credentials path and connector path.

```sh
sudo "$ctl" configure-tunnel --hostname "$hostname" --team "$team" \
  --audience "$audience" --credentials "$credentials_file" \
  --cloudflared "$cloudflared"
```

After DNS approval, run `"$cloudflared" tunnel route dns katzrin-mac "$hostname"` and start the daemon. The connector validates Cloudflare Access tokens for this hostname and forwards only to the restricted gateway. The gateway also prompts for the preview password. Check the invited-user and unauthorized-user paths, and test GovMap with a browser key authorized for the exact HTTPS hostname. [Cloudflare named tunnel setup](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/do-more-with-tunnels/local-management/create-local-tunnel/) · [Cloudflare Access origin settings](https://developers.cloudflare.com/tunnel/reference/origin-parameters/#access-settings)

## Sleep, restart and FileVault

The Mac is unavailable while it sleeps or is powered off. After waking, check the service status and the HTTPS hostname. After a restart, an authorized person may need to unlock FileVault before the system services can start. After unlock the enabled daemon runs its normal readiness checks. Keep FileVault enabled. [Apple FileVault guidance](https://support.apple.com/guide/security/sec8447f5049/web)
