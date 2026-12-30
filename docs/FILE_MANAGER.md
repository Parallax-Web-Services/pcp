# File manager

On the Ubuntu hosting pilot, open **Sites → a prepared domain → File manager**. The first file for an empty site must be `index.html` or `index.php`. For an existing site, the starting folder is the active release’s document root, one of `public`, `public_html` or `httpdocs`.

## Access

Operators can manage files. To delegate access, open **Clients**, select the same domain under **Hosting** and **File manager**, and save. Existing hosting and Infinity permissions grant no file access on their own. Remove the file grant to revoke access on the next request.

Grants follow the hosting record when an operator changes the primary domain. Archiving pauses access until the site is restored. Deleting the site removes its grants, even if the domain is added again later.

Grant this permission only to someone trusted to deploy code. A user who publishes PHP can act with the application’s permissions, including access to its database. The browser excludes hidden paths, `wp-config.php`, symbolic links and shared uploads. These exclusions protect the file interface and cannot isolate a developer from the application they control.

## Use the browser

- Select a folder to enter it, use the folder path to go back, or search by name in the current folder.
- **New file**, **New folder** and **Upload** create entries. New names cannot overwrite existing ones. For a new site, publishing the first index creates the initial release.
- Select a text file to edit it. Save publishes immediately. Use the download icon to retrieve a file as an attachment.
- Under **Actions**, copy a file or move a file or folder by entering a path relative to the website root. The destination directory must exist. To rename an item, keep its folder and change its name.
- Deletion requires confirmation. Only individual files and empty directories can be removed. The website must keep an index and all enabled scheduled entry points.
- The text editor accepts UTF-8 up to 256 KiB. The installed pilot supports uploads up to 4 MiB and downloads or copies up to 8 MiB. Local PHP and proxy limits may be lower. Use the existing deployment workflow for larger files or bulk changes.

## Publication and rollback

Each change builds a new release on the host and switches the active link. Unchanged files share storage through hard links. A new file replaces the edited entry in the staged release. The host keeps previous code intact. A stale edit is refused and the response includes the submitted text for recovery.

Open **Deployments → Site releases** and select **Activate release** beside the previous ID to roll back code. This leaves database changes and shared uploads in place. File edits do not create upstream Git commits. Reconcile them in the source repository before the next Git deployment. Each release consumes directory entries and disk space. There is no automatic release pruning.

## Installation and checks

Update the Laravel dashboard, database migrations and pilot host files together using the [pilot installer](LEGACY_PILOT.md). The file manager uses the existing local operations socket. It is unavailable in native Aperture mode and on the December 14 archive without an upgrade.

Run `/usr/bin/python3 -m unittest discover -s tests -p test_sitefiles.py` with the dashboard dependencies installed. The tests use temporary sites, a loopback dashboard and a disposable Unix socket. They cover publication, rollback, WordPress link handling, path restrictions, permission revocation, CSRF and stale changes.
