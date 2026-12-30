# Infinity Builder in PCP

PCP hosts the operator interface. The Infinity module supplies the studio, site documents, private media, previews and releases. Fellowship adds church templates, sections and forms. The editor runs in PCP using the operator session. The public site renderer stays on the separate application host.

## Reopen the prepared local panel

On the OCF workstation, the private local panel has its own catalog under `.runtime/infinity-local/`. If the panel has stopped, run the following from the PCP checkout.

```sh
php -S 127.0.0.1:8740 -t public .runtime/infinity-local/router.php
```

Open [the OCF editor](http://127.0.0.1:8740/infinity/studio/ocf) and sign in as `operator` using the local `.runtime/infinity-local/operator-password` file. Keep this directory private. The review is a local copy of OCF's Iota inventory row. No host agent or transfer connection is configured for this panel.

## Local setup

Use a trusted sibling Fellowship checkout and install it following its README. Build its Vite assets with `npm run build`. The Infinity module, the Fellowship edition and the Vite build come from that checkout. Check that its SQLite database, private kits and images are available to the dashboard process. The PCP catalog and its operator accounts stay in PCP's own database.

Add these settings to the environment of a local PCP dashboard. Use absolute filesystem paths.

```sh
export PCP_INFINITY_ROOT="$(realpath ../fellowship)"
export PCP_INFINITY_OPERATOR=operator
export PCP_INFINITY_TEAM=local
export PCP_INFINITY_PUBLIC_URL=http://127.0.0.1:8788
```

Start the local dashboard using the [PCP instructions](../README.md#run-the-dashboard-locally). Use `APP_ENV=local` and bind to loopback. Open [Infinity Builder](http://127.0.0.1:8740/infinity) after signing in. The separate Fellowship server is needed for published URLs. The studio and private preview work directly in PCP.

If data lives outside the code checkout, set `PCP_INFINITY_DATA` to the directory containing `database/database.sqlite`, `private-kits/` and `storage/app/private/`. Omitting it uses the checkout. Leave the integration settings unset on hosts without a builder.

For a private installation before public hosting is connected, set `PCP_INFINITY_PUBLIC_URL` to the dashboard's HTTPS origin followed by `/infinity`. The studio then links to the signed-in release viewer at `/infinity/sites/{slug}`. It shows the selected release and its referenced media. Unpublished sites return 404. The editable draft and preview remain under `/infinity/studio/{slug}`. When a separate public renderer serves the same store, use its origin for public links.

## Set up a church and its domain

1. Choose **Infinity Builder → New Fellowship site**. Enter the church name, choose a palette and any extra pages, and add the address, contact details, gathering times and sermon link you have. The studio opens a private draft with its own media library.
2. As the configured staff operator, expand **Custom domain** during creation or choose **Assign a domain** on the project card later. Enter the primary hostname and all redirect aliases together. Only assign names the church controls. A conflict rolls back the whole assignment. Existing mappings stay protected. Church clients can publish their assigned content but cannot assign domains.
3. Use **Add to Sites** to prefill the hosting form if the assigned names are missing from the PCP directory. This is a separate catalog action. Check the draft on desktop and phone before publishing.
4. For automatic updates on a custom domain, configure a separate Fellowship renderer with `INFINITY_PUBLIC_DATA` pointing to the same directory as `PCP_INFINITY_DATA`, `INFINITY_PUBLIC_TEAM` matching the numeric Nexus team grant (for example `nexus:42`), and `INFINITY_PUBLIC_HOSTS` listing the primary name and aliases. Follow the public renderer instructions in Fellowship's README. Keep the PCP viewer on the panel's signed-in `/infinity` URL. The public-only renderer has no `/sites/{slug}` viewer.

DNS, certificates and server routing remain separate. Once connected, each request reads the selected release. Assigning a domain after publishing can immediately expose that release to visitors. Static sites such as OCF still use a separate export and refresh. Keep the live store separate from the workstation draft.

## Access and hosting

The named active staff login has administrator access to one configured workspace, including publishing. This is a direct operator grant. Standalone Nexus sign-in remains separate. The local workspace is available only on a local loopback dashboard. For a nonlocal installation the team must be an explicitly authorized `nexus:<numeric ID>` and the public application URL must use HTTPS. This integration currently supports one operator mapping, one SQLite store and the installed Fellowship edition.

Exact primary names and aliases connect a project to Sites and Parachute. For example, OCF's source inventory lists the .com host while its proposed canonical address uses .org. Both open one draft. If a source row matches multiple projects, PCP leaves it unlinked. An unhosted project appears as **Builder only**. A pending source review stays pending.

## Client accounts

As an operator, open **Clients → Add client**. Set the display name and username, then select the hosting domains and Infinity projects independently. The first screen after creation shows a temporary password once. Hand it to the client privately. They have 48 hours to sign in at the usual PCP login and choose a password of at least 12 characters. PCP does not send an email.

Hosting access covers the selected site's hosting controls, including preparation, release activation and PHP jobs where supported. Infinity access includes editing, media, previews, release history, restore and publishing for each selected project. Clients cannot create sites, manage accounts, run imports or view the server plan. Selecting a domain never grants a project by alias. A builder-only project can be assigned before it has hosting.

Open the client again to change assignments, disable or enable the login, or issue a replacement temporary password. Changes apply on the next request. Disabling or resetting invalidates existing sessions. Disabling preserves the assignments.

Deploy the updated Infinity studio module with its site filter before enabling client access in PCP. Run the PCP migrations against the panel catalog. Client permissions are stored there. Authentication records imported from the pilot without a client profile still require staff access.

**Save draft** writes to the shared Infinity store. **Publish** selects an Infinity release and can affect domains already served by that application. The builder never queues a migration, switches a PCP host release, binds an Aperture route or changes DNS. Back up the Infinity database, media and private kits together.

## Verify

Run `php tests/infinity.php ../fellowship` with the built checkout. This creates temporary databases, checks operator and tenant isolation, exercises domain matching and verifies saves and releases. The test never modifies a real workspace.

The local OCF rehearsal also uses `node scripts/browser-check.mjs 8740` with Playwright and the private operator password file in `.runtime/infinity-local/`. It opens the linked review, edits a heading without saving, checks the preview and signs out.
