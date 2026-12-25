# Operational Deployment Guide

Instructions for deploying PyLaunchpad into production, configuring Merchant of Record billing, and managing operational infrastructure.

---

## Deploying the Web Showcase (GitHub Pages)

The `docs/` directory contains the standalone web application and documentation.

1. Verify that the repository is pushed to GitHub:
   ```bash
   git push origin main
   ```
2. Open repository **Settings** -> **Pages**.
3. Under **Build and deployment**:
   - Source: `Deploy from a branch`
   - Branch: `main`
   - Folder: `/docs`
4. Click **Save**. Your showcase will be published live at `https://OWNER.github.io/REPOSITORY/`.

---

## Production Server Deployment (Docker & Caddy)

To deploy the full FastAPI application on a cloud VPS:

The production secrets live in one file outside the checkout: `/etc/pylaunchpad/compose-secrets`, owned by `root:root` with mode `0600`. Never put them in a `.env` file in the checkout. `docker-compose.yml` takes `SECRET_KEY`, `POLAR_ACCESS_TOKEN`, `POLAR_ORGANIZATION_ID`, `POLAR_WEBHOOK_SECRET` and `POLAR_ENVIRONMENT` through `${VAR}` interpolation, and every compose command reads them from that file with `--env-file`. The app reads environment variables first and needs no `.env`, and the image contains none.

The `.env` that `pylaunchpad init` writes is for local development only. Do not copy it to a server.

1. Provision an Ubuntu 22.04 or Debian 12 server (e.g. Hetzner, DigitalOcean, or AWS EC2).
2. Install Docker and Docker Compose:
   ```bash
   curl -fsSL https://get.docker.com | sh
   ```
3. Put your project on the server: clone your own repository, or upload and unpack your release archive. Then change into the project folder. Do not create a `.env` file.
4. Update `Caddyfile` with your production domain name:
   ```caddyfile
   api.yourdomain.com {
       reverse_proxy app:8000
   }
   ```
5. Create the secrets file. The block below generates `SECRET_KEY` without printing it, then asks for each Polar value with hidden input, so no value reaches the screen, the shell history or a command line. Paste each value from your own secret store, or press Enter to leave it empty and skip billing for now. It refuses to run if the file already exists, because a new key signs every user out:

```bash
sudo bash <<'EOF'
set -eu
umask 077
dir=/etc/pylaunchpad
file=$dir/compose-secrets
if [ -e "$file" ]; then
  echo "$file already exists; keep it" >&2
  exit 1
fi
install -d -m 700 -o root -g root "$dir"
key=$(openssl rand -hex 32)
[ ${#key} -eq 64 ] || { echo "openssl returned no key" >&2; exit 1; }
tmp=$(mktemp "$dir/compose-secrets.XXXXXX")
trap 'rm -f "$tmp"' EXIT
printf "SECRET_KEY='%s'\n" "$key" > "$tmp"
skipped=
for name in POLAR_ACCESS_TOKEN POLAR_ORGANIZATION_ID POLAR_WEBHOOK_SECRET; do
  IFS= read -rs -p "$name (Enter skips billing for now): " value < /dev/tty
  echo >&2
  case $value in
    *"'"* | *\\)
      echo "$name: holds a single quote or ends with a backslash" >&2
      exit 1 ;;
    [[:space:]]* | *[[:space:]] | \"*\")
      echo "$name: starts or ends with a space or is wrapped in quotes; paste the bare value" >&2
      exit 1 ;;
  esac
  [ -n "$value" ] || skipped="$skipped $name"
  printf "%s='%s'\n" "$name" "$value" >> "$tmp"
done
printf "POLAR_ENVIRONMENT='production'\n" >> "$tmp"
mv "$tmp" "$file"
echo "wrote $file"
if [ -n "$skipped" ]; then
  echo "left empty:$skipped" >&2
fi
EOF
```

Compose reads a single-quoted value literally, but a backslash before a quote escapes it. So the block refuses a value that holds a single quote or ends with a backslash. It also refuses a value that starts or ends with whitespace or is wrapped in double quotes, because the app refuses such a webhook secret and the extra characters are always a paste mistake. Change `production` to `sandbox` in the file to use the Polar sandbox. To add the Polar values later, put each one between the empty quotes on its line in the file, as the rules below describe, then run the start command in step 6.

