if (window.isSecureContext && navigator.clipboard) {
    for (const button of document.querySelectorAll('.hw [data-copy]')) {
        button.hidden = false;
        button.addEventListener('click', async () => {
            const source = button.previousElementSibling;
            const status = document.querySelector('.hw-copy-status');
            try {
                await navigator.clipboard.writeText(source.textContent);
                button.textContent = 'Copied';
                status.textContent = 'Copied to clipboard.';
                setTimeout(() => { button.textContent = 'Copy'; status.textContent = ''; }, 1600);
            } catch {
                const selection = window.getSelection();
                selection.selectAllChildren(source);
                status.textContent = 'Selected. Use your device’s copy command.';
            }
        });
    }
}
