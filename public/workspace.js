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
        site_match: 'Site matches', wrong_site: 'Site mismatch',
        match: 'IP matches', shared: 'Shared IP', redirect: 'Redirect OK', redirect_seen: 'Redirect',
        peer: 'Other node', peer_match: 'Other node', peer_redirect: 'Peer redirect',
        elsewhere: 'Other IP', mixed: 'Mixed IPs',
        redirect_mismatch: 'Wrong redirect', https_error: 'HTTPS issue', unverified: 'Unverified',
        unavailable: 'Directory offline', unconfigured: 'No target', partial: 'Partial DNS',
        missing: 'Not found', empty: 'No address', servfail: 'DNS error', unknown: 'Check failed', private: 'Private name',
    };
    const explanations = {
        site_match: 'The public addresses match this node and the HTTPS homepage title matches the expected site.',
        wrong_site: 'The address matches. The expected homepage title is missing or different. Check for a default site, a redirect or a changed title.',
        match: 'Every public address matches this node and answered over HTTPS.',
        shared: 'The expected address answered over HTTPS. Several nodes share this IP.',
        redirect: 'The first HTTPS redirect matches at this node’s public address. The final destination has not been checked.',
        redirect_seen: 'The IP matches. This site redirects and has no expected redirect to compare.',
        peer: 'DNS points to another registered node. Check the intended host before changing DNS.',
        peer_match: 'The site passed its HTTPS check at another registered node’s address.',
        peer_redirect: 'Another registered node returned the expected first HTTPS redirect. The final destination has not been checked.',
        unverified: 'The check could not confirm which node serves this site.',
        elsewhere: 'DNS points outside the registered addresses. Check for a proxy, CDN or previous host.',
        mixed: 'The answers span different destinations. Check both IPv4 and IPv6 records.',
        redirect_mismatch: 'The address matches, but the first HTTPS response differs from the expected redirect.',
        https_error: 'DNS matches. Check the certificate, public route and HTTPS response.',
        unavailable: 'The shared node directory could not be verified.',
        unconfigured: 'The expected node has no registered public addresses.',
        partial: 'The resolvers returned incomplete answers. Recheck before making changes.',
        missing: 'Neither resolver found this hostname.',
        empty: 'The hostname exists without an A or AAAA record.',
        servfail: 'Both resolvers failed. Check the authoritative nameservers and DNS delegation.',
        unknown: 'The lookup did not complete. Try again.',
    };

    function showDestination(container, dest, status) {
        const info = document.createElement('p');
        info.textContent = explanations[status] || 'The destination could not be verified.';
        const facts = document.createElement('dl');
        facts.className = 'facts';
        function row(label, value) {
            if (!value) return;
            const key = document.createElement('dt');
            key.textContent = label;
            const text = document.createElement('dd');
            text.textContent = value;
            facts.append(key, text);
        }
        row('Expected node', dest.node);
        row('Expected IPs', dest.expected?.join(', '));
        row('Expected title', dest.title);
        row('Expected redirect', dest.redirect);
        const names = Object.keys(dest.matches || {});
        if (names.length > 1 || names[0] !== dest.node) row('Matching nodes', names.join(', '));
        for (const probe of dest.https || []) {
            const errors = {connection: 'Connection failed', tls: 'TLS verification failed',
                blocked: 'Address blocked', location: 'Invalid redirect'};
            const parts = [probe.code && 'HTTP ' + probe.code, errors[probe.error], probe.title, probe.location,
                probe.redacted && '(query or fragment hidden)'];
            row('HTTPS · ' + probe.address, parts.filter(Boolean).join(' · '));
        }
        container.replaceChildren(info, facts);
    }

    function present(box, data) {
        const badge = box.querySelector('[data-dns-state]');
        const ips = data.addresses || [];
        const dest = data.destination || {};
        const status = dest.displayStatus || data.state;
        const detail = box.querySelector('[data-dns-records]');
        badge.dataset.dnsState = status;
        badge.textContent = labels[status] || labels.unknown;
        const addresses = box.querySelector('[data-dns-addresses]');
        const names = Object.keys(dest.matches || {});
        const node = names.includes(dest.node) ? dest.node : (names.length === 1 ? names[0] : '');
        const summary = status === 'servfail' ? 'SERVFAIL' : (ips[0] || '') + (ips.length > 1 ? ' +' + (ips.length - 1) : '');
        const hint = node && status !== 'mixed' && status !== 'partial' ? node.split('.')[0] : '';
        addresses.textContent = detail ? '' : [hint, summary].filter(Boolean).join(' · ');
        const stamp = data.checkedAt ? new Date(data.checkedAt).toLocaleString() : '';
        badge.title = [explanations[status], dest.node && 'Expected ' + dest.node, names.join(', '), ips.join(', '),
            stamp && 'Checked ' + stamp].filter(Boolean).join(' · ');
        if (!detail) return;
        showDestination(box.querySelector('[data-destination]'), dest, status);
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
                value.textContent = record.code !== 'NOERROR' ? record.code : [...(record.cnames || []), record.addresses.join(', ') || 'No record'].join(' → ');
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
                credentials: 'same-origin', mode: 'same-origin', signal: AbortSignal.timeout(21000),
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
