# First administrator setup

A fresh persistent database has no administrator until one is created.

For a hosted deployment without an interactive server terminal:

1. Generate a random 32-byte token (64 hexadecimal characters) using a trusted password manager or secure random generator.
2. Set it as the Railway service variable `INITIAL_ADMIN_SETUP_TOKEN`. Do not put the token in GitHub, source files, or public messages.
3. Deploy the application.
4. Open `https://YOUR-APP/admin/setup#YOUR_TOKEN`. The part after `#` is a browser fragment; the browser fills the one-time key field locally and removes the fragment from the address bar. The fragment is not sent in the HTTP request.
5. Choose an administrator username and a strong password of at least 12 characters.
6. After the first administrator is created, `/admin/setup` returns 404 even if the Railway variable remains set. Remove `INITIAL_ADMIN_SETUP_TOKEN` from Railway Variables after setup to revoke the temporary capability completely.

The endpoint is rate-limited, requires a matching token, uses the application's CSRF protection, hashes the password, and returns no-store/no-referrer headers. It only works while the admin table is empty. Normal local development can continue to use `flask --app run.py create-admin`.