6. Start the production stack:
   ```bash
   sudo docker compose --env-file /etc/pylaunchpad/compose-secrets up -d --build
   ```
7. Check the result without printing a value:
   ```bash
   sudo stat -c '%a %U:%G %n' /etc/pylaunchpad /etc/pylaunchpad/compose-secrets
   sudo cut -d= -f1 /etc/pylaunchpad/compose-secrets
   sudo docker compose --env-file /etc/pylaunchpad/compose-secrets exec app \
     python -c "import sys; from pylaunchpad.config import settings; sys.exit(len(settings.SECRET_KEY) < 32 or settings.SECRET_KEY.startswith('pylaunchpad_insecure'))"
   echo "secret key check exit: $?"
   ```
   Expect `700 root:root` and `600 root:root`, the five variable names, and exit 0.

Rules for later operations:

- Run every `docker compose` command for this stack as `sudo docker compose --env-file /etc/pylaunchpad/compose-secrets ...`, including after `git pull`. Without `--env-file`, compose reads a `.env` in the project folder if one exists, and otherwise stops with `SECRET_KEY is not set`.
- Do not run `docker compose config` or `docker inspect` on the server for this stack. Both print the secret values.
- To change a Polar value, edit the file as root (for example `sudo nano /etc/pylaunchpad/compose-secrets`), keep the `NAME='value'` form and the quoting rule in step 5, then run the start command in step 6. Keep `SECRET_KEY`: a new key invalidates every issued token, so all users have to sign in again.
- If an earlier version of this guide made you create a `.env` file in the checkout, move its values with the upgrade procedure below before you delete it.

### Upgrading a server that runs from a `.env` in the checkout

Earlier versions of this guide put the secrets in a `.env` in the project folder, and compose read them from there. Step 5 would generate a new `SECRET_KEY`, which signs every user out, so move the values by hand instead. Work in the project folder after you update the checkout, for example with `git pull`, and before you restart anything. The running stack keeps serving until step 4 below.

1. Record what the running stack uses. Find its Compose project name:
   ```bash
   sudo docker compose ls
   grep -n COMPOSE_PROJECT_NAME .env
   ```
   If `.env` sets `COMPOSE_PROJECT_NAME`, or `docker compose ls` shows this stack under a name other than the project folder's, use that name with `-p`. Put `-p <name>` straight after `docker compose` in every later command, including steps 6 and 7 and the rules above, for example `sudo docker compose -p <name> --env-file /etc/pylaunchpad/compose-secrets up -d --build`. With the wrong name, Compose starts a second stack beside the old one, and the app gets a new, empty data volume. Do not move `COMPOSE_PROJECT_NAME` into the secrets file instead. The Compose documentation names a `.env` file and the shell as the places to set it and says `-p` overrides both, but it does not say that a file given with `--env-file` sets it.

   Then note the five values to carry: `SECRET_KEY`, `POLAR_ACCESS_TOKEN`, `POLAR_ORGANIZATION_ID`, `POLAR_WEBHOOK_SECRET` and `POLAR_ENVIRONMENT`. The old compose file used `production` when `POLAR_ENVIRONMENT` was unset or empty, so write `production` in that case. Other entries such as `DATABASE_URL` never reached the container, because `docker-compose.yml` sets them itself, so leave them out.
2. Create the secrets file as root, with the same directory, owner and mode as step 5:
   ```bash
   sudo install -d -m 700 -o root -g root /etc/pylaunchpad
   sudo sh -c 'umask 077; "${EDITOR:-nano}" /etc/pylaunchpad/compose-secrets'
   ```
   Write one line per variable, each value in single quotes:
   ```text
   SECRET_KEY='...'
   POLAR_ACCESS_TOKEN='...'
   POLAR_ORGANIZATION_ID='...'
   POLAR_WEBHOOK_SECRET='...'
   POLAR_ENVIRONMENT='production'
   ```
   Each value is the one the app uses now, not the text of the `.env` line. If the line quoted the value or built it from an expression such as `${OTHER}`, work out the real value first and write that. Compose reads a single-quoted value literally, but a backslash before a quote escapes it, so a value that holds a single quote or ends with a backslash cannot be written in this form. For a Polar value, replace it in Polar. For `SECRET_KEY`, use a new key, for example from `openssl rand -hex 32`. A new key signs every user out. Leave a Polar value empty (`''`) to skip billing for now. Check the result with the first two commands in step 7.
