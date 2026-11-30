# 17 — Password store (pass)

**Status:** verified (2026-11-30): store on the server, a working clone on
the laptop used for SSH, the GPG key copied to a USB stick kept elsewhere, the
store in the nightly backup and restored by the restore test.

## Goal

Somewhere to keep the secrets that are **not** in any backup and without
which nothing can be restored — the restic key and `.env` above all — that
does not depend on a single disk ([decision 0032](../decisions/0032-pass-password-store.md)).

## How it works

[pass](https://www.passwordstore.org/) keeps one GPG-encrypted file per secret
in `~/.password-store`, a git repository. The server holds the main copy; the
laptop holds a clone and pushes to it over SSH (inside the tailnet). Only GPG
can read the files, and the GPG key is protected by a passphrase that exists
only in your head and on paper.

| Copy | Where | Protects against |
|---|---|---|
| Store + key | the server | — (the main copy) |
| Store + key | the laptop (clone) | losing the server's disk |
| Store | the nightly restic backup ([page 15](15-backups.md)) | a deleted or damaged entry |
| Key + revocation certificate | a USB stick in another place | losing both machines |
| Passphrase | paper, kept apart from the USB stick | forgetting it |

## On the server

Over SSH, in one session (`FPR` must stay set):

```sh
sudo apt install pass
echo 'export GPG_TTY=$(tty)' >> ~/.bashrc && export GPG_TTY=$(tty)
echo 'pinentry-program /usr/bin/pinentry-curses' >> ~/.gnupg/gpg-agent.conf   # passphrase prompt in the SSH terminal
gpgconf --kill gpg-agent

gpg --quick-generate-key 'pass (<name>)' default default never
FPR=$(gpg --list-secret-keys --with-colons | awk -F: '/^fpr/{print $10; exit}')

pass init "$FPR"
pass git init
git -C ~/.password-store config receive.denyCurrentBranch updateInstead       # accept pushes from the clone

pass insert -m homelab/restic-password < ~/.config/homelab/restic-password
pass insert -m homelab/env < <repo>/.env
pass show homelab/restic-password | cmp - ~/.config/homelab/restic-password && echo identical
```

The passphrase: six random words (for example
`grep -E '^[a-z]{4,8}$' <word list> | shuf -n 6 --random-source=/dev/urandom`),
chosen by the generator, not by you; ASCII only, because the SSH prompt may
mangle other characters. Write it on paper.

Export the key once for the clone and the USB stick (asks for the passphrase):

```sh
umask 077
gpg --export-secret-keys --armor "$FPR" > ~/pass-key.asc
cp ~/.gnupg/openpgp-revocs.d/"$FPR".rev ~/pass-revoke.rev
```

## On the laptop (Ubuntu)

```sh
sudo apt install pass
mkdir -p -m 700 ~/pass-transfer
scp <user>@<server>:pass-key.asc <user>@<server>:pass-revoke.rev ~/pass-transfer/
gpg --import ~/pass-transfer/pass-key.asc
FPR=$(gpg --list-secret-keys --with-colons 'pass (<name>)' | awk -F: '/^fpr/{print $10; exit}')
echo "$FPR:6:" | gpg --import-ownertrust         # without it pass refuses to encrypt here
git clone <user>@<server>:.password-store ~/.password-store
pass show homelab/restic-password >/dev/null && echo "decrypts here"
```

Copy the two files in `~/pass-transfer/` to the USB stick, then delete them
from both machines: `shred -u ~/pass-transfer/*` on the laptop and
`shred -u ~/pass-key.asc ~/pass-revoke.rev` on the server.

## Everyday use

| What | Command |
|---|---|
| List | `pass` |
| Show one | `pass show <folder>/<name>` |
| New random secret | `pass generate <folder>/<name> 24` |
| On the laptop, before and after a change | `pass git pull` · `pass git push` |

## Verify

- On the server: `git -C ~/.password-store log --oneline` (one commit per
  change) and `cat ~/.password-store/.gpg-id` (your key's fingerprint).
- The monthly restore test logs `folder .password-store: N file(s), git
  history intact`.
- Now and then, on the laptop: `pass show homelab/restic-password` — it proves
  the passphrase is still remembered.

## Undo

`rm -rf ~/.password-store` on both machines, remove the folder from
`EXTRA_DIRS` in `~/.config/homelab/backup.conf`, and
`gpg --delete-secret-and-public-key <fingerprint>`. Keep the restic key
somewhere else first.
