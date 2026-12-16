# Deploy the original website and Municipal Reader

In Reader-only mode the two hostnames serve the same Reader HTML, styles and scripts. All resident data, catalogue, citation, search, map, and answer requests use the same loopback gateway and resident server. Reader previews get their input from the same hash-checked source archive. The gateway allows approved Reader previews on both hosts in Reader-only mode and rejects unregistered sources on either host.

## Prepare the release

Build from the verified `origin/main` commit in a clean release checkout. For the integrated Reader release, pass that full commit as `--commit`, `--original-commit` and `--reader-commit` and use the [Reader-only production flags](RELEASE.md#reader-only-production). The original interface is used privately for compatibility checks. Both public hostnames serve Reader. Keep interface patches in their corresponding directories. For an interface-only update, keep the other interface's commit and verify that the shared data fingerprint and the other interface's assets match the previous release.

Follow the [Katzrin release guide](RELEASE.md) for the data. The publication reference is the reviewed site on port 8769. Compare its underlying decision IDs against the SQLite registry and compare the live archive responses on port 31981. Check the development Reader on port 31982 against its approved edition. Capture one snapshot for a data release and keep the raw exports, SQLite files, source approvals, and provenance private. Recheck the reviewed content and scoped database rows after capture. Verify new evidence before adding it. Record missing evidence and hold the release if a required approval is unresolved.

Use the applicable build command in the release guide and add the two full Git revisions as `--original-commit` and `--reader-commit`. The builder copies only Reader presentation assets and registered preview images. The local reader launcher and research services are not part of the production package. The manifest records `interfaces` and the shared `snapshot`. For a verified code-only update, reuse the matching approved data. Use a new release name for each candidate.

For a data release, use the snapshot helper from the release guide. Then run `verify_capture.py` against that private capture. This replaces the basic reference-capture command for the dual release and preserves the approved evidence settings from the previous package. Update the additional source IDs and citation versions after validating newly required evidence.

```sh
"$release_python" "$macos/verify_capture.py" "$dev_checkout" "$work" "$previous"
```

Fresh builds generate search text from the staged archive and its indexed pages using the pinned release code. Allow this step to finish before starting Ollama. A verified code-only build with `--reuse-corpus` retains that cache. If the earlier cache was incomplete or the extractor changed, use `--rebuild-search` and verify the resulting snapshot again. Treat a change to indexed text as a data release.

## Stage and switch

1. Run the [regression tests](../README.md) and `katzrinctl verify-package`. Run the full staged readiness suite on isolated ports. The existing comparison, source approval, browser, and native Ollama checks still apply. The dual check compares both sites' data bytes, Clalit question and search suggestions, source admission, Reader preview images, and browser behavior. Keep the currently serving release in place if a required check fails.
2. Check the authorized Reader hostname in Cloudflare DNS and confirm the existing tunnel and edge certificate cover it. Use a first-level subdomain such as `new.municipalityguide.org`. After the candidate passes, route its DNS to the **same named tunnel**. Confirm HTTPS reaches the expected edge and the primary hostname still serves. The new hostname can return the tunnel's catch-all response until the switch.
3. Use the deployment checkout's controller. It stages again under the production service account and validates the combined tunnel rules before switching.

   ```sh
   sudo "$macos/katzrinctl" update "$package" --reviewed-origin http://127.0.0.1:8769 \
     --reader-hostname new.municipalityguide.org
   sudo '/Library/Application Support/Katzrin/bin/katzrinctl' status
   ```

   Subsequent updates inherit the Reader hostname from the current release. Both tunnel routes point to the same restricted gateway and use the existing authentication policy. The base tunnel configuration stays with the original service. The effective two-host configuration follows the selected release.
4. Verify both HTTPS pages in a clean browser. Compare their `X-Municipal-Edition` header and response hashes against the staged manifest. Exercise search suggestions, explicit answer submission, approved citations and previews, question navigation, Back and Forward, maps and aerial imagery on desktop and mobile. Explicitly open the reviewed Clalit question. Record the verified live URLs and Ready receipt. Roll back if live verification fails.

   ```sh
   "$release_python" "$macos/dual_readiness.py" \
     https://municipalityguide.org https://new.municipalityguide.org "$package/release.json"
   ```

## Roll back

```sh
sudo '/Library/Application Support/Katzrin/bin/katzrinctl' rollback
sudo '/Library/Application Support/Katzrin/bin/katzrinctl' status
```

Verify the former commit and snapshot on the restored hostname or hostnames. A rollback to a release from before Reader restores the primary site. The Reader hostname then returns the tunnel's catch-all response until a Ready dual release is selected.

## Updating the reviewed evidence

Use the private source inventory and release receipts. For each new dependency verify its captured SHA-256, its publisher, and the cited pages or fields against the reviewed release and the corresponding validation record. A file extension or a successful download alone is insufficient. A publisher may return an HTML landing page instead of the original document. Keep the exact reviewed download when its provenance and publication scope are verified.

For web captures, include only public excerpts or approved structured data. Remove session fields, private contacts, local paths and internal review notes. For documents that need redaction or conversion, render the reviewed pages into a fresh PDF with the same page numbers. Remove sensitive pixels before embedding, omit the original text layer and attachments, and compare the resulting pages with the reviewed originals. Keep the page checks and hashes privately. Use the source version kind `publisher_page_render` only when those checks pass. Both `publisher_sha256` and `replaces_sha256` must identify the original.

Add each reviewed version to the private verified source directory and its `sources.json`. Register its new document ID in `approved_additional_catalog_ids` and its source version receipt in `approved_citation_versions`. Leave the original hashes in `required_source_sha256`. The builder uses the verified mapping for both interfaces. Preflight checks the actual decision aliases and refuses missing evidence, including references outside the question menus. Recheck the local edition immediately before the switch.

## Email accounts and shared research search

For the email release, include `--email-accounts` on every final build. This keeps browsing open, enables resident registration and enforces the guest, free and member AI limits on both hosts. Google credentials are ignored. The two hosts share the account database but use separate browser sessions. Keep the service's private state outside the snapshot. Never transfer the local admin database. Public accounts cannot open the Decision Desk or grant memberships.

For public Google sign-in, register both HTTPS hosts in a dedicated production web client. Each redirect URI is the corresponding site origin followed by `/_account/google/callback`. Keep the downloaded JSON private at `~/.config/municipality-guide/google.json` (directory mode 700, file mode 600). Run `install-google.command` on the Mac with the existing dual-site installation. It checks the installed hostnames and writes `config/google.json` as root with group _katzrin, mode 640. It refuses to replace a different key. No credential file belongs in Git, release packages or output archives.

After Google publishing approval, add `--google-accounts` alongside `--email-accounts` to the final dual-site build. Loopback checks remain email-only. The public service checks both callbacks at startup. Run dual readiness on the HTTPS sites and complete a real Google sign-in on each, checking the return page and verifying that local tools remain unavailable. Use the previous email-only release for rollback.

Build a private base package first. For a data change, regenerate its source text and use a separate search state and an isolated native Ollama with the pinned encoder. Set these variables to absolute paths, with the API pointing to the isolated loopback server including its trailing slash.

```sh
MUNICIPAL_SEARCH_STATE="$private/search" MUNICIPAL_OLLAMA_API="$api" \
  "$python_bin" -B "$macos/build_research_index.py" "$base/site/resident" "$private/research.sqlite3"
```

Use a new output directory and release name for the final build. Keep the same approved exports and interface commits. Replace corpus preparation arguments with `--reuse-corpus "$base" --research-index "$private/research.sqlite3" --reviewed-web "$reviewed_web" --email-accounts`. The reviewed web file must contain independently checked records. The builder verifies the encoder and seven input hashes, then regenerates the companion search database and checks each archived quote. The service reads both databases only from the verified package. Never serve the base build.

For code-only builds reuse the previous approved package and its research index only after verifying unchanged data and compatible indexing code. Check that the expected search hashes and account setting are present. Run the full checks and verify the Ready receipt reports email accounts and the packaged research index SHA-256. The temporary readiness accounts do not persist in the production database.
