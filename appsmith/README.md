# AppSmith MES: data on the host

The MES app (http://localhost:8081, application `6b052824bf901dfb3528487d`)
keeps all its state in `/appsmith-stacks`. `docker-compose.yml` bind-mounts that
path to `appsmith/appsmith-data/` in this repository, so the data survives
container restarts, Docker restarts and container recreation.

`appsmith-data/`, backups and `.env` are git-ignored. Do not commit them:
`appsmith-data/configuration/docker.env` holds the encryption salt and password
for every saved datasource credential.

## One-time migration from the existing container

Run from this `appsmith/` folder. Nothing below deletes the old container or
its volume. It is stopped and renamed so you can roll back.

1. Inspect the current container. Note its name, image, ports and `APPSMITH_*`
   env vars:

   ```bash
   docker ps -a --filter publish=8081
   docker inspect <old-name> --format '{{.Config.Image}}'
   docker inspect <old-name> --format '{{json .Mounts}}'
   docker inspect <old-name> --format '{{range .Config.Env}}{{println .}}{{end}}' | grep '^APPSMITH_'
   ```

2. Create `appsmith/.env` (git-ignored) holding the exact image and any
   `APPSMITH_*` lines from step 1:

   ```
   APPSMITH_IMAGE=appsmith/appsmith-ce:<same tag as the old container>
   ```

3. Stop the old container and keep it under a new name. This frees the name and
   port 8081:

   ```bash
   docker stop <old-name>
   docker rename <old-name> appsmith-old
   ```

4. Back up `/appsmith-stacks` to a tarball outside the repository. This works
   whether the old container used a named volume, an anonymous volume or a bind
   mount:

   ```bash
   docker run --rm --volumes-from appsmith-old -v "$PWD/../..":/out alpine \
     tar czf /out/appsmith-backup-$(date +%Y%m%d).tgz -C /appsmith-stacks .
   ```

   PowerShell: replace `"$PWD/../.."` with `"${PWD}\..\.."` and
   `$(date +%Y%m%d)` with `$(Get-Date -Format yyyyMMdd)`.

5. Restore the backup into the host folder. This also checks that the backup is
   readable:

   ```bash
   mkdir appsmith-data
   docker run --rm -v "$PWD/../..":/in -v "$PWD/appsmith-data":/dst alpine \
     tar xzf /in/appsmith-backup-<date>.tgz -C /dst
   ```

6. Start the new container and wait for it to report healthy (1 to 3 minutes):

   ```bash
   docker compose -p mes_appsmith up -d
   docker compose -p mes_appsmith ps
   ```

   If `up -d` hangs on Windows Docker Desktop, run
   `docker compose -p mes_appsmith create` and then
   `docker compose -p mes_appsmith start`.

7. Verify: open
   http://localhost:8081/applications/6b052824bf901dfb3528487d/pages/6b065bcabf901dfb352848ca
   and check that the pages and data are there. Then restart the container and
   check again:

   ```bash
   docker compose -p mes_appsmith restart
   ```

**Roll back:** `docker compose -p mes_appsmith stop`, then
`docker start appsmith-old`.

**Clean up:** once the new container has been running correctly for a while,
you can remove `appsmith-old` and its volume. This is irreversible, so keep the
tarball.

## Backing up the data folder

Stop the container first so the embedded MongoDB is consistent, archive the
folder, then start the container again. On Linux the files are owned by root,
so the `tar` line may need `sudo`:

```bash
docker compose -p mes_appsmith stop
tar czf ../../appsmith-backup-$(date +%Y%m%d).tgz -C appsmith-data .
docker compose -p mes_appsmith start
```

For a backup without downtime, use AppSmith's own tool:
`docker exec mes-appsmith appsmithctl backup`. It writes the backup to
`appsmith-data/data/backup/`.

To restore, stop the container, empty `appsmith-data/`, extract the tarball
into it and start the container again.

## Notes

- Windows with the WSL2 backend: if the embedded MongoDB is slow or fails to
  start on the bind mount, clone the repository inside the WSL filesystem
  (for example `\\wsl$\Ubuntu\home\<you>\`) rather than on `C:\`.
- To upgrade AppSmith, take a backup, change `APPSMITH_IMAGE` in `.env`, then
  run `docker compose -p mes_appsmith up -d`.
