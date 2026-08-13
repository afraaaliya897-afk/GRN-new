(function () {
    const poTableWrap = document.getElementById('poTableWrap');
    const newPoBtn = document.getElementById('newPoBtn');
    const newPoModal = document.getElementById('newPoModal');
    const newPoClose = document.getElementById('newPoClose');
    const newPoCancel = document.getElementById('newPoCancel');
    const newPoCreate = document.getElementById('newPoCreate');
    const poNumberInput = document.getElementById('poNumberInput');
    const poVendorInput = document.getElementById('poVendorInput');
    const poDateInput = document.getElementById('poDateInput');

    function openModal() { newPoModal.style.display = 'flex'; }
    function closeModal() {
        newPoModal.style.display = 'none';
        poNumberInput.value = '';
        poVendorInput.value = '';
        poDateInput.value = '';
    }
    newPoBtn.addEventListener('click', openModal);
    newPoClose.addEventListener('click', closeModal);
    newPoCancel.addEventListener('click', closeModal);

    function renderTable(pos) {
        if (pos.length === 0) {
            poTableWrap.innerHTML = `<div class="card"><div class="empty-state">No purchase orders yet. Create one to enable line-item matching on the review screen.</div></div>`;
            return;
        }
        const rows = pos
            .map(
                (po) => `
            <tr data-id="${po.id}" onclick="window.location.href='/purchase-orders/${po.id}'" style="cursor:pointer;">
                <td style="font-weight:600;">${po.po_number}</td>
                <td>${po.vendor}</td>
                <td>${po.date || '—'}</td>
                <td><span class="status-pill">${po.status}</span></td>
                <td>${(po.line_items || []).length}</td>
                <td><button type="button" class="icon-delete-btn deletePoBtn" data-id="${po.id}" title="Delete purchase order">🗑</button></td>
            </tr>`
            )
            .join('');
        poTableWrap.innerHTML = `
            <table class="po-table">
                <thead><tr><th>PO Number</th><th>Vendor</th><th>Date</th><th>Status</th><th>Line Items</th><th></th></tr></thead>
                <tbody>${rows}</tbody>
            </table>`;

        poTableWrap.querySelectorAll('.deletePoBtn').forEach((btn) => {
            btn.addEventListener('click', async (e) => {
                e.stopPropagation();
                if (!confirm('Delete this purchase order permanently? This cannot be undone.')) return;
                btn.disabled = true;
                await fetch(`/api/purchase-orders/${btn.dataset.id}`, { method: 'DELETE' });
                await load();
            });
        });
    }

    async function load() {
        const pos = await fetch('/api/purchase-orders').then((r) => r.json());
        renderTable(pos);
    }

    newPoCreate.addEventListener('click', async () => {
        if (!poNumberInput.value.trim() || !poVendorInput.value.trim()) return;
        newPoCreate.disabled = true;
        try {
            const res = await fetch('/api/purchase-orders', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ po_number: poNumberInput.value.trim(), vendor: poVendorInput.value.trim(), date: poDateInput.value || null }),
            });
            const po = await res.json();
            closeModal();
            window.location.href = `/purchase-orders/${po.id}`;
        } finally {
            newPoCreate.disabled = false;
        }
    });

    load();
})();
