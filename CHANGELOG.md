# Release notes

## Unreleased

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
