# Sao lưu: set up, check, restore

What and why: [system design 5.10](system-design.md), [ADR 0006](adr/0006-sao-luu-khoa-ngoai-may-chu.md).
Never paste a private key or an access key into chat, Telegram or git.

## Set up (once)

**1. The key pair, on the Mac**

```sh
brew install age
age-keygen -pq=false -o ~/backup-key.txt
```

`-pq=false` matters: without it `age` makes a newer kind of key (`age1pq1…`) that the bot cannot use yet.
The command prints the public key, `age1…` (about 60 characters). Then:

- store the whole content of `~/backup-key.txt` in the password manager, and one copy offline (paper or a USB stick);
- check that both can be read, then delete the file: `rm ~/backup-key.txt`.

Without the private key no Sao lưu can be opened, by anyone.

**2. The bucket, in the Cloudflare dashboard**

- R2 Object Storage → create a bucket, for example `financial-advisor-backups`. Keep public access off. Add no lifecycle rule that deletes objects: the bot removes old ones itself.
- R2 → Manage API tokens → create a token with **Object Read & Write**, for **that bucket only**, with no expiry date. Cloudflare shows the access key ID, the secret access key and the endpoint once.

**3. The settings, in Coolify**

| Name | Value |
|---|---|
| `BACKUP_R2_ENDPOINT` | `https://<account>.r2.cloudflarestorage.com` |
| `BACKUP_R2_BUCKET` | the bucket's name |
| `BACKUP_R2_ACCESS_KEY_ID` | from Cloudflare |
| `BACKUP_R2_SECRET_ACCESS_KEY` | from Cloudflare |
| `BACKUP_AGE_PUBLIC_KEY` | the public key, `age1…` |

Redeploy. Within a few minutes Cài đặt on the web shows the first Sao lưu. If a setting is missing or wrong, it is named there and the bot runs without backups.

## What the bot does

- A Sao lưu every night at 03:00, kept 30 days. A missed one is made up; a failed one is tried again every hour.
- One Telegram message after 2 days without a good one, and one when it works again.
- Before a release that changes the database it makes one first (`…-before-update.db.age`). If that fails, the bot changes nothing, serves nothing, says so in Telegram and tries again every 5 minutes. To skip the backup on purpose, remove the five settings in Coolify and redeploy.
- `/xoadulieu` erases them all.

## Try a restore (now, then every 3 months)

1. Cloudflare → the bucket → `financial-advisor/` → download the newest file.
2. Put the private key from the password manager in `~/backup-key.txt`, then open the file:

   ```sh
   age -d -i ~/backup-key.txt -o ~/restored.db ~/Downloads/<the file>.db.age
   ```

   A warning about quantum computers is expected with this kind of key.

3. In this repo:

   ```sh
   uv run financial-advisor check-backup ~/restored.db
   ```

   It must say `Good`, with the date you expect and a believable number of transactions.
4. Delete the readable copy and the key: `rm ~/restored.db ~/backup-key.txt`.

## Restore for real

1. Do steps 1 to 3 above. Keep `~/restored.db`.
2. **If the server is lost:** set the bot up again with [deploy.md](deploy.md), but do not start it yet. These are not in a Sao lưu and must be entered again: all environment variables and `linked_accounts.toml`.
3. Stop the app in Coolify. Nothing may write to the database while it is replaced.
4. Copy the file to the server and put it in the data volume. The old database is kept beside it:

   ```sh
   scp ~/restored.db crm-vps:/tmp/restored.db
   ssh crm-vps
   V=$(docker volume inspect -f '{{.Mountpoint}}' uvtbo9rsz0mzimvkuwhazvly-financial-advisor-data)
   mkdir "$V/replaced" && mv "$V"/financial-advisor.db* "$V/replaced/"
   install -o 10001 -g 999 -m 600 /tmp/restored.db "$V/financial-advisor.db"
   rm /tmp/restored.db
   ```

   On a new server the volume has another name: `docker volume ls`. If there is no old database, skip the `mkdir` line.
5. Start the app. Within an hour it fetches every bank transaction since the Sao lưu (up to 90 days) and reports them. Nhập tay, corrections and answers made after the Sao lưu are lost.
6. Check `/hu` and Giao dịch, then delete `$V/replaced` on the server and `~/restored.db` and `~/backup-key.txt` on the Mac.
