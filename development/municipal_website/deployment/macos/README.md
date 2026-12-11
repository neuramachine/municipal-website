# Katzrin on an Apple silicon Mac

The Mac deployment uses the site staged at `163008b5fed9cf9b69e2e5110f6a93fe637cf9df` as its base. That revision merges GitHub `main` and the tested cloud preview. It also includes the retrieval branch, but a later change reintroduced AI requests while typing. The Mac revision keeps the retrieval code and uses the suggestion endpoint while typing. Enter or the answer button submits an AI request.

The launch job and its loopback workers use ports 29067–29071. When configured, the Cloudflare connector uses loopback metrics port 29072. Ollama has a separate model store, and the search cache is separate for each release. The regular development processes can keep their existing ports and state.

## Install and operate

The checked-in scripts permit installation only from an approved resident-only release directory. The staged GPU preview and the regular development checkout both use broadly scoped research dependencies. Neither is an installable resident-only release.

Once the resident edition is available, use a Mac Terminal. Set `release_dir` to its absolute path:

```sh
ctl='/Users/igor/.codex/worktrees/katzrin-mac/municipal-website/development/municipal_website/deployment/macos/katzrinctl'
"$ctl" verify-package "$release_dir"
sudo "$ctl" setup "$release_dir" \
  --models /Users/igor/.ollama/models \
  --govmap-key /Users/igor/Desktop/projects/DocSegmantation/development/municipal_website/.local/govmap-key
```

Setup prompts for a unique preview password in Terminal. The username is `katzrin`. An administrator signs off with their local sudo prompt. The daemon runs as `_katzrin`, using a private group and service home. The launcher checks the pinned model manifests and copies their verified blobs into the separate model store. The supplied GovMap key is for browser-side use and must be registered for the serving hostname.

After setup:

```sh
ctl='/Library/Application Support/Katzrin/bin/katzrinctl'
sudo "$ctl" start
sudo "$ctl" status
sudo "$ctl" logs
sudo "$ctl" stop
sudo "$ctl" update "$new_release_dir"
sudo "$ctl" rollback
```

The loopback entry point is [http://127.0.0.1:29070/](http://127.0.0.1:29070/). The order is authentication, allowed route, readiness, then forwarding. A valid visitor sees Starting until Ollama reports the two pinned Metal models, the site can search, the council-minutes answer is correct, and the map record matches. An update keeps the previous release and tries to restore it if readiness fails. The installation root is `/Library/Application Support/Katzrin`. Logs are in its `logs` directory and rotate. `stop` disables the job until `start` enables it again. If the service is interrupted, `status` and `logs` show what to check before restarting. Loopback endpoints are reachable by local desktop processes. The remote hostname only routes through the restricted gateway.

## Resident edition required

The existing dashboard calls `/api/presentation`, which includes records for multiple municipalities, broad source data and research metadata. The other page-required JSON responses also contain cross-municipality data. The existing corpus/archive, graph, and source-preview routes use broader stores. Imported HTML snapshots cannot be served as executable content.

An installable edition needs an approved Katzrin-only catalog, source and map files, and five separately scoped response files under `site/resident/`: `presentation.json`, `timeline.json`, `guidance.json`, `answers.json`, and `municipalities.json`. The fact that the browser selects Katzrin does not scope what its network responses contain. Keep only records, fields and source bytes cleared for resident use. Live search and map lookups must also use the resident-only inputs, and citation IDs must be mapped to the SHA-256 of the permitted source bytes. Resolve application links against this edition and verify that scope end to end before connecting Cloudflare.

Place `release.json` beside `site/`. It names the release (`release`), its full Git `commit`, an explicit `resident_scope_approved` boolean, the `files` mapping of site-relative names to SHA-256, and `citations` mapping approved `doc-…` IDs to source SHA-256. Include all runtime files in `files`. The installer copies only listed regular files and checks their hashes. The approval covers the data and generated responses as well as the application code. The existing development attachment script links broad local data and is unsuitable for this package.

## Connect Cloudflare after approval

Set up an Access self-hosted application for one HTTPS hostname in your Cloudflare account. Create an Allow policy for the invited identities. Sign in yourself using `cloudflared tunnel login`, then create a named tunnel with `cloudflared tunnel create katzrin-mac`. Keep the account certificate in your profile and provide only the tunnel-scoped credentials file to the deployment. Ask for DNS approval before adding the DNS route.

With the daemon stopped, configure the named tunnel using your hostname, Access team, application AUD value, and credentials file path:

```sh
sudo "$ctl" configure-tunnel --hostname "$hostname" --team "$team" \
  --audience "$audience" --credentials "$credentials_file" \
  --cloudflared /opt/homebrew/bin/cloudflared
```

After DNS approval, add the hostname using `cloudflared tunnel route dns katzrin-mac "$hostname"` and start the daemon. The ingress only forwards that hostname and validates the Access token. The origin also requires the preview password. Check invited access and an unauthorized browser before sharing the hostname. Verify GovMap on that exact HTTPS hostname. Keep the router unchanged. [Cloudflare locally-managed tunnel setup](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/do-more-with-tunnels/local-management/create-local-tunnel/) · [Cloudflare Access origin settings](https://developers.cloudflare.com/tunnel/reference/origin-parameters/#access-settings)

## After sleep or a power outage

Sleep suspends hosting. Once the Mac wakes and networking resumes, check `status` and the HTTPS hostname. If the Mac shuts down or loses power, hosting is unavailable until the Mac starts again. With FileVault enabled, an authorized person may need to unlock the startup volume before the system jobs can start. Keep FileVault enabled. When the launch job starts after a reboot, it runs the same readiness checks. [Apple FileVault guidance](https://support.apple.com/guide/security/sec8447f5049/web)
