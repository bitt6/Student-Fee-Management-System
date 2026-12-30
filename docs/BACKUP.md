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

1. Open <https://console.cloud.google.com> and select the existing project that already has the Drive API and Google Auth Platform app. Do not add a billing account.
2. **APIs & Services → Library**: enable **Google Drive API**.
3. **Google Auth Platform → Branding**: enter an app name and your email address. Choose audience **External**.
4. **Data Access → Add or remove scopes**: add only `https://www.googleapis.com/auth/drive.file`. With it, rclone can see only files it created itself.
5. **Audience → Publish app**, and confirm. In "Testing" mode the authorization expires after 7 days and backups stop. If the button is greyed out, Google wants a homepage URL and a privacy policy URL under **Branding** first.
6. **Clients → Create client → Web application**. Add this exact **Authorized redirect URI**:

   `https://developers.google.com/oauthplayground`

   Copy the new Web client ID and secret. Leave Authorized JavaScript origins empty.

More detail: <https://rclone.org/drive/#making-your-own-client-id>

### 3b. Get the token in a browser (no Termux)

1. Open the official [Google OAuth 2.0 Playground](https://developers.google.com/oauthplayground/).
2. Open its settings (gear icon). Keep **OAuth flow: Server-side**, **OAuth endpoints: Google**, **Access type: Offline**, and **Force prompt: Consent Screen**.
3. Tick **Use your own OAuth credentials** and enter the **Web application** client ID and secret from 3a. The Playground says these credentials are sent to Google's Playground server to proxy the request, but are not logged. Use this only if you are comfortable with that.
4. In Step 1, enter this exact scope and click **Authorize APIs**:

   `https://www.googleapis.com/auth/drive.file`

5. Choose the Google account that should hold the backups and approve access.
6. In Step 2, click **Exchange authorization code for tokens**. Copy the **Access token** and **Refresh token**. Never share either token in chat, screenshots or GitHub.
7. In Railway, set `RCLONE_CONFIG_GDRIVE_TOKEN` to one JSON value in this shape (replace the two placeholders with the tokens from Step 2):

   ```json
   {"access_token":"ACCESS_TOKEN","token_type":"Bearer","refresh_token":"REFRESH_TOKEN","expiry":"2000-01-01T00:00:00Z"}
   ```

   The old expiry intentionally makes rclone refresh the short-lived access token using the refresh token. Keep the JSON on one line.

**Important:** use the same Web client ID and secret in Railway as in the Playground. The `drive.file` scope only exposes files created by that OAuth client. A different client ID cannot see the old test folder, so this setup uses a separate folder named `Student-Fee-Backups-Automatic`. The old folder can be left alone.

## 4. Set Railway variables

In the web service's **Variables** tab:

| Variable | Value |
|---|---|
| `BACKUP_ENABLED` | Keep `false` until the OAuth token and encryption key are set; then change to `true` for the first controlled backup test |
| `BACKUP_ENCRYPTION_KEY` | the key from step 2 |
| `RCLONE_CONFIG_GDRIVE_TYPE` | `drive` |
| `RCLONE_CONFIG_GDRIVE_SCOPE` | `drive.file` |
| `RCLONE_CONFIG_GDRIVE_CLIENT_ID` | from 3a |
| `RCLONE_CONFIG_GDRIVE_CLIENT_SECRET` | from 3a |
| `RCLONE_CONFIG_GDRIVE_TOKEN` | the whole `{...}` from 3b |
| `BACKUP_REMOTE` | `gdrive:Student-Fee-Backups-Automatic` |

Enable backups in one environment only. A second environment using the same folder would mix its data into your backups.

`railpack.json` installs rclone during the build, and `gunicorn.conf.py` starts the scheduler with the web server. The start command does not change.

## 5. Wake the app daily for the 10-day scheduler

The workflow file `.github/workflows/backup-wake.yml` is already on `main`. GitHub Actions requests the app's health endpoint daily at 02:02 IST. It uses the current Railway public URL directly, so no GitHub secret or repository variable is required. The Flask scheduler uploads only when its 10-day interval is due.

The workflow also supports `workflow_dispatch`, so it can be started manually from the Actions tab. GitHub runs scheduled workflows from the default branch only, and disables them in a public repository after 60 days without repository activity; re-enable it on the **Actions** tab.

## 6. Check that it works

For a manual run or restore drill, an operator can use [`railway ssh`](https://docs.railway.com/cli/ssh). This terminal step is optional for normal scheduled backups; the running app automatically checks the uploaded file by downloading it again and comparing SHA-256 checksums.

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
