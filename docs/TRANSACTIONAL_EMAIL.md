# HEDWIG by Parallax

16 December 2026 · Proposed pilot · No traffic switched

HEDWIG would replace Mailgun for outbound application mail. Applications would submit messages through NEXUS, HEDWIG would handle delivery, and operators would monitor it in PCP.

Start with one low-volume sender on an existing Hivelocity dedicated host. Keep DigitalOcean authoritative DNS and existing inbound mail. Leave verification links, password resets and other critical messages on the working route until delivery and recovery are proven. Mailbox hosting, IMAP, webmail and bulk campaigns are separate decisions.

## Product and mail hostnames

| Hostname | Role |
| --- | --- |
| `hedwig.parallax.link` | Public product site. Keep web routing independent of the outbound mail server. |
| `hedwig.parallaxws.com` | Alpha’s outbound SMTP identity. Use this name for the sending IP’s reverse DNS (PTR) and SMTP greeting (EHLO). |

**Pilot DNS published on 16 December 2026.** DigitalOcean’s A record points `hedwig.parallaxws.com` to `66.206.17.74`, and both Hivelocity nameservers return that hostname for the IP’s PTR. Cloudflare and Quad9 confirmed the pair. Some lookups still returned older answers during the initial check. Recheck both directions before delivery tests. Leave the product domain’s wildcard and existing mailbox MX records unchanged.

Alpha used `hedwig.parallaxws.com` for a test EHLO to Gmail, Outlook and Yahoo. All three accepted it before and after STARTTLS with verified TLS 1.3. No message was sent. The pilot mail service still needs configuration and delivery testing.

## Reuse the NEXUS sending API

1. Applications submit over HTTPS to `POST /api/v1/mail/{domain}/messages` using a per-app key restricted to an exact From domain. The local NEXUS checkout already includes this route, the mail controller and a Laravel 13 transport in `packages/laravel-nexus-mail`. Older applications can call the HTTPS endpoint directly.
2. Use a separate NEXUS pilot deployment, or an explicitly scoped mailer, so a global mailer change cannot switch other customers. Set `NEXUS_MAIL_OUTBOUND_MAILER=smtp` with the pilot relay's host, port, credentials and verified TLS. Place the submitting service on a network that allows that connection. Application servers on Droplets can use the HTTPS API. Never point the NEXUS transport back at itself.
3. Run a private submission service and a durable Postfix queue on the selected dedicated host. Restrict relay access to the authenticated service, limit sending domains and rates per application, require TLS, sign with DKIM, and monitor queue age, retries and disk space. Validate rejection of unauthorized relay attempts. See [Postfix relay controls](https://www.postfix.org/SMTPD_ACCESS_README.html).
4. PCP should show domain verification, last delivery outcomes, queue health and a pause control. Keep signing keys and transport credentials on the mail host. Record message IDs and status without logging bodies, reset tokens or recipient lists.

The NEXUS endpoint currently returns a transport handoff ID. It cannot establish final delivery. Its controller and Laravel package are local untracked work in the sibling checkout. Confirm they ship before depending on them. The capture-only API suite passed 5 tests and 37 assertions. No real mail was sent.

## Select a host and authenticate the sender

[DigitalOcean DNS is free](https://docs.digitalocean.com/products/networking/dns/details/pricing/). DNS hosting is independent of the sending network. [Droplets restrict SMTP](https://docs.digitalocean.com/support/why-is-smtp-blocked/) and [Hivelocity virtual servers block port 25](https://developers.hivelocity.net/docs/vps-faq). Confirm the actual product, provider permission, a stable dedicated outbound IP and outbound TCP 25 on the proposed machine. Confirm its real egress IP, especially behind NAT. Public A records alone cannot establish these facts.

| Record or check | Owner | Pilot requirement |
| --- | --- | --- |
| A and PTR | DigitalOcean and [Hivelocity PTR management](https://www.hivelocity.net/kb/creating-ptr-rdns-records-myv-customer-portal/) | Verify that `hedwig.parallaxws.com` resolves to the actual sending IP and that the IP resolves back to that hostname. |
| SPF | DigitalOcean | Authorize the new sending IP for the envelope sender. Keep one SPF policy per name and retain any active senders during overlap. |
| DKIM | Mail host and DigitalOcean | Generate keys on the signer. Publish only the selector's public key. Verify an aligned signature at the receiving mailbox. |
| DMARC | DigitalOcean | Check the existing policy first. Preserve any stricter policy. Verify alignment and watch aggregate reports. |
| Bounces | Mail service and DNS operator | Use a dedicated return path with working routing for delivery failures. Leave ordinary mailbox MX records unchanged. |
| Reputation | Operator | Review the actual sending IP, blocklists, prior use and recipient-provider feedback. A valid PTR or an empty lookup cannot establish inbox placement. |

Use [Google sender requirements](https://support.google.com/a/answer/81126?hl=en) and [Yahoo sender practices](https://senders.yahooinc.com/best-practices/) as acceptance criteria. Keep promotional mail separate and support unsubscribe requirements before including subscription traffic.

## Cutover and rollback

- **Inventory usage.** Check the last billing cycle, sending domains, volumes, message types, bounces, complaints and cost. Check production settings and provider logs. Several Laravel projects default to Mailgun SMTP in source, which does not prove active use. Inventory API calls, SMTP, webhooks, tracking, inbound routes and application-specific templates separately.
- **Preserve recipient protections.** Import hard bounces, complaints and unsubscribe suppressions before migration. Consume asynchronous failures and complaint reports, suppress permanent failures, retry temporary failures within bounds and alert on rising queue age. Reconcile [Mailgun event consumers](https://documentation.mailgun.com/docs/mailgun/user-manual/webhooks/webhooks).
- **Prove delivery privately.** After authorization, send only to controlled seed accounts. Verify TLS, authentication headers, inbox placement, reply routing, a handled bounce and delayed retry. Restart the queue during a staged test and verify one delivery per request. Deduplicate accepted submissions by application and message identifier.
- **Move one stream.** Compare latency, deferrals, bounces and complaints with its previous baseline. If delivery degrades, stop new submissions to the pilot and route new messages back to the previous provider. Reconcile accepted and queued message IDs before replaying anything.
- **Retire the bill last.** Wait for a full billing cycle with no remaining Mailgun dependencies, reconcile pending events, retain required history and compare actual savings with IP, monitoring, storage and operator costs. Cancel only after explicit approval.
