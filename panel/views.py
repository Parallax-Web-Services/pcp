import json
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile
from functools import wraps
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST, require_http_methods
from . import host, parachute
from .models import ImportBatch, Site


def operator(view):
    @login_required
    @wraps(view)
    def checked(request, *args, **kwargs):
        if not request.user.is_staff:
            raise PermissionDenied
        return view(request, *args, **kwargs)

    return checked


@require_GET
def stylesheet(request):
    return FileResponse(
        (settings.BASE_DIR / "panel" / "style.css").open("rb"), content_type="text/css"
    )


@operator
@require_GET
def sites(request):
    catalogue = {s.domain: s for s in Site.objects.prefetch_related("latest_import")}
    domains = sorted(set(catalogue) | set(host.host_domains()))
    query = request.GET.get("q", "").strip()
    rows = []
    for domain in domains:
        if query.casefold() not in domain:
            continue
        site = catalogue.get(domain)
        state = host.receipt(domain)
        source = (
            site.latest_import.document["source"]
            if site
            else ((state or {}).get("migration") or {}).get("platform", "Local")
        )
        rows.append(
            {
                "domain": domain,
                "source": source,
                "state": state,
                "php": site.requested_php if site else None,
            }
        )
    return render(
        request,
        "sites.html",
        {"rows": rows, "total": len(domains), "query": query, "section": "sites"},
    )


def lookup_site(domain):
    try:
        name = parachute.hostname(domain)
    except ValueError as exc:
        raise Http404 from exc
    site = Site.objects.select_related("latest_import").filter(pk=name).first()
    state = host.receipt(name)
    if not site and not state:
        raise Http404
    return name, site, state


@operator
@require_GET
def detail(request, domain):
    name, site, state = lookup_site(domain)
    return render(
        request,
        "detail.html",
        {"domain": name, "site": site, "state": state, "section": "sites"},
    )


@operator
@require_POST
def action(request, domain):
    name, site, state = lookup_site(domain)
    operation = request.POST.get("operation")
    try:
        if operation == "prepare" and site and not state:
            if not parachute.supports_php83(site.requested_php):
                raise ValueError(
                    "This site requests a different PHP version. Review runtime compatibility before preparing it."
                )
            host.request_action(
                "prepare", name, webroot=request.POST.get("webroot", "public")
            )
        elif operation == "activate" and state:
            sha = request.POST.get("release", "")
            if sha not in [r["sha"] for r in state["releases"]]:
                raise ValueError("Choose an installed release.")
            host.request_action("activate", name, release=sha)
        elif operation == "schedule" and state and state["active"]:
            job = {
                field: request.POST.get(field, "").strip()
                for field in ("name", "script", "frequency")
            }
            job["arguments"] = request.POST.get("arguments", "").split()
            host.request_action("schedule", name, job=job)
        elif operation == "disable-job" and state:
            job_name = request.POST.get("name", "")
            if not any(job["name"] == job_name for job in state.get("schedules", [])):
                raise ValueError("Choose an existing scheduled job.")
            host.request_action("disable-job", name, name=job_name)
        else:
            raise ValueError("This action is unavailable for the current site state.")
    except ValueError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, "The host confirmed the operation.")
    return redirect("site", domain=name)


@operator
@require_http_methods(["GET", "POST"])
def imports(request):
    error = None
    if request.method == "POST":
        try:
            upload = request.FILES.get("inventory")
            if upload is None or upload.size > parachute.MAX_BYTES:
                raise ValueError("Choose an inventory file up to 4 MiB.")
            doc, digest = parachute.normalize(
                upload.read(parachute.MAX_BYTES + 1), request.POST.get("kind")
            )
            batch, _ = ImportBatch.objects.get_or_create(
                fingerprint=digest, defaults={"document": doc}
            )
            return redirect("review", pk=batch.pk)
        except ValueError as exc:
            error = str(exc)
    return render(
        request,
        "imports.html",
        {
            "error": error,
            "batches": ImportBatch.objects.all()[:30],
            "section": "imports",
        },
        status=400 if error else 200,
    )


@operator
@require_GET
def review(request, pk):
    batch = get_object_or_404(ImportBatch, pk=pk)
    return render(
        request,
        "review.html",
        {"batch": batch, "doc": batch.document, "section": "imports"},
    )


def site_checks(batch, row):
    original = row["checklist"] or parachute.default_checks()
    updated = batch.reviewed_checks.get(row["domain"])
    if updated is None:
        return original
    return [{**check, "verified": check["id"] in updated} for check in original]


@operator
@require_http_methods(["GET", "POST"])
def checklist(request, pk, domain):
    with transaction.atomic():
        batch = get_object_or_404(
            ImportBatch.objects.select_for_update()
            if request.method == "POST"
            else ImportBatch,
            pk=pk,
        )
        row = next(
            (row for row in batch.document["sites"] if row["domain"] == domain), None
        )
        if row is None:
            raise Http404
        checks = site_checks(batch, row)
        if request.method == "POST":
            selected = set(request.POST.getlist("verified"))
            if not selected.issubset({check["id"] for check in checks}):
                return HttpResponse("Unknown checklist step.", status=400)
            batch.reviewed_checks[domain] = sorted(selected)
            batch.save(update_fields=["reviewed_checks"])
            messages.success(request, "Checklist saved.")
            return redirect("checklist", pk=pk, domain=domain)
    return render(
        request,
        "checklist.html",
        {"batch": batch, "domain": domain, "checks": checks, "section": "imports"},
    )


@operator
@require_POST
def apply_import(request, pk):
    with transaction.atomic():
        batch = get_object_or_404(ImportBatch.objects.select_for_update(), pk=pk)
        if not batch.applied_at:
            for row in batch.document["sites"]:
                Site.objects.update_or_create(
                    domain=row["domain"],
                    defaults={
                        "aliases": row["aliases"],
                        "requested_php": row["phpVersion"] or "",
                        "latest_import": batch,
                    },
                )
            batch.applied_at = timezone.now()
            batch.save(update_fields=["applied_at"])
    return redirect("review", pk=pk)


@operator
@require_GET
def download(request, pk):
    batch = get_object_or_404(ImportBatch, pk=pk)
    rows = [
        {**row, "checklist": site_checks(batch, row)} for row in batch.document["sites"]
    ]
    response = HttpResponse(
        json.dumps({**batch.document, "sites": rows}, indent=2) + "\n",
        content_type="application/json",
    )
    response["Content-Disposition"] = (
        'attachment; filename="parachute-pcp-migration.json"'
    )
    return response


@operator
@require_GET
def toolkit(request):
    files = (
        "tools/cpanel-domains.sh",
        "tools/parachute-manifest.py",
        "tools/parachute-pack.py",
        "panel/__init__.py",
        "panel/package.py",
        "panel/parachute.py",
    )
    output = BytesIO()
    with ZipFile(output, "w", compression=ZIP_DEFLATED) as bundle:
        for name in files:
            bundle.write(settings.BASE_DIR / name, arcname=name)
    output.seek(0)
    return FileResponse(
        output,
        as_attachment=True,
        filename="parachute-migration-tools.zip",
        content_type="application/zip",
    )
