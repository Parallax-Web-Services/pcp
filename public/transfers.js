'use strict';
document.addEventListener('submit', async event => {
    const form = event.target.closest('[data-dns-refresh]');
    if (!form) return;
    event.preventDefault();
    const area = form.closest('.wizard-dns');
    const button = form.querySelector('button');
    const message = area.querySelector('[data-dns-message]');
    const result = area.querySelector('[data-dns-result]');
    if (form.getAttribute('aria-busy') === 'true') return;
    button.setAttribute('aria-disabled', 'true');
    form.setAttribute('aria-busy', 'true');
    message.textContent = 'Checking DNS…';
    try {
        const response = await fetch(form.action, {method: 'POST', body: new FormData(form), headers: {Accept: 'application/json'}});
        const data = await response.json();
        if (!response.ok) throw new Error(data.message || 'DNS refresh failed. Try again.');
        const open = result.querySelector('[data-dns-details]')?.open;
        const focused = document.activeElement === result.querySelector('[data-dns-details] > summary');
        result.innerHTML = data.html;
        const details = result.querySelector('[data-dns-details]');
        if (details && open) details.open = true;
        if (details && focused) details.querySelector('summary').focus({preventScroll: true});
        message.textContent = 'DNS updated.';
    } catch (error) {
        message.textContent = error instanceof SyntaxError ? 'Your session may have expired. Sign in to refresh DNS.' : error.message;
    } finally {
        button.removeAttribute('aria-disabled');
        form.removeAttribute('aria-busy');
    }
});

const sourceKind = document.querySelector('[data-source-kind]');
if (sourceKind) {
    function selectSource() {
        const paired = sourceKind.value === 'connected';
        const account = document.querySelector('[data-account]');
        const connected = document.querySelector('[data-connected]');
        account.disabled = account.hidden = paired;
        connected.disabled = connected.hidden = !paired;
        document.querySelector('[data-source-options]').hidden = paired;
    }
    sourceKind.addEventListener('change', selectSource);
    selectSource();
}

const upload = document.querySelector('[data-backup-upload]');
if (upload) upload.elements.backup.addEventListener('change', () => {
    upload.elements.namedItem('token').value = Array.from(crypto.getRandomValues(new Uint8Array(32)),
        byte => byte.toString(16).padStart(2, '0')).join('');
});
if (upload) upload.addEventListener('submit', async event => {
    event.preventDefault();
    const button = upload.querySelector('[type=submit]');
    if (button.disabled) return;
    const message = upload.querySelector('[data-upload-status]');
    const progress = upload.querySelector('progress');
    const file = upload.elements.backup.files[0];
    if (!file) return;
    button.disabled = true;
    progress.hidden = false;
    progress.max = file.size;
    try {
        const form = new FormData(upload);
        form.delete('backup');
        form.set('size', String(file.size));
        const send = async (url, body) => {
            const response = await fetch(url, {method:'POST', body, headers:{Accept:'application/json'}});
            const data = await response.json();
            if (!response.ok) throw new Error(Object.values(data.errors || {}).flat()[0] || data.message || 'Upload failed.');
            return data;
        };
        const job = await send(upload.action, form);
        let offset = 0;
        while (offset < file.size) {
            const part = new FormData();
            part.set('_token', upload.elements._token.value);
            part.set('offset', String(offset));
            part.set('chunk', file.slice(offset, offset + job.chunkSize), 'part');
            const answer = await send(job.chunk, part);
            if (answer.offset <= offset) throw new Error('The upload did not advance.');
            offset = answer.offset;
            progress.value = offset;
            message.textContent = 'Uploaded ' + Math.round(offset * 100 / file.size) + '%';
        }
        location.assign(job.url);
    } catch (error) {
        message.textContent = error.message + ' You can retry this upload.';
        button.disabled = false;
    }
});

const jobStatus = document.querySelector('[data-transfer-status]');
if (jobStatus && ['uploading','queued','running'].includes(jobStatus.dataset.phase)) {
    async function poll() {
        try {
            const result = await fetch(jobStatus.dataset.url, {headers:{Accept:'application/json'}});
            if (result.ok) {
                const job = await result.json();
                if (['failed','succeeded'].includes(job.phase)) { location.reload(); return; }
                jobStatus.querySelector('[data-phase]').textContent = job.phase.charAt(0).toUpperCase() + job.phase.slice(1);
                jobStatus.querySelector('[data-job-message]').textContent = job.message;
            }
        } catch {}
        setTimeout(poll, 3500);
    }
    setTimeout(poll, 1500);
}
