# Release notes

## Unreleased

The Docker image now runs Python 3.15, up from 3.12. Python 3.14 and 3.15 are supported and
tested, and Python 3.10 remains the minimum. Rebuild the image to move to it.

The image now sets the home folder of its non-root user, so Python finds the installed packages
when the container starts. It also creates the database folder for that user, so the app can write
to the Docker Compose data volume.

There is a new `pylaunchpad restore` command, and [DEPLOY.md](DEPLOY.md#database-backups) now has
SQLite backup and restore steps that work with Docker Compose; the earlier backup command did not.
`pylaunchpad backup` no longer leaves a partial file when it fails, and only the file's owner can
read the backup.

## v1.1.0

Customers can set their first password or recover their account by email. Billing access
requires a verified email address. Setting a password retires earlier sessions and API keys.
Inactive accounts cannot use a bearer token.

Polar webhooks accept both supported signature schemes and recover when simultaneous
deliveries create the same customer. Production requires a signing key of at least 32
characters. The CLI keeps generated keys out of terminal output.

Pro ZIPs now carry the commercial licence at the root and use files from the tagged
revision. The ZIP, checksum and manifest were also replaced for v1.0.0 through v1.0.4.

### Upgrade existing deployments

Back up the database and configure email recovery as described in [DEPLOY.md](DEPLOY.md#account-recovery).
Before accepting traffic, run `pylaunchpad repair-legacy-passwords` with the application's database
configuration. With Compose, run:

```sh
sudo docker compose --env-file /etc/pylaunchpad/compose-secrets run --rm app python -m pylaunchpad.cli repair-legacy-passwords
```

This command scans password hashes for the retired webhook-account credential, replaces each match
with a random password and revokes that account's API keys. It reports only the count and is safe to
run again. Customers can then set a new password through the link on the sign-in page.
