# Install WhatToPack on Proxmox

You get a small container that runs the app, a private address your family can open on
their phones, and a nightly backup. Nothing is open to the internet, unless you choose to invite
friends in step 6.

Steps 1 to 5 were done once on Proxmox 9.3 with Debian 13, mostly with commands instead of the web
page, so a screen may look a little different. Setting the time zone, inviting others and step 6 were
not tried there. The installer was also tested on Ubuntu 24.04.

## 1. Make the container

In the Proxmox web page:

1. Pick your storage (often `local`) > **CT Templates** > **Templates**, and download the
   newest `debian-13-standard`.
2. Click **Create CT** and fill in:
   - Hostname: `whattopack`. This becomes the first part of the web address.
   - Password: choose one. You need it to sign in to the container's console.
   - Keep **Unprivileged container** and **Nesting** ticked.
   - Disk 8 GB, 1 core, memory 1024 MB
   - Network: IPv4 **DHCP**
3. Do not start it yet. Open the container > **Resources** > **Add** > **Device Passthrough**,
   and enter `/dev/net/tun`. Tailscale needs this.
4. Under **Options**, turn on **Start at boot**. Then start the container.

## 2. Install the app

Open the container's **Console** and sign in as `root`. If you did not set a password, open the
**Shell** of the Proxmox machine instead and run `pct enter NUMBER`, with the container's number.

Set your time zone first. The container starts on UTC, and then the app's "today" changes at the
wrong hour.

```bash
timedatectl set-timezone Europe/Brussels
```

Then run:

```bash
apt-get update && apt-get install -y git curl
```

```bash
git clone https://github.com/brechtopstaele/WhatToPack.git /opt/whattopack
```

```bash
bash /opt/whattopack/deploy/install.sh
```

It ends with "WhatToPack is running." Warnings about `locale` do no harm. The app only
listens inside the container; the next step makes it reachable.

## 3. Make it reachable with Tailscale

[Tailscale](https://tailscale.com/) is a private network between your devices. The free plan
is for up to 6 users.

In the container:

```bash
curl -fsSL https://tailscale.com/install.sh | sh
```

```bash
tailscale up
```

Open the link it shows and sign in. Then:

```bash
tailscale serve --bg 8000
```

The first time, this may show a link to turn on HTTPS for your network. Open it and agree, but
leave Funnel off if the page offers it. Then run the command again. Certificates are
listed publicly, so the name of the machine and of your Tailscale network can be seen by others. The
app itself cannot.

It answers with your address, like `https://whattopack.your-network.ts.net`. It keeps working
after a restart. The first visit can time out while the certificate is made; try again after a
minute.

In the [Tailscale admin page](https://login.tailscale.com/admin/machines), open the menu of
`whattopack` and choose **Disable key expiry**. Otherwise the app drops off the network after a
few months.

## 4. Make the accounts

1. Install Tailscale on your phone or computer and sign in to the same network.
2. Open your address. Make the first account straight away: whoever does so manages the household.
3. Add everyone who travels under **Personen**.
4. Invite the others to your Tailscale network, from the **Users** page of the admin page, and
   have them install Tailscale.
5. In WhatToPack, go to **Account** > **Iemand uitnodigen voor dit gezin** and send them the link.

On a phone, "Add to Home Screen" in the browser menu gives the app its own icon.

## 5. Back it up, and test it once

1. In Proxmox, go to **Datacenter** > **Backup** > **Add**. Choose a storage, a time at night and
   this container. Under **Retention**, keep for example 7 daily and 4 weekly backups. Preferably
   use a storage on another disk or machine.
2. Select the job and click **Run now**. If it fails with "Permission denied", see below.
3. Test a restore: open the storage > **Backups**, select the backup and click **Restore**. Choose
   a new container number and leave **Start after restore** off.
4. Remove the network device of the restored container before you start it. Otherwise two
   machines use the same Tailscale identity.
5. Start it, open its console and run the command below. It should print the number of trips.
   Then delete the restored container.

```bash
/opt/whattopack/.venv/bin/python -c "import sqlite3; print(sqlite3.connect('/var/lib/whattopack/packpal.sqlite').execute('select count(*) from trip').fetchone()[0])"
```

**"Permission denied" on a NAS:** Proxmox makes a small temporary folder on the backup storage, and
a NAS can refuse an unprivileged container access to it. Virtual machines do not have this problem.
Keep only that folder on the Proxmox machine; the backup itself still goes to the NAS. In the
**Shell** of the Proxmox machine, find the `id` of the job:

```bash
cat /etc/pve/jobs.cfg
```

It is the part after `vzdump:`. Put it in place of `JOB_ID`, then run the job again:

```bash
pvesh set /cluster/backup/JOB_ID --tmpdir /var/tmp
```

## 6. Invite friends (optional)

Friends do not need Tailscale if you turn on [Tailscale Funnel](https://tailscale.com/docs/features/tailscale-funnel).
**This puts the sign-in page on the internet.** First check that:

- you made the first account (step 4)
- you updated to the newest version (see Later)
- everyone uses a password they use nowhere else

In the container:

```bash
tailscale funnel --bg 8000
```

The first time, open the link it shows and agree. The address stays the same, for your family too.
It can take a few minutes before it works for others.

In WhatToPack, go to **Account** > **Een ander gezin uitnodigen** and send the link. Your friend makes
an account and can invite their own household. They have their own trips, people and rules. You only
see the names on their accounts, although you could read everything as the owner of the machine.

After 20 wrong passwords for one name or from one address, signing in is refused for 15 minutes.
Who is already signed in is not affected.

To close it again for everyone outside your Tailscale network:

```bash
tailscale serve --bg 8000
```

Check it with `tailscale serve status`: it should not mention "Funnel on".

## Later

**Update** to the newest version. This first copies the database to
`/var/lib/whattopack/before-update`.

```bash
bash /opt/whattopack/deploy/install.sh
```

**Update automatically** every night around 04:00 on the container's clock, if you want. Turn it on
once, in the container:

```bash
systemctl link /opt/whattopack/deploy/whattopack-update.service
```

```bash
systemctl enable --now /opt/whattopack/deploy/whattopack-update.timer
```

It only installs a version whose tests passed on GitHub. If the new version does not start, it puts
the previous version and the database copy from just before the update back. That version is then
skipped until there is a newer one. Everything that reaches `main` is installed as administrator of
the container, so protect your GitHub account with two-step sign-in. Debian and Tailscale are not updated.

See what it did, update right away, or turn it off:

```bash
journalctl -u whattopack-update -n 50
```

```bash
systemctl start whattopack-update
```

```bash
systemctl disable --now whattopack-update.timer
```

**Forgotten password?** You make a new link for others on the Account page. For your own account:

```bash
cd /opt/whattopack && runuser -u whattopack -- env WHATTOPACK_DATA=/var/lib/whattopack .venv/bin/flask --app app reset-link YOUR_NAME
```

**Something wrong?** See what the app reported:

```bash
journalctl -u whattopack -n 50
```

**Settings** are in `/etc/whattopack.env`; the README lists them. After a change:

```bash
systemctl restart whattopack
```

**Tailscale does not start** and mentions `tun`: some Proxmox versions do not pass the device on.
Remove it from Resources, add these two lines to `/etc/pve/lxc/NUMBER.conf` on the Proxmox machine
itself, and stop and start the container.

```
lxc.cgroup2.devices.allow: c 10:200 rwm
lxc.mount.entry: /dev/net/tun dev/net/tun none bind,create=file
```
