(function () {
    const params = new URLSearchParams(window.location.search);
    const batchId = params.get('batch_id');
    const headerFieldGrid = document.getElementById('headerFieldGrid');
    const lineItemFieldGrid = document.getElementById('lineItemFieldGrid');
    const thresholdSlider = document.getElementById('thresholdSlider');
    const thresholdValue = document.getElementById('thresholdValue');
    const idpRow = document.getElementById('idpRow');
    const idpToggle = document.getElementById('idpToggle');
    const extractBtn = document.getElementById('extractBtn');
    const errorText = document.getElementById('errorText');

    if (!batchId) {
        window.location.href = '/';
        return;
    }

    function showError(msg) {
        errorText.textContent = msg;
        errorText.style.display = msg ? 'block' : 'none';
    }

    function renderCheckboxes(container, fields) {
        container.innerHTML = fields
            .map(
                (f) => `
            <label class="field-checkbox">
                <input type="checkbox" name="field" value="${f.key}" ${f.default_enabled ? 'checked' : ''}>
                ${f.label}
            </label>`
            )
            .join('');
    }

    async function init() {
        const [fields, settings] = await Promise.all([
            fetch('/api/fields').then((r) => r.json()),
            fetch('/api/settings').then((r) => r.json()),
        ]);

        renderCheckboxes(headerFieldGrid, fields.filter((f) => f.scope === 'header'));
        renderCheckboxes(lineItemFieldGrid, fields.filter((f) => f.scope === 'line_item'));

        thresholdSlider.value = settings.default_auto_approve_threshold;
        thresholdValue.textContent = `${settings.default_auto_approve_threshold}%`;

        if (settings.idp_available) {
            idpRow.style.display = 'block';
        }
    }

    thresholdSlider.addEventListener('input', () => {
        thresholdValue.textContent = `${thresholdSlider.value}%`;
    });

    extractBtn.addEventListener('click', async () => {
        showError('');
        const selectedFields = Array.from(document.querySelectorAll('input[name="field"]:checked')).map((el) => el.value);
        if (selectedFields.length === 0) {
            showError('Select at least one field to extract.');
            return;
        }
        const model = document.querySelector('input[name="model"]:checked').value;
        const threshold = Number(thresholdSlider.value);
        const idp = idpToggle.checked;

        extractBtn.disabled = true;
        extractBtn.textContent = 'Starting…';

        try {
            const res = await fetch('/api/extract', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ batch_id: batchId, fields: selectedFields, model, threshold, idp }),
            });
            if (!res.ok) {
                const detail = await res.json().catch(() => ({}));
                throw new Error(detail.detail || `Could not start extraction (${res.status})`);
            }
            window.location.href = `/processing?batch_id=${encodeURIComponent(batchId)}`;
        } catch (err) {
            showError(err.message || 'Something went wrong starting extraction.');
            extractBtn.disabled = false;
            extractBtn.textContent = 'Extract Fields →';
        }
    });

    init();
})();
