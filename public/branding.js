(() => {
    const form = document.querySelector('.brand-editor');
    const preview = form.querySelector('.brand-preview');
    const fields = form.elements;
    const text = key => fields.namedItem(key).value.trim();
    const images = {};
    const own = slot => preview.querySelector('[data-art="' + slot + '"]').dataset.saved === '1' &&
        !fields.namedItem('remove_' + slot)?.checked;

    function draw(slot, initial) {
        const art = preview.querySelector('[data-art="' + slot + '"]');
        const img = art.querySelector('img');
        const canvas = art.querySelector('canvas');
        const letter = art.querySelector('b');
        const source = slot === 'favicon' && !images.favicon && !own('favicon') ? 'logo' : slot;
        const bitmap = images[source];
        const saved = !bitmap && own(source);
        if (img) {
            img.hidden = !saved;
            if (saved) img.src = art.dataset[source] || img.src;
        }
        letter.hidden = !!bitmap || !!saved;
        letter.textContent = initial;
        canvas.hidden = !bitmap;
        if (!bitmap) return;
        const context = canvas.getContext('2d');
        const scale = canvas.width / Math.max(bitmap.width, bitmap.height);
        const w = bitmap.width * scale, h = bitmap.height * scale;
        context.clearRect(0, 0, canvas.width, canvas.height);
        context.drawImage(bitmap, (canvas.width - w) / 2, (canvas.height - h) / 2, w, h);
    }

    function render() {
        const name = text('name') || fields.namedItem('name').placeholder;
        const short = text('short_name') || name;
        const accent = text('accent');
        const rgb = accent.slice(1).match(/../g).map(x => parseInt(x, 16) / 255)
            .map(v => v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4);
        const luminance = rgb[0] * .2126 + rgb[1] * .7152 + rgb[2] * .0722;
        preview.style.setProperty('--brand', accent);
        preview.style.setProperty('--brand-fg', (luminance + .05) ** 2 >= .0525 ? '#000' : '#fff');
        form.querySelector('output').value = accent.toUpperCase();
        preview.querySelectorAll('[data-product]').forEach(item => item.textContent = name);
        preview.querySelector('[data-short]').textContent = short;
        const organization = preview.querySelector('[data-org]');
        organization.textContent = text('organization');
        organization.parentElement.hidden = !organization.textContent;
        const message = preview.querySelector('[data-welcome]');
        message.textContent = text('welcome') || message.dataset.default;
        preview.querySelector('[data-help]').hidden = !text('support_email');
        preview.querySelector('[data-help] span').textContent = text('support_email');
        for (const slot of ['logo', 'favicon']) draw(slot, Array.from(short)[0].toUpperCase());
    }

    for (const art of preview.querySelectorAll('[data-art]')) {
        art.dataset.logo = preview.querySelector('[data-art="logo"] img')?.src || '';
        art.dataset.favicon = preview.querySelector('[data-art="favicon"] img')?.src || '';
        const slot = art.dataset.art;
        const input = fields.namedItem(slot);
        input.addEventListener('change', async () => {
            const file = input.files[0];
            images[slot]?.close();
            delete images[slot];
            input.setCustomValidity('');
            if (file) {
                try {
                    const max = slot === 'logo' ? 512 : 128;
                    if (file.size > max * 1024 || !['image/png', 'image/jpeg'].includes(file.type)) throw new Error();
                    const image = await createImageBitmap(file);
                    if (input.files[0] !== file) return image.close();
                    images[slot] = image;
                } catch {
                    input.setCustomValidity('Choose a PNG or JPEG within the size limit.');
                }
            }
            render();
        });
    }
    form.addEventListener('input', render);
    render();
})();
