(function () {
    const thresholdSlider = document.getElementById('thresholdSlider');
    const thresholdValue = document.getElementById('thresholdValue');
    const summaryCards = document.getElementById('summaryCards');
    const tableWrap = document.getElementById('tableWrap');
    const exportBtn = document.getElementById('exportBtn');
    const searchInput = document.getElementById('searchInput');

    const TIER_LABELS = { auto_approved: 'Auto-Approved', needs_review: 'Needs Review', manual_entry: 'Manual Entry' };
    const CARD_CLASS = { auto_approved: 'green', needs_review: 'yellow', manual_entry: 'red' };

    let allDocuments = [];
    let debounceTimer = null;

    function fmtConfidence(score) {
        if (score === null || score === undefined) return '—';
        return `${Math.round(score * 100)}%`;
    }

    function renderSummary(summary) {
        const cards = [
            { key: 'auto_approved', label: 'Auto-Approved', value: summary.auto_approved },
            { key: 'needs_review', label: 'Needs Review', value: summary.needs_review },
            { key: 'manual_entry', label: 'Manual Entry', value: summary.manual_entry },
        ];
        summaryCards.innerHTML = cards
            .map(
                (c) => `
            <div class="stat-card ${CARD_CLASS[c.key]}">
                <div class="stat-value">${c.value}</div>
                <div class="stat-label">${c.label}</div>
            </div>`
            )
            .join('');
    }

    function matchesSearch(doc, query) {
        if (!query) return true;
        const h = doc.header || {};
        const haystack = [doc.filename, h.vendor_name, h.do_number, h.delivered_to].filter(Boolean).join(' ').toLowerCase();
        return haystack.includes(query);
    }

    function renderTable() {
        const query = searchInput.value.trim().toLowerCase();
        const documents = allDocuments.filter((d) => matchesSearch(d, query));

        if (documents.length === 0) {
            tableWrap.innerHTML = `<div class="empty-state">No processed documents yet. <a href="/">Upload some GRNs</a> to get started.</div>`;
            return;
        }
        const rows = documents
            .map((doc) => {
                const h = doc.header || {};
                const items = doc.line_items || [];
                const serials = items.map((i) => i.serial_number).filter(Boolean).join(', ');
                const badge = doc.tier
                    ? `<span class="badge ${doc.tier}">${TIER_LABELS[doc.tier]} · ${fmtConfidence(doc.confidence_score)}</span>`
                    : `<span class="badge manual_entry">Failed</span>`;
                return `
                <tr data-id="${doc.id}">
                    <td>${doc.filename}</td>
                    <td>${h.vendor_name || '—'}</td>
                    <td>${h.do_number || '—'}</td>
                    <td>${h.do_date || '—'}</td>
                    <td>${serials || (items.length ? `${items.length} item(s)` : '—')}</td>
                    <td>${badge}</td>
                </tr>`;
            })
            .join('');
        tableWrap.innerHTML = `
            <table class="results-table">
                <thead><tr><th>Document</th><th>Vendor</th><th>DO Number</th><th>Date</th><th>Serial No.</th><th>Confidence</th></tr></thead>
                <tbody>${rows}</tbody>
            </table>`;

        tableWrap.querySelectorAll('tbody tr').forEach((tr) => {
            tr.addEventListener('click', () => { window.location.href = `/review/${tr.dataset.id}?threshold=${thresholdSlider.value}`; });
        });
    }

    async function loadResults() {
        const threshold = thresholdSlider.value;
        const res = await fetch(`/api/results?threshold=${threshold}`);
        const data = await res.json();
        allDocuments = data.documents;
        renderSummary(data.summary);
        renderTable();
        exportBtn.href = `/api/export.csv?threshold=${threshold}`;
    }

    thresholdSlider.addEventListener('input', () => {
        thresholdValue.textContent = `${thresholdSlider.value}%`;
        clearTimeout(debounceTimer);
        debounceTimer = setTimeout(loadResults, 150);
    });
    searchInput.addEventListener('input', renderTable);

    loadResults();
})();