3. Check the new file against this version's settings rules before you replace the running container. This builds the new image and loads the settings in a throwaway container with the stack's environment. It prints `settings ok` or the error, never a value, and leaves the running container alone:
   ```bash
   sudo docker compose --env-file /etc/pylaunchpad/compose-secrets run --rm --no-deps --build app \
     python -c "import pylaunchpad.config" && echo "settings ok"
   ```
   If it names a variable, correct that line in the file and run the check again. Production requires a `SECRET_KEY` of at least 32 characters. Replacing a short key signs users out. This version refuses a `POLAR_WEBHOOK_SECRET` that gives a signing key under 24 bytes. If it refuses yours, open the webhook in the Polar dashboard under **Settings** -> **Webhooks**, click **Reset Secret**, put the new secret in the file and run the check again. Polar signs with the new secret at once, and the running app refuses webhooks until step 4, so reset the secret just before step 4.
4. Run the start command in step 6 and the checks in step 7. Delete `.env` only when they pass: `rm .env`.

---

## Database Backups

### SQLite Backups

The Compose stack keeps its SQLite database in a Docker volume. These commands need a PyLaunchpad version later than 1.1.0; rebuild the image after you update. Run them from the project folder. If your stack runs under a project name, add `-p <name>` straight after `docker compose` in the `compose=` line.

This copies the database, while the app runs, to `/var/backups/pylaunchpad`, which only root can open:

```bash
sudo bash <<'EOF'
set -eu
umask 077
compose="docker compose --env-file /etc/pylaunchpad/compose-secrets"
dir=/var/backups/pylaunchpad
file=$dir/pylaunchpad-$(date +%Y%m%d-%H%M%S).db
install -d -m 700 "$dir"
trap 'rm -f "$file.partial"' EXIT
$compose exec -T app sh -c '
  work=$(mktemp -d)
  trap "rm -rf $work" EXIT
  python -m pylaunchpad.cli backup --source /app/data/pylaunchpad.db --dest "$work/backup.db" >&2 && cat "$work/backup.db"
' </dev/null >"$file.partial"
mv "$file.partial" "$file"
ls -l "$file"
EOF
```

The backup holds your customers' accounts. Keep it private, and keep a copy on another machine.

### Restoring a SQLite backup

This replaces the database with the backup, also after the volume is lost. It keeps no copy of the replaced database, so make a backup first if you may want it back. Put the path of your file in the `backup=` line:

```bash
sudo bash <<'EOF'
set -eu
compose="docker compose --env-file /etc/pylaunchpad/compose-secrets"
backup=/var/backups/pylaunchpad/pylaunchpad-YYYYMMDD-HHMMSS.db
[ -s "$backup" ] || { echo "no such backup: $backup" >&2; exit 1; }
$compose stop app </dev/null
$compose run --rm --no-deps -T app sh -c '
  cat >/tmp/restore.db && python -m pylaunchpad.cli restore --source /tmp/restore.db --dest /app/data/pylaunchpad.db
' <"$backup"
$compose up -d </dev/null
EOF
```

If the app does not stop, nothing changes. If the restore fails, the database is unchanged and the app stays stopped; if it names a journal file to rename, do that before you start the app. If only the last command fails, the restored database stays in place: fix the reported error and start the stack with `up -d`.

### PostgreSQL Backups
For PostgreSQL deployments:
```bash
pg_dump -U postgres -d pylaunchpad_db | gzip > backup-$(date +%Y%m%d%H%M).sql.gz
```

## Account recovery

Set `RECOVERY_BASE_URL` to the public HTTPS origin of the app, for example
`https://app.example.com`. Set `SMTP_HOST`, `SMTP_FROM` and, if your mail
server requires authentication, both `SMTP_USERNAME` and `SMTP_PASSWORD`
in the deployment environment or the Compose secrets file. The sender uses
SMTP over TLS on port 465. Set `SMTP_PORT` to change the port.

Open `/reset-password` to request a link for an active account. Use a mailbox
you control to check delivery after deployment. The link lasts 30 minutes.
Customers who bought through a direct checkout use this page to choose their
first password. Purchases are recorded immediately, but only a verified mailbox owner can access the billing portal, orders and subscriptions. Setting a password verifies the mailbox, ends earlier sessions
and revokes the account's API keys. Users signed in before this upgrade need
to sign in again.
