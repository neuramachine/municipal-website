#!/bin/sh
# Run once from Finder as Igor. Never invoke via sudo or collect the passphrase.
set -eu
umask 077
test "$(/usr/bin/id -un)" = igor || { echo 'Run this from Igor’s Mac account.'; exit 1; }
folder="$HOME/.municipal-approval"
if [ -e "$folder" ] || [ -L "$folder" ]; then
    echo 'An approval folder already exists. Nothing was overwritten.'
    exit 1
fi
echo 'This creates your personal Reader signing key only. It cannot publish a release.'
echo 'Choose a new, strong passphrase and save it in your password manager.'
echo 'Type it twice when prompted. No characters will appear on screen.'
work=$(/usr/bin/mktemp -d "$HOME/.municipal-key.XXXXXXXX")
trap '/bin/rm -f "$work/igor.key" "$work/igor.pem"; /bin/rmdir "$work"' EXIT
/usr/bin/openssl genrsa -aes256 -out "$work/igor.key" 3072
/usr/bin/grep -q ENCRYPTED "$work/igor.key"
echo 'Enter the same passphrase once more to make the public verification key.'
/usr/bin/openssl rsa -in "$work/igor.key" -pubout -out "$work/igor.pem"
/bin/mkdir -m 700 "$folder"
/bin/mv "$work/igor.key" "$work/igor.pem" "$folder/"
echo 'Done. Keep igor.key private. Only igor.pem is needed for enrollment.'
/usr/bin/shasum -a 256 "$folder/igor.pem"
