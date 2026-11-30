# N9 deployment

This directory runs the upstream 20.6.1 unified image with a dedicated
PostgreSQL 16 database. Use `deployment.env.example` to prepare a private
environment file outside Git. Generate independent database and JWT secrets.

```sh
docker compose --env-file ~/.config/opencons/deployment.env -f deploy/n9/compose.yml config --quiet
docker compose --env-file ~/.config/opencons/deployment.env -f deploy/n9/compose.yml up -d --wait
```

Keep the ERP bound to loopback for the first administrator registration. Use
the application registration form or its normal registration endpoint. Enable
OIDC after registering the confidential client in Authelia. Set the exact
`/auth/oidc/callback` URI for the chosen public URL, require PKCE S256 and use
`client_secret_post`. Provision ERP users with their Authelia email before
they sign in. Publish the origin only after the connector's source address is
allowed and all other LAN sources are blocked.

For a connector on a separate host, keep the ERP on loopback. Set
`ORIGIN_LISTEN` to the private LAN address and port, and `ORIGIN_CONNECTOR` to
the connector's source IP. Add `-f deploy/n9/origin.compose.yml` after the
base Compose file to start the LAN proxy, then point ingress to that proxy.

## OpenCons authentication image

Build the frontend from the same checkout before building the image:

```sh
(cd frontend && npm ci --ignore-scripts --no-audit --no-fund && npm run build)
docker build -f deploy/n9/Dockerfile -t opencons:n9-auth .
```

Select the image with `OPENCONS_IMAGE`. Set `OE_REGISTRATION_MODE=admin-approve`
to show email registration and place new accounts in the administrator's review
queue. Set `OIDC_REQUIRE_LINK=true` to require explicit N9 account linking from
Settings. Keep the Authelia redirect URI equal to the public frontend URL plus
`/auth/oidc/callback`.

## Backup and recovery

`backup.py` requires Paramiko and the N9 SSH credential file. It stops the app
briefly to capture a consistent database and data-volume pair, then starts it
before uploading over SFTP. Use a backup directory owned by the backup account with mode 0700. Uploads set mode 0600 before writing data. Run with a lock in
the scheduler and keep 14 daily archives.

To restore, extract `database.dump` and `data.tar.gz` from one backup. For a
restore drill use a separate Compose project, port and volumes. Start only
PostgreSQL, run `pg_restore --exit-on-error --no-owner` into the empty database
and extract the data tarball into the matching `/data` volume. Start the app
using the matching image and verify the health endpoint and restored records.
