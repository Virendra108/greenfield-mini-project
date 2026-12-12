# Deploying Greenfield to the cloud

The app runs on **Streamlit Community Cloud** and reads a **MySQL database on
Aiven** (free plan). Both are free and need no credit card. About 30 minutes
the first time.

```
browser ──► Streamlit Community Cloud ──(TLS)──► Aiven for MySQL
            app/streamlit_app.py                 gf_oltp + gf_dw
            secrets: DB_* values                 login: greenfield_app (limited)
```

Nothing secret is stored in the repository: the database password and the
certificate live only in your local `.env` (git-ignored) and in the app's
Secrets box on Streamlit Cloud.

---

## 1. Create the MySQL service on Aiven

1. Sign up at <https://aiven.io> and create a project.
2. **Create service → MySQL → Free plan.** Pick a region close to you
   (Streamlit Cloud runs in the US, so a US region keeps the app fastest).
3. Wait until the service shows **Running** (a few minutes).
4. On the service **Overview** page note the **Host**, **Port**, **User**
   (`avnadmin`) and **Password**, and download the **CA certificate**
   (`ca.pem`). Save it outside the repo, e.g. `C:\certs\aiven-ca.pem`.

> The free plan has 1 GB of storage. The loaded database uses about 160 MB
> (staging is emptied after the load). Free services that are not used for
> a long time may be powered off by Aiven; power it on again from the console.

## 2. Load the database from your PC

The tables, procedures and data are built from your machine with the normal
scripts, pointed at Aiven. Generate the CSVs first if `data/processed` is empty:

```powershell
python scripts/generate_dataset.py
```

Point the scripts at Aiven **for this terminal only** (your `.env` for the
local database stays as it is):

```powershell
$env:DB_HOST = "<host from Aiven>"
$env:DB_PORT = "<port from Aiven>"
$env:DB_USER = "avnadmin"
$env:DB_PASSWORD = "<avnadmin password>"
$env:DB_SSL = "true"
$env:DB_SSL_CA = "C:\certs\aiven-ca.pem"
```

Check the connection, then build everything (about 3–5 minutes over the
internet). `--app-user` also creates the limited login the app will use; you
are asked for its password.

```powershell
python scripts/setup_database.py --check
python scripts/setup_database.py --app-user greenfield_app
```

The run ends with `data quality checks: all passed` and the size per schema.
What it did:

| Step | |
|---|---|
| 1 | created `gf_staging`, `gf_oltp`, `gf_dw` |
| 2–3 | tables, stored procedures, views and `app_users` (the same SQL files as locally) |
| 4–5 | loaded the CSVs and ran the ETL and the 11 checks |
| 6 | emptied staging to save space |
| 7 | `greenfield_app` may only read and write data and run the procedures (no `DROP`, no staging) |

Create the first administrator of the app (in the same terminal):

```powershell
python scripts/create_user.py --username admin --full-name "Your Name" --role admin
```

Close the terminal afterwards so the `avnadmin` password is gone from it.

## 3. Deploy the app on Streamlit Community Cloud

1. Sign in at <https://share.streamlit.io> with the GitHub account that can see
   the repository.
2. **Create app → Deploy a public app from GitHub**:
   - Repository: `Virendra108/greenfield-mini-project`
   - Branch: `main`
   - Main file path: `app/streamlit_app.py`
   - App URL: pick a name, e.g. `greenfield-hr`
3. **Advanced settings**:
   - Python version: **3.12**
   - Secrets: paste the block below with your values. The certificate is the
     content of `ca.pem` (open it in Notepad and copy everything).

```toml
DB_HOST = "<host from Aiven>"
DB_PORT = "<port from Aiven>"
DB_USER = "greenfield_app"
DB_PASSWORD = "<password you chose for greenfield_app>"
DB_SSL = "true"
DB_SSL_CA_PEM = """
-----BEGIN CERTIFICATE-----
...
-----END CERTIFICATE-----
"""
```

4. **Deploy.** The first start installs `requirements.txt` (2–3 minutes),
   then the sign-in page appears. Sign in as `admin`.
5. Create accounts for the team on **Admin → Users & roles**.

`.streamlit/secrets.toml.example` holds the same template.

## 4. After deploying

| Task | How |
|---|---|
| Update the app | merge into `main`; Streamlit Cloud redeploys by itself |
| Change a secret | app menu **⋮ → Settings → Secrets**, then *Reboot app* |
| Someone is locked out | an admin resets the password on **Users & roles**, or `create_user.py --reset-password` |
| App shows *Can't connect to the database* | Aiven service powered off or password changed: check the Aiven console and the Secrets |
| Reload all data from scratch | `setup_database.py --fresh --app-user greenfield_app` with the Aiven `$env:` values (deletes the HR data; accounts are kept) |
| Watch the logs | **Manage app** (bottom right of the app) on Streamlit Cloud |

## Security notes

- Passwords are stored as salted scrypt hashes; 5 wrong passwords lock an
  account for 15 minutes. Sessions end after 30 minutes without activity, and
  reloading the browser tab signs you out (sessions are kept in memory only).
- Every page checks the role itself, so hiding a page from the menu is not the
  only protection. Role changes and deactivation apply on the user's next click.
- The app connects with `greenfield_app`, which can't drop or alter tables.
  The stored procedures (warehouse refresh) run with the rights of the account
  that installed them.
- All traffic to Aiven is encrypted, and with the CA certificate the server's
  identity is checked as well.
