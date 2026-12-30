# HEDWIG in PCP

Sign in as an active staff operator and open **HEDWIG** at `/hedwig`. The dashboard reads one dedicated outbound Postfix instance. It checks the public sending identity and DNS records for each registered sender domain. It does not provision a relay, change DNS, send test messages or authorize a cutover.

## Add a sender domain

Open **HEDWIG → Domains** and enter the domain from the From address, such as `example.org` or `news.example.org`. Use an ASCII hostname or its punycode form. Choose a DKIM selector unused by other mail providers. **Add domain** saves the sender and shows its DNS setup. The migration registers the existing configured sender first.

Each domain page has the TXT values, the full DNS names and, when PCP detects the authoritative zone, the short host names. Use the short names in a dashboard that appends the zone. Use a TTL of 3600 seconds for new records. An explicit TXT owner overrides a wildcard. Resolve any explicit CNAME conflict with the current service owner first. Keep MX records and the relay’s own A and PTR records separate from sender setup.

- **SPF** adds the configured outbound IPv4 address to the sender’s policy. Review the proposed edit and keep all legitimate senders in one record. [SPF record rules](https://www.rfc-editor.org/rfc/rfc7208.html#section-3)
- **DKIM** publishes a unique 2048-bit RSA public key under the chosen selector. Use the raw value unless the DNS editor requires the quoted chunks shown under the record. Publish all chunks together in one TXT record. Recheck that the key matches. A selector change keeps the same key and changes the owner name. [DKIM DNS format](https://www.rfc-editor.org/rfc/rfc6376.html#section-3.6.2.2)
- **DMARC** starts with a monitoring policy when there is no existing policy. Keep stricter policies. If a parent policy exists, review its subdomain handling before adding an override. [DMARC policies](https://www.rfc-editor.org/rfc/rfc9989.html)

Select **Recheck DNS** after publishing. The checks inspect public records and the expected public key. They do not test SPF evaluation, message signing or mailbox delivery. Registration never authorizes a sender or changes DNS.

### Key custody

The signed publisher below is required for automatic DKIM key creation. PCP returns up to six opaque key IDs in a successful response and maintains three spare keys so a newly registered domain usually has a value immediately. The publisher uses OpenSSL on the mail host to create missing pairs and returns only public keys on its next signed check. A pending key can take two checks. An existing key cannot be replaced by a subsequent snapshot. Polling alone can still monitor mail but cannot provision keys.

Back up the private directory `/var/lib/pcp-hedwig/keys/` on the mail host and the PCP database together. Each `hedwig_domains.key_id` corresponds to `<key_id>.pem` on the mail host. Configure the signer with the domain, selector and corresponding key before any live delivery. Keep private keys off the panel. If a key is lost, rotate it on the mail host and publish the replacement under a new selector before resuming delivery.

## Collect status and logs

Use the panel's normal Laravel environment and run `php artisan migrate --force`. The pilot defaults to Alpha. Override these settings for another installation.

| Variable | Default | Purpose |
| --- | --- | --- |
| PCP_HEDWIG_HOST | alpha.parallaxws.com | Exact value of the mail host's hostname |
| PCP_HEDWIG_IDENTITY | hedwig.parallaxws.com | Outbound SMTP identity |
| PCP_HEDWIG_IPV4 | 66.206.17.74 | Expected A and PTR pair |
| PCP_HEDWIG_DOMAIN | klaxon.report | Initial domain and preferred overview sender |
| PCP_HEDWIG_SELECTOR | hedwig | Default selector for newly registered senders |

Run one command from the PCP release directory under the account that owns the dashboard database.

```sh
php artisan pcp:hedwig-sync --ssh=alpha
```

This invokes Python 3 on the panel and the dedicated mail host over a configured SSH alias, with batch mode and strict host key checking. Keep SSH credentials unavailable to HTTP workers. The collector reads the Postfix unit, [postqueue JSON](https://manpages.debian.org/bookworm/postfix/postqueue.1.en.html), spool filesystem and systemd journal. It needs read access to those sources. No command uses sudo. For a panel on the dedicated mail host, use `--local`. For a private agent pipe, `--stdin` accepts the same JSON snapshot produced by the collector. Never write collector output to logs or a public directory.

For continuous collection, run every minute with a non-overlapping job. Substitute the PCP installation and writable storage paths.

```cron
* * * * * cd /opt/pcp && /usr/bin/flock -n storage/hedwig.lock /usr/bin/php artisan pcp:hedwig-sync --ssh=alpha
```

### Publish from the mail host

As an alternative to polling, use the [service and timer](../deploy/hedwig) on the mail host. Install `host/hedwig.py` at `/opt/parallax/hedwig/hedwig.py` as root, and set the service’s target hostname to the HTTPS panel origin. Provision the same private 64-character lowercase hexadecimal key from 32 random bytes at `/etc/hedwig/hedwig.key` on the sender and `/etc/parallax-cp/hedwig.key` on PCP. Keep the sender file root-only and allow only root and the panel service to read the receiver file. The latter path can be overridden with `PCP_HEDWIG_KEY_FILE`. The endpoint is disabled without this file.

Install the units under `/etc/systemd/system`, run `systemctl daemon-reload` and `systemctl start pcp-hedwig.service`, then check the new snapshot before enabling `pcp-hedwig.timer`. The timer uses a dynamic service user with journal access. On hosts where postqueue requires postdrop group access, add that supplementary group only after Postfix is installed and verify queue visibility. An unreadable queue produces an unavailable status. The credential authorizes only signed snapshots for the configured host. The receiver accepts snapshots within five minutes and rejects stale or superseded samples. The collector advances its checkpoint only after HTTP 204. Disable the timer and remove the receiver key to revoke access. Use one collection method per host.

**Reload status** reads the last imported sample. Samples over five minutes old lose their live metrics. Missing queue data is displayed as unavailable. An empty queue has a measured count of zero. **Recheck DNS** refreshes the five-minute DNS cache. SPF, DKIM and DMARC show record presence only. Verify alignment with a signed delivery test before sending.

## Trace a message

Open **Message log** and enter an exact queue ID, Message-ID, sender, recipient, domain or relay hostname. Select a queue ID to see its history in UTC. Filter events by type and period. **Export CSV** streams the filtered events across all result pages, omitting mailbox names and address hashes.

- SMTP submission and cleanup show when Postfix saw the message. Queue entries include the envelope sender and message size when available.
- Each SMTP attempt has its own timestamp, outcome, relay, delay, status code and enhanced status when available. A deferred attempt can be followed by a successful retry. Remote acceptance establishes only that the next server accepted the message.
- Bounces, policy rejections, expiration and queue removal have separate events. A pre-queue rejection gets an individual reference. Enable long Postfix queue IDs to avoid correlating reused short IDs within retention.
- The collector reads conventional Postfix cleanup, qmgr, smtp, smtpd, submission/smtpd and smtps/smtpd journal identifiers. Confirm journal visibility and retention on the host. Custom syslog names or file-only logging require an adapter. Events outside Postfix, including an application failing before submission, mailbox complaints, opens and clicks, require separate sources.

The initial import covers the previous day. Later runs resume from the last journal check, overlap by one second and deduplicate events. A busy journal is read in shorter windows of up to 4,000 rows. Run the sync again while the dashboard shows a backlog. Monitor nonzero exits and stale samples. A failed import leaves the previous snapshot in place.

PCP keeps a rolling 30-day history and prunes it during sync. Mailbox addresses pass through the private import pipe and are converted to keyed hashes and domains before database storage. Exact search uses an encrypted session value. Keep the application key stable. The panel retains Message-IDs, queue IDs and structured delivery diagnostics. It discards raw SMTP replies, authentication details, subjects and bodies. Protect the database and any exports as private operational records.
