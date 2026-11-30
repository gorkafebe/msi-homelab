# 0032 — pass as the password store, hosted on the server with a clone

**Status:** in force (2026-11-30).

**Context.** The restic key and `.env` are deliberately not inside the
backups (an encrypted backup cannot hold its own key). They need a home that
survives the loss of the server's disk. There was no password manager.

**Decision.** [pass](https://www.passwordstore.org/): GPG-encrypted files in a
git repository. The main copy on the server, a clone on the laptop that pushes
to it over SSH inside the tailnet, the store in the nightly backup, the GPG key
on a USB stick kept in another place, the passphrase on paper kept apart.

**Alternatives.** A web password manager hosted here (Vaultwarden): browser
and phone apps, but a new always-on service with a login to defend, and the
data still on one disk. A cloud password manager: nothing to host, but the
secrets leave the machines. A key on paper only: no history, easy to lose.

**Consequences.** Nothing new listens on the network: pass is files plus SSH,
which already exists. Access is from a terminal (no browser integration). The
whole store depends on one passphrase: forgetting it and losing the paper
means losing every secret in it — including the key of the backups.
