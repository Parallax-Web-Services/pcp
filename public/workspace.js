(() => {
    const menu = document.querySelector('.menu-toggle');
    if (menu) {
        menu.hidden = false;
        menu.addEventListener('click', () => {
            menu.setAttribute('aria-expanded', String(menu.getAttribute('aria-expanded') !== 'true'));
        });
        document.addEventListener('keydown', event => {
            if (event.key === 'Escape' && menu.getAttribute('aria-expanded') === 'true') {
                menu.setAttribute('aria-expanded', 'false');
                menu.focus();
            }
        });
    }

    const labels = {
        resolved: 'Resolves', partial: 'Partial', missing: 'Not found', empty: 'No address',
        servfail: 'DNS error', unknown: 'Check failed', private: 'Private name',
    };
    function present(box, data) {
        const badge = box.querySelector('[data-dns-state]');
        const ips = data.addresses || [];
        const detail = box.querySelector('[data-dns-records]');
        badge.dataset.dnsState = data.state;
        badge.textContent = labels[data.state] || labels.unknown;
        const addresses = box.querySelector('[data-dns-addresses]');
        const summary = data.state === 'servfail' ? 'SERVFAIL' : (ips[0] || '') + (ips.length > 1 ? ' +' + (ips.length - 1) : '');
        addresses.textContent = detail ? '' : summary;
        const stamp = data.checkedAt ? new Date(data.checkedAt).toLocaleString() : '';
        badge.title = [ips.join(', '), stamp && 'Checked ' + stamp].filter(Boolean).join(' · ');
        if (!detail) return;
        detail.replaceChildren();
        for (const [provider, response] of Object.entries(data.responses || {})) {
            const group = document.createElement('section');
            const heading = document.createElement('h3');
            heading.textContent = provider;
            group.append(heading);
            for (const type of ['A', 'AAAA']) {
                const record = response[type];
                const line = document.createElement('div');
                const key = document.createElement('span');
                key.textContent = type;
                const value = document.createElement('span');
                value.textContent = record.code !== 'NOERROR' ? record.code : record.addresses.join(', ') || 'No record';
                line.append(key, value);
                group.append(line);
            }
            detail.append(group);
        }
        box.querySelector('[data-dns-time]').textContent = stamp ? 'Checked ' + stamp : 'Could not check public DNS. Try again.';
    }

    async function check(box, refresh = false) {
        if (box.getAttribute('aria-busy') === 'true') return;
        const button = box.querySelector('[data-recheck]');
        button.hidden = false;
        button.disabled = true;
        box.setAttribute('aria-busy', 'true');
        try {
            const response = await fetch(box.dataset.dnsUrl, {
                method: refresh ? 'POST' : 'GET',
                headers: {Accept: 'application/json', 'X-CSRF-TOKEN': document.querySelector('meta[name="csrf-token"]').content},
                credentials: 'same-origin', mode: 'same-origin', signal: AbortSignal.timeout(15000),
            });
            if (!response.ok) throw new Error();
            present(box, await response.json());
        } catch {
            present(box, {state: 'unknown'});
        } finally {
            box.setAttribute('aria-busy', 'false');
            button.disabled = false;
        }
    }

    // Keep long inventories from monopolizing the dashboard workers.
    const queue = [];
    let running = 0;
    function drain() {
        while (queue.length && running < 2) {
            running++;
            check(queue.shift()).finally(() => { running--; drain(); });
        }
    }
    const observer = new IntersectionObserver(entries => {
        for (const {target, isIntersecting} of entries) {
            if (!isIntersecting) continue;
            observer.unobserve(target);
            queue.push(target);
        }
        drain();
    }, {rootMargin: '250px'});
    for (const box of document.querySelectorAll('[data-dns-url]')) {
        box.querySelector('[data-recheck]').addEventListener('click', () => check(box, true));
        observer.observe(box);
    }
})();
