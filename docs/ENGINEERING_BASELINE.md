# PCP engineering baseline

Status: implementation specification, 2026-12-09. This document describes intended capabilities, not a release announcement or a claim of existing functionality.

## Purpose and scope

PCP (Parallax Control Panel) is an independently installable, free/open-source control panel for infrastructure the operator owns or administers. No per-account licensing fee is part of the design. The local panel must be useful without a hosted service, public marketplace participation or paid inference account.

The audited starting point was a README-only repository at 9b6e5dd. Reconcile other branches and existing reusable components before scaffolding. Proposed implementation: Laravel with Inertia, using established Parallax application conventions. Do not duplicate the Nebula hosted dashboard, Nucleus machine identity/transport, or hosted NEXUS identity authority. Use explicit local bootstrap authentication; hosted identity is optional and requires separate authorization.

## Architecture and operation contract

- Web UI/API: authenticated operator interface, scoped authorization, resource inventory and lifecycle operations.
- Separate least-privilege infrastructure agent: accepts only authenticated, typed, bounded operations; never arbitrary root shell commands or untrusted command strings from HTTP.
- Persistent resource records: host, site, runtime, database, database user, DNS plan, certificate, backup, operation and audit event. Record desired and observed state separately.
- Mutations return an operation ID; journal progress, result, error, authorization and recovery information. Require idempotency keys; scope retries to the original resource and principal. Reconcile actual host state after interrupted operations. Do not report readiness from a successful shell exit alone.
- Use restrictive filesystem permissions, per-site service identities, secret references instead of secret values in logs, explicit resource ownership, atomic config writes and validation before reload. Fail closed on conflicts, ambiguous ownership or unsupported host layouts.
- Adapter boundaries: web server (Aperture where ready, supported existing backend otherwise), PHP runtime, database, DNS preview/export, certificate issuance/renewal, backup storage, Nebula resource/health inventory. No implicit replacement of an existing web server or takeover of ports.
- PCP is the operator's management surface, not the scheduler or compute marketplace. Parachute supplies migration manifests and uses the same typed provisioning operations as the panel.

## P0: first single-host vertical slice

Target: isolated clean Ubuntu VM; inspect actual versions/dependencies and document the supported matrix. No automatic production changes.

| Work package | Deliverable | Acceptance |
| --- | --- | --- |
| PCP-001 | Installation, uninstall/upgrade plan, bootstrap auth, scoped API/agent, overview and operations journal | Repeat install safely; restart preserves configuration; unauthorized and duplicate requests handled; host metrics are observed, not mocked. |
| PCP-002 | Website lifecycle: list, create, inspect, configure, delete scoped resources; static and PHP site; runtime selection, service isolation, access/error logs | Real HTTP response, PHP executes under intended identity; invalid config refused; unrelated virtual hosts/services unaffected. |
| PCP-003 | Database lifecycle: supported MySQL/MariaDB server, database and scoped user, export/import | Test application reads/writes its own DB; denied access to unrelated DB; secrets not exposed; restore verified. |
| PCP-004 | HTTPS issuance/renewal/inspection; DNS record preview/export; certificate and service status | Test HTTPS handshake and expiry/renewal behavior using authorized test domain or documented local test CA; no unauthorized DNS writes; do not confuse local TLS with public CA validation. |
| PCP-005 | Backup, download/export, restore, scoped deletion, recovery | Protected backup of test files and DB; checksum and restore comparison; remove only owned test deployment and restore it; interrupted operation recoverable. |

Implement the smallest usable interface: Overview, Websites, Databases, DNS, Certificates, Backups, Logs, Security and Machines; show unsupported features as unavailable, not fake status cards. Integrate Nebula's existing observed inventory without creating another machine registry. No live production migrations or automatic web-server replacement.

## Subsequent gates

P1: hosting-account isolation, quotas, delegated roles/resellers, mailboxes/forwarders/spam controls, DNS lifecycle and multi-host management; test cross-tenant denial and restore mail/permissions before claiming full shared-hosting parity. P2: optional marketplace settings, capacity limits and earnings, contingent on Klaxon isolation and real metering/settlement. Public workloads disabled by default.

## Definition of done

From a fresh authorized VM, install PCP, create a static and PHP site plus database, validate HTTP and HTTPS, inspect real logs, create a protected backup, remove the scoped test deployment, restore and verify content and database state. Demonstrate idempotent retries, denied unauthorized operations and failure recovery. Provide exact commit, build/test commands and results, redacted operation receipts, screenshots and documented unsupported features. No claims of full cPanel/WHM parity until email, tenant and reseller migration gates pass.

Related: [Parachute](https://github.com/Parallax-Web-Services/parachute), [Nebula](https://github.com/Parallax-Web-Services/nebula), [Aperture](https://github.com/Parallax-Web-Services/aperture).
