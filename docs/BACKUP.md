# Encrypted Google Drive backups

The web service backs up its SQLite database every 10 days at 2:00 AM IST. The next 10-day slot is measured from the last successful backup slot; missed slots are caught up when the service wakes:

1. Copies the database with SQLite's online backup API (safe while the app is in use). The original is only read.
2. Checks the copy (`integrity_check`, foreign keys, required tables).
3. Encrypts it with AES-256-GCM.
4. Uploads it with rclone, downloads it again and compares SHA-256 checksums.
5. Only then removes old backups, keeping the newest 30 backup dates (about 300 days at this schedule).

A failed run is attempted 4 times (waiting 30 s, 2 min and 5 min), then again an hour later. A lock file stops two backups or restores from running at once. A database with no admin, students or fees is never uploaded.

**Limits**

- Railway's Free plan puts idle services to sleep, so exactly 2:00 cannot be guaranteed. The GitHub workflow in step 5 wakes the service daily just after 2:00; the app itself uploads only when its 10-day interval is due. If a due slot is missed, it catches up the next time the app is awake. GitHub may start scheduled jobs late.
- Nothing sends you an alert when a backup fails. Check `status` (step 6) from time to time.
- The database must be on a Railway volume. Without one, data is lost on every redeploy.

## 1. Attach the volume

Add a volume to the web service with mount path `/app/instance`. Do this before entering real data.

## 2. Create the encryption key

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

Save it somewhere outside Railway and GitHub, such as a password manager. **If you lose this key, no backup can ever be opened.**

## 3. Connect Google Drive

### 3a. Create your own Google OAuth client

rclone's shared client ID is being retired, so you need your own. It is free.

1. Open <https://console.cloud.google.com> and create a new project. Do not add a billing account.
2. **APIs & Services → Library**: enable **Google Drive API**.
3. **Google Auth Platform → Branding**: enter an app name and your email address. Choose audience **External**.
4. **Data Access → Add or remove scopes**: add only `https://www.googleapis.com/auth/drive.file`. With it, rclone can see only files it created itself.
5. **Audience → Publish app**, and confirm. In "Testing" mode the authorization expires after 7 days and backups stop. If the button is greyed out, Google wants a homepage URL and a privacy policy URL under **Branding** first.
6. **Clients → Create client → Desktop app**. Copy the client ID and client secret.

More detail: <https://rclone.org/drive/#making-your-own-client-id>

### 3b. Authorize rclone

