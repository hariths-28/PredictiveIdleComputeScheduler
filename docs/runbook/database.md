# Database setup and migrations

IdleGrid uses MySQL 8 on the coordinator. The Dispatcher connects to the `idlegrid` database using
`IDLEGRID_DB_URL`; workers do not connect directly to MySQL. Do not put credentials in this file or in
source code.

## Create the Optuna database

Optuna uses a separate, empty database on the same MySQL server. In MySQL Workbench, run this as an
account allowed to create databases:

```sql
CREATE DATABASE IF NOT EXISTS idlegrid_optuna
  CHARACTER SET utf8mb4;
```

The account in `IDLEGRID_DB_URL` needs all privileges on both databases:

```sql
CREATE DATABASE IF NOT EXISTS idlegrid CHARACTER SET utf8mb4;
CREATE USER IF NOT EXISTS 'idlegrid'@'localhost' IDENTIFIED BY '<password>';
GRANT ALL ON idlegrid.* TO 'idlegrid'@'localhost';
GRANT ALL ON idlegrid_optuna.* TO 'idlegrid'@'localhost';
```

The dispatcher finds `idlegrid_optuna` by itself when it is on the same server with the same login.
Set `IDLEGRID_OPTUNA_DB_URL` only if it is somewhere else.

## Configure the application database

Set `IDLEGRID_DB_URL` in the environment to a SQLAlchemy URL for the `idlegrid` database, for example:

```text
mysql+pymysql://idlegrid:<password>@127.0.0.1:3306/idlegrid
```

In PowerShell, set it for the current terminal session without writing the credential to a config file:

```powershell
$env:IDLEGRID_DB_URL = 'mysql+pymysql://idlegrid:<password>@127.0.0.1:3306/idlegrid'
```

If the password contains URL-reserved characters, URL-encode it before placing it in the URL.

## Apply migrations

`idlegrid-dispatcher` does this by itself when it starts. To do it by hand:

From the repository root, after installing the Dispatcher dependencies, run:

```powershell
python -m idlegrid.db.migrate
```

The runner applies `idlegrid/db/migrations/NNNN_*.sql` in filename order and records each successful
migration in `schema_migrations`. Re-running the command reports that the schema is up to date. To
override the environment URL for one invocation, pass `--db-url` followed by the database URL.

Never edit an applied migration. Add a new numbered SQL file for later schema changes.

## Users

Everyone who shares a laptop or submits jobs needs a token. It is printed once and stored only as a hash.

```bash
python -m idlegrid.db.admin create-user --name Harith --admin
python -m idlegrid.db.admin create-user --name Arya
python -m idlegrid.db.admin rotate-token --name Arya     # if it was lost or leaked
python -m idlegrid.db.admin list-users
```

A replaced token can still work for up to a minute, because the dispatcher remembers checked tokens that long.

## Export data for analysis

```bash
python -m idlegrid.db.export usage --from 2026-12-01 --to 2027-01-01 --out usage.csv --pseudonymise
```

`usage` can also be `jobs`, `attempts` or `events`. `--pseudonymise` replaces laptop IDs by N1, N2, and so on.
