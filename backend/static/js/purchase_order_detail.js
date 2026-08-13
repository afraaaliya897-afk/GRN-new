(function () {
    const poId = window.location.pathname.split('/').filter(Boolean)[1];

    const poNumberHeading = document.getElementById('poNumberHeading');
    const poStatusPill = document.getElementById('poStatusPill');
    const poVendorText = document.getElementById('poVendorText');
    const poDateText = document.getElementById('poDateText');
    const lineItemsWrap = document.getElementById('lineItemsWrap');
    const addLineBtn = document.getElementById('addLineBtn');
    const saveLinesBtn = document.getElementById('saveLinesBtn');
    const deletePoBtn = document.getElementById('deletePoBtn');

    function esc(v) { return (v ?? '').toString().replace(/"/g, '&quot;'); }

    function renderLines(lineItems) {
        const header = `
            <div class="po-line-grid header">
                <span>Item ID</span><span>Description</span><span>Qty</span><span>Unit</span><span></span>
            </div>`;
        const rows = lineItems
            .map(
                (li, idx) => `
            <div class="po-line-grid" data-idx="${idx}">
                <input type="text" value="${esc(li.item_id)}" data-key="item_id">
                <input type="text" value="${esc(li.item_description)}" data-key="item_description">
                <input type="text" value="${esc(li.quantity)}" data-key="quantity">
                <input type="text" value="${esc(li.unit)}" data-key="unit">
                <button type="button" class="remove-btn removeLineBtn" title="Remove">✕</button>
            </div>`
            )
            .join('');
        lineItemsWrap.innerHTML = header + (rows || `<p class="helper-text" style="padding:12px 0;">No line items yet — add one below.</p>`);
        lineItemsWrap.querySelectorAll('.removeLineBtn').forEach((btn) => {
            btn.addEventListener('click', () => btn.closest('.po-line-grid').remove());
        });
    }

    function collectLines() {
        return Array.from(lineItemsWrap.querySelectorAll('.po-line-grid[data-idx], .po-line-grid[data-new]')).map((row) => {
            const item = {};
            row.querySelectorAll('input').forEach((input) => { item[input.dataset.key] = input.value; });
            return item;
        });
    }

    addLineBtn.addEventListener('click', () => {
        const row = document.createElement('div');
        row.className = 'po-line-grid';
        row.dataset.new = 'true';
        row.innerHTML = `
            <input type="text" value="" data-key="item_id">
            <input type="text" value="" data-key="item_description">
            <input type="text" value="" data-key="quantity">
            <input type="text" value="" data-key="unit">
            <button type="button" class="remove-btn removeLineBtn" title="Remove">✕</button>`;
        row.querySelector('.removeLineBtn').addEventListener('click', () => row.remove());
        lineItemsWrap.appendChild(row);
    });

    saveLinesBtn.addEventListener('click', async () => {
        saveLinesBtn.disabled = true;
        saveLinesBtn.textContent = 'Saving…';
        try {
            await fetch(`/api/purchase-orders/${poId}`, {
                method: 'PATCH',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ line_items: collectLines() }),
            });
            await load();
        } finally {
            saveLinesBtn.disabled = false;
            saveLinesBtn.textContent = 'Save Line Items';
        }
    });

    deletePoBtn.addEventListener('click', async () => {
        if (!confirm('Delete this purchase order permanently? This cannot be undone.')) return;
        deletePoBtn.disabled = true;
        await fetch(`/api/purchase-orders/${poId}`, { method: 'DELETE' });
        window.location.href = '/purchase-orders';
    });

    async function load() {
        const po = await fetch(`/api/purchase-orders/${poId}`).then((r) => r.json());
        poNumberHeading.textContent = po.po_number;
        poStatusPill.textContent = po.status;
        poVendorText.textContent = po.vendor;
        poDateText.textContent = po.date || '—';
        renderLines(po.line_items || []);
    }

    load();
})();
