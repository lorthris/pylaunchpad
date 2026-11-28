# Operational Deployment Guide

Instructions for deploying PyLaunchpad into production, configuring Merchant of Record billing, and managing operational infrastructure.

---

## 1. Capital Allocation & Budget

The maximum permitted out-of-pocket setup budget is $20 USD ($40 AUD).

### Setup budget plan

These amounts are setup-budget targets. They do not verify current account charges or payouts.

- **Showcase Hosting:** GitHub Pages (`$0.00`).
- **Billing Infrastructure:** Polar.sh Merchant of Record. Its Starter plan has no monthly fee; transaction and provider payout fees can apply. Check the [current fee schedule](https://polar.sh/docs/merchant-of-record/fees) and [account evidence limits](POLAR_SETUP.md#recorded-configuration).
- **Automated Delivery:** Polar.sh digital download benefit (`$0.00`).
- **Planned Initial Out-of-Pocket Spend:** `$0.00 USD`.
- **Planned Remaining Setup Budget:** `$20.00 USD / $40.00 AUD`.

---

## 2. Deploying the Web Showcase (GitHub Pages)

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
4. Click **Save**. Your showcase will be published live at `https://lorthris.github.io/pylaunchpad/`.

---

## 3. Production Server Deployment (Docker & Caddy)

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

Earlier versions of this guide put the secrets in a `.env` in the project folder, and compose read them from there. Creating a new file with step 5 would generate a new `SECRET_KEY`, which signs every user out. Instead, run the block below in the project folder. It copies `SECRET_KEY`, `POLAR_ACCESS_TOKEN`, `POLAR_ORGANIZATION_ID`, `POLAR_WEBHOOK_SECRET` and `POLAR_ENVIRONMENT` from `.env` into `/etc/pylaunchpad/compose-secrets` in the `NAME='value'` form, without printing a value. It restarts nothing and leaves `.env` in place:

```bash
sudo bash <<'EOF'
set -eu
umask 077
dir=/etc/pylaunchpad
file=$dir/compose-secrets
old=$PWD/.env
refuse() { echo "$1" >&2; exit 1; }
[ ! -e "$file" ] || refuse "$file already exists; keep it"
[ -f "$old" ] || refuse "no .env in $PWD; run this in the project folder"
if [ -n "$(tr -dc '\r' < "$old")" ]; then
  refuse ".env has Windows line endings; convert it with dos2unix, then run this again"
fi
install -d -m 700 -o root -g root "$dir"
tmp=$(mktemp "$dir/compose-secrets.XXXXXX")
trap 'rm -f "$tmp"' EXIT
missing=
for name in SECRET_KEY POLAR_ACCESS_TOKEN POLAR_ORGANIZATION_ID POLAR_WEBHOOK_SECRET POLAR_ENVIRONMENT; do
  lines=$(grep -E "^[[:space:]]*(export[[:space:]]+)?$name[[:space:]]*[=:]" "$old" || true)
  value=
  if [ -z "$lines" ]; then
    missing="$missing $name"
  else
    [ "$(printf '%s\n' "$lines" | wc -l)" -eq 1 ] || refuse "$name: set more than once in .env"
    [[ $lines =~ ^$name=(.*)$ ]] || refuse "$name: write it as $name=value in .env, then run this again"
    raw=${BASH_REMATCH[1]}
    unsafe=
    case $raw in
      \'*\')
        value=${raw:1:${#raw}-2}
        case $value in *[\'\"\\]*) unsafe=yes ;; esac ;;
      \"*\")
        value=${raw:1:${#raw}-2}
        case $value in *[\'\"\\\$\`]*) unsafe=yes ;; esac ;;
      *)
        value=$raw
        case $value in *[[:space:]\#\'\"\\\$\`]*) unsafe=yes ;; esac ;;
    esac
    [ -z "$unsafe" ] || refuse "$name: cannot be carried safely; write it as $name='value' in .env and run this again"
    case $value in
      [[:space:]]* | *[[:space:]])
        refuse "$name: starts or ends with whitespace; remove it in .env and run this again" ;;
    esac
  fi
  case $name=$value in
    SECRET_KEY=)
      refuse "SECRET_KEY: empty or missing in .env, so there is no key to keep; use step 5 instead" ;;
    SECRET_KEY=pylaunchpad_insecure_development_secret_key_replace_in_prod | \
    SECRET_KEY=replace_this_with_a_cryptographically_secure_random_string | \
    SECRET_KEY=generate_a_secure_production_secret_key_here)
      refuse "SECRET_KEY: a published placeholder, so it protects nothing; use step 5 instead" ;;
    POLAR_WEBHOOK_SECRET=whsec_your_webhook_signing_secret_here | POLAR_WEBHOOK_SECRET=whsec_...)
      refuse "POLAR_WEBHOOK_SECRET: a published placeholder; set the real secret or nothing in .env" ;;
    POLAR_ENVIRONMENT=)
      value=production ;;
  esac
  printf "%s='%s'\n" "$name" "$value" >> "$tmp"
done
mv "$tmp" "$file"
echo "wrote $file"
if [ -n "$missing" ]; then
  echo "not in .env:$missing (POLAR_ENVIRONMENT becomes production, as compose did)" >&2
fi
echo "next: start the stack with the command in step 6, check it with step 7, then delete .env" >&2
EOF
```

The block refuses a line it cannot carry exactly: a name set twice; a line that uses `export`, spaces around `=` or a `:` delimiter; a value with a quote character or a backslash in it; a `$` or a backtick outside single quotes; and an unquoted value with whitespace or `#`. Rewrite such a line in `.env` as `NAME='value'` and run the block again. It also refuses a value that starts or ends with whitespace, because the app refuses such a key. A value that itself holds a quote character or a backslash cannot be carried: write the whole file by hand in the form step 5 describes. An empty `POLAR_ENVIRONMENT` becomes `production`, because the compose file used that default. Other `.env` entries such as `DATABASE_URL` never reached the container, because `docker-compose.yml` sets them itself, so the block leaves them out.

Then run the start command in step 6 and the checks in step 7. Delete `.env` only when they pass: `rm .env`.

---

## 4. Database Backups

### SQLite Backups
For single-node deployments using SQLite:
```bash
# Safely snapshot live database using sqlite3 online backup API
sqlite3 /app/data/pylaunchpad.db ".backup '/app/data/backup-$(date +%Y%m%d%H%M).sqlite'"
```

### PostgreSQL Backups
For PostgreSQL deployments:
```bash
pg_dump -U postgres -d pylaunchpad_db | gzip > backup-$(date +%Y%m%d%H%M).sql.gz
```
