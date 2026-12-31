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

    const hosting = document.querySelector('.add-site-form #setup');
    if (hosting) {
        const update = () => {
            document.getElementById('setup-root').hidden = hosting.value === 'directory';
            const note = document.getElementById('setup-public');
            if (note) note.hidden = hosting.value !== 'public';
        };
        hosting.addEventListener('change', update);
        update();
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

    function copyValue(copy, code) {
        copy.onclick = async () => {
            try {
                await navigator.clipboard.writeText(code.textContent);
                copy.textContent = 'Copied';
            } catch {
                window.getSelection().selectAllChildren(code);
                copy.textContent = 'Selected';
            }
        };
    }
    document.querySelectorAll('[data-copy-record]').forEach(button => copyValue(button, button.previousElementSibling));

    // Use only the authorized check for this exact hostname, even for www and its bare name.
    const setup = document.querySelector('#dns-setup');
    const results = new WeakMap();
    let selected;
    function renderSetup() {
        const host = setup.querySelector('#dns-host').textContent;
        const plan = setup.querySelector('[data-dns-plan]');
        plan.replaceChildren();
        const message = text => {
            const p = document.createElement('p');
            p.textContent = text;
            plan.append(p);
        };
        const field = (label, value) => {
            const row = document.createElement('div');
            row.className = 'dns-value';
            const key = document.createElement('strong');
            key.textContent = label;
            const code = document.createElement('code');
            code.textContent = value;
            const copy = document.createElement('button');
            copy.type = 'button';
            copy.textContent = 'Copy';
            copy.setAttribute('aria-label', 'Copy ' + label + ' ' + value);
            copyValue(copy, code);
            row.append(key, code, copy);
            plan.append(row);
        };
        const data = results.get(selected);
        setup.querySelector('[data-check-again]').disabled = !data;
        setup.querySelector('[data-checked]').textContent = data?.checkedAt
            ? 'Checked ' + new Date(data.checkedAt).toLocaleString() : '';
        if (!data) return message('Checking public DNS…');
        const dest = data.destination || {};
        const status = dest.displayStatus || data.state;
        if (!['resolved', 'empty', 'missing'].includes(data.state) || status === 'unavailable')
            return message(explanations[status] || explanations.unknown);
        if (!dest.expected?.length)
            return message('No confirmed destination. Ask the hosting operator to select a node with public addresses.');

        const aliases = new Set(Object.values(data.responses || {}).flatMap(
            answer => [answer.A?.cnames?.[0], answer.AAAA?.cnames?.[0]].filter(Boolean)
        ));
        const current = data.addresses || [];
        const unexpected = current.filter(ip => !dest.expected.includes(ip));
        if (aliases.size) message('CNAME points to ' + [...aliases].join(', ') + '. Do not add address records beside it.');
        if (current.length && !unexpected.length) {
            message('DNS points to the expected addresses. Keep the current records.');
            message(explanations[status] || explanations.unknown);
            const expires = (dest.https || []).map(probe => Date.parse(probe.certificateExpiresAt));
            if (expires.length === current.length && expires.every(Number.isFinite)) {
                const first = Math.min(...expires);
                message((first <= Date.now() ? 'Certificate expired ' : 'Earliest certificate expiry ') +
                    new Date(first).toISOString().slice(0, 10) + ' UTC.');
            }
            return;
        }
        if (aliases.size) return message('Confirm the alias target with your DNS provider before changing it.');

        const type = ip => ip.includes(':') ? 'AAAA' : 'A';
        if (unexpected.length) {
            message('Review these answers for a previous host or proxy before switching traffic.');
            for (const ip of unexpected) message(type(ip) + ' · ' + ip);
        }
        // No public-suffix guessing. Specify exactly which zone makes the shorthand correct.
        const www = host.startsWith('www.');
        const zone = www ? host.slice(4) : host;
        message('Use the short name only if your provider adds .' + zone + ' for you.');
        field('Short', www ? 'www' : '@');
        field('Full', host);
        message(unexpected.length ? 'Keep matches. Replace only confirmed old web addresses.' : 'Add these records at your DNS provider.');
        for (const ip of dest.expected) field(type(ip), ip);
        message('Save, then recheck. HTTPS runs once DNS matches.');
    }
    if (setup) {
        for (const button of document.querySelectorAll('[data-dns-setup]')) {
            const box = button.closest('tr').querySelector('[data-dns-url]');
            button.hidden = false;
            button.onclick = () => {
                selected = box;
                setup.querySelector('#dns-host').textContent = button.dataset.dnsSetup;
                renderSetup();
                setup.showModal();
            };
        }
        setup.querySelector('[data-check-again]').onclick = () => check(selected, true);
    }

    function present(box, data) {
        if (setup) {
            results.set(box, data);
            if (box === selected) renderSetup();
        }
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
        if (setup && refresh) {
            results.delete(box);
            if (box === selected) renderSetup();
        }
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