Do this on your own device, not on Railway. On a computer, [install rclone](https://rclone.org/install/). On Android, install [Termux](https://f-droid.org/packages/com.termux/) and run `pkg install rclone`.

Run `rclone config` and answer:

| Prompt | Answer |
|---|---|
| New remote | `n` |
| name | `gdrive` |
| Storage | `drive` |
| client_id, client_secret | the values from 3a |
| scope | `drive.file` |
| service_account_file | leave blank |
| Edit advanced config | `n` |
| Use web browser to authenticate | `y` |
| Shared Drive (Team Drive) | `n` |

Sign in with the Google account that should hold the backups. If no browser opens, open the link rclone prints in a browser on the same device. Google may warn that the app is unverified; it is your own app.

Then run:

```bash
rclone config show gdrive
```

Copy everything after `token = `, from `{` to `}`. It gives access to your backup files: never put it in GitHub, chat or screenshots.

## 4. Set Railway variables

In the web service's **Variables** tab:

| Variable | Value |
|---|---|
| `BACKUP_ENABLED` | `true` |
| `BACKUP_ENCRYPTION_KEY` | the key from step 2 |
| `RCLONE_CONFIG_GDRIVE_TYPE` | `drive` |
| `RCLONE_CONFIG_GDRIVE_SCOPE` | `drive.file` |
| `RCLONE_CONFIG_GDRIVE_CLIENT_ID` | from 3a |
| `RCLONE_CONFIG_GDRIVE_CLIENT_SECRET` | from 3a |
| `RCLONE_CONFIG_GDRIVE_TOKEN` | the whole `{...}` from 3b |
| `BACKUP_REMOTE` (optional) | default `gdrive:student-fee-backups` |

Enable backups in one environment only. A second environment using the same folder would mix its data into your backups.

`railpack.json` installs rclone during the build, and `gunicorn.conf.py` starts the scheduler with the web server. The start command does not change.

## 5. Wake the app daily for the 10-day scheduler

First, on GitHub, choose **Add file → Create new file**, name it `.github/workflows/backup-wake.yml`, paste this and commit it to `main`. Committing to `main` redeploys the app.

```yaml
name: Wake app for backup

# Railway's Free plan puts idle services to sleep. This request, just after
# 2:00 AM IST, wakes the app so its scheduler can check whether the 10-day interval is due. It needs no secret.
# Set the repository variable APP_URL (for example https://name.up.railway.app).

on:
  schedule:
    - cron: "32 20 * * *" # 02:02 IST
  workflow_dispatch:

permissions: {}

jobs:
  wake:
    if: vars.APP_URL != ''
    runs-on: ubuntu-latest
    steps:
      - name: Request the health page
        env:
          APP_URL: ${{ vars.APP_URL }}
        run: curl --fail --silent --show-error --retry 5 --retry-all-errors --retry-delay 20 "$APP_URL/api/health"
```

Then go to **Settings → Secrets and variables → Actions → Variables → New repository variable**. Name it `APP_URL` and set it to your app's address, for example `https://your-app.up.railway.app` (no trailing slash).

GitHub runs scheduled workflows from the default branch only, and disables them in a public repository after 60 days without repository activity; re-enable it on the **Actions** tab.

## 6. Check that it works

Open a shell in the running service with [`railway ssh`](https://docs.railway.com/cli/ssh), then:

```bash
cd /app
.venv/bin/python -m backup run      # back up now
.venv/bin/python -m backup list     # files on Google Drive
.venv/bin/python -m backup status   # last success and last error
.venv/bin/python -m backup restore --target /tmp/check.db   # test a restore without touching the app
rm /tmp/check.db
```

Run the test restore after setup and then every few months. Logs appear in Railway's deploy logs (lines containing `[backup]`) and in `/app/instance/backups/backup.log`.

`run` exits with `0` on success, `2` if there was nothing to back up and `1` on failure.

## Restore into a new Railway project

You need: the GitHub repository, the Google account, the **same** `BACKUP_ENCRYPTION_KEY`, and the **same** client ID and secret (with `drive.file`, another client cannot see the old files). If the token no longer works, repeat step 3b with that client.

1. Create a new web service from the repository.
2. Add a volume at `/app/instance`.
3. Set `SECRET_KEY` and the variables from step 4, but **leave `BACKUP_ENABLED` unset**.
4. Deploy, open `railway ssh`, and run:

   ```bash
   cd /app
   .venv/bin/python -m backup list
   .venv/bin/python -m backup restore            # newest; or add a file name from the list
   .venv/bin/flask --app run.py db upgrade
   ```

5. Restart the service. Sign in and check students and fee records.
6. Set `BACKUP_ENABLED=true` and update `APP_URL` in GitHub.

`restore` refuses to overwrite a database that already has data. To replace it, add `--replace`; the previous database is first saved as `/app/instance/backups/pre-restore-<time>.db`. That copy is **not encrypted** and uses volume space, so delete it once you are satisfied.

## Common errors

| Message | Cause |
|---|---|
| `invalid_grant` | The authorization expired or was revoked. Publish the app (3a) and repeat 3b. |
| `BACKUP_ENCRYPTION_KEY must be 64 hexadecimal characters` | Variable missing or mistyped. |
| `Cannot decrypt` | Different key from the one that made the backup, or a damaged file. |
| `rclone is not installed` | The build did not use `railpack.json`. |
| Network or timeout errors | Some Railway trial accounts have restricted outbound networking. |

Deleted old backups go to the Google Drive trash, which counts against your storage until Google empties it.
