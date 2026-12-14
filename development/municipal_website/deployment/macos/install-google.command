#!/bin/zsh
# Install the private OAuth file without passing its contents as process arguments.
set -eu
umask 077
source_file="$HOME/.config/municipality-guide/google.json"
if [[ ! -f "$source_file" || -L "$source_file" ]]; then
  echo "Missing private configuration at $source_file"
  exit 1
fi
echo "Install Google sign-in credentials for Katzrin. This does not deploy or restart the site."
/usr/bin/sudo -v
/usr/bin/sudo /usr/bin/python3 -I -B -c '
import grp, json, os, sys, tempfile
from pathlib import Path
folder = Path("/Library/Application Support/Katzrin/config")
target = folder / "google.json"
raw = sys.stdin.buffer.read()
web = json.loads(raw)["web"]
settings = json.loads((folder / "gateway.json").read_bytes())
primary = settings["hostname"]
reader = (folder.parent / "current/reader-hostname").read_text().strip()
if (not web.get("client_secret") or not web["client_id"].endswith(".apps.googleusercontent.com")
        or sorted(web["redirect_uris"]) != sorted("https://" + host + "/_account/google/callback"
                                                for host in (primary, reader))):
    sys.exit("The Google credentials do not match both installed public sites.")
if target.is_symlink():
    sys.exit("Refusing to follow a configuration symlink.")
gid = grp.getgrnam("_katzrin").gr_gid
if not target.exists():
    # Publish a fully written file atomically and never overwrite an existing key.
    with tempfile.NamedTemporaryFile(dir=folder) as temp:
        temp.write(raw)
        temp.flush()
        os.fchown(temp.fileno(), 0, gid)
        os.fchmod(temp.fileno(), 0o640)
        os.link(temp.name, target)
info = target.stat()
if (info.st_uid, info.st_gid, info.st_mode & 0o777) != (0, gid, 0o640) or target.read_bytes() != raw:
    sys.exit("The existing Google configuration differs. No replacement was made.")
print("Verified private Google configuration for both public sites.")
' < "$source_file"
