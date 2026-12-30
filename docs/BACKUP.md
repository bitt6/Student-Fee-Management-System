# Encrypted Google Drive backups

The web service now creates a Google Drive backup after every successful database write made by the application. SQLAlchemy detects committed inserts, updates and deletes automatically, so student additions/edits, fee and payment changes, routine changes, library topics and other saved admin data are covered without adding backup calls to each route. A 3-second debounce combines rapid consecutive writes into one snapshot. A durable marker on the Railway volume lets the worker retry after a restart or upload failure.

Each backup:

1. Copies the SQLite database with the online backup API (safe while the app is in use).
2. Checks the copy (`integrity_check`, foreign keys and required tables).
3. Mirrors every active Learning Library object from Cloudflare R2 to Google Drive, encrypting each file with AES-256-GCM. Existing archived files are not uploaded again.
4. Encrypts the database snapshot with AES-256-GCM.
5. Uploads the database snapshot with rclone, downloads it again and compares SHA-256 checksums.
6. Keeps the newest backup point from each of the last 300 dates (roughly 10 months). Multiple edits on the same date leave that date's latest snapshot.

A failed run is attempted 4 times (waiting 30 s, 2 min and 5 min), then again an hour later. A lock file stops two backups or restores from running at once. A database with no admin, students or fees is never uploaded.

**Limits**

- The backup runs after a successful database commit, not at a scheduled hour. The web service and its worker must be running long enough to finish the upload; a durable pending marker is retried after restarts.
- Nothing sends you an alert when a backup fails. Check `status` and Railway logs from time to time.
- Encrypted copies of Learning Library files are append-only in Drive so a deleted R2 file can still be restored. This asset archive can grow as lectures/PDFs are uploaded; it is not automatically pruned.
- Older backups created before this event-driven change contain database snapshots only. The first successful new backup mirrors all Learning Library files that are still present in R2.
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

## 5. Event-driven operation

No GitHub wake-up workflow or time-based backup schedule is required. After a successful database commit, the application writes a pending marker to the Railway volume. The worker sees it, waits 3 seconds to combine rapid updates, then backs up the database and any R2 learning files referenced by that database.

The worker retries failed uploads and retains the pending marker until a backup succeeds. The app must have `BACKUP_ENABLED=true`, the OAuth token, the encryption key and R2 credentials configured. A missing/expired Drive token prevents both the database and R2 asset backup from being marked successful.

## 6. Check that it works

For a manual run or restore drill, an operator can use [`railway ssh`](https://docs.railway.com/cli/ssh). Normal backups are triggered automatically after committed application changes. The database upload is downloaded again and compared by SHA-256; R2 learning files are encrypted and transferred as separate objects.

```bash
cd /app
.venv/bin/python -m backup run      # back up now
.venv/bin/python -m backup list     # files on Google Drive
.venv/bin/python -m backup status   # last success and last error
.venv/bin/python -m backup restore --target /tmp/check.db   # test a restore without touching the app
rm /tmp/check.db
```

Run the test restore after setup. A restore into the live database also restores every Learning Library object referenced by that snapshot to R2; it requires working R2 credentials. A restore using `--target /tmp/check.db` checks only the database snapshot and does not change R2. Logs appear in Railway deploy logs (lines containing `[backup]`) and `/app/instance/backups/backup.log`.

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
