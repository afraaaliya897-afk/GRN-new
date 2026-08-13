(function () {
    const thresholdSlider = document.getElementById('thresholdSlider');
    const thresholdValue = document.getElementById('thresholdValue');
    const summaryCards = document.getElementById('summaryCards');
    const tableWrap = document.getElementById('tableWrap');
    const exportBtn = document.getElementById('exportBtn');
    const searchInput = document.getElementById('searchInput');
    const resultsHeading = document.getElementById('resultsHeading');

    const TIER_LABELS = { auto_approved: 'Auto-Approved', needs_review: 'Needs Review', manual_entry: 'Manual Entry' };
    const CARD_CLASS = { auto_approved: 'green', needs_review: 'yellow', manual_entry: 'red' };

    // Pre-filter from a sidebar link like /results?tier=needs_review — same page/endpoint as
    // "all results", just scoped client-side so there's no separate route/template per tier.
    const tierFilter = new URLSearchParams(window.location.search).get('tier');
    resultsHeading.innerHTML = tierFilter
        ? `${TIER_LABELS[tierFilter] || tierFilter} <a href="/results" class="clear-filter-link">(clear filter)</a>`
        : 'All Results';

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
        const documents = allDocuments
            .filter((d) => !tierFilter || d.tier === tierFilter)
            .filter((d) => matchesSearch(d, query));

        if (documents.length === 0) {
            const emptyMsg = tierFilter
                ? `No documents in ${(TIER_LABELS[tierFilter] || tierFilter).toLowerCase()} right now.`
                : `No processed documents yet. <a href="/upload">Upload some GRNs</a> to get started.`;
            tableWrap.innerHTML = `<div class="empty-state">${emptyMsg}</div>`;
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
                    <td><button type="button" class="icon-delete-btn deleteDocBtn" data-id="${doc.id}" title="Delete document">🗑</button></td>
                </tr>`;
            })
            .join('');
        tableWrap.innerHTML = `
            <table class="results-table">
                <thead><tr><th>Document</th><th>Vendor</th><th>DO Number</th><th>Date</th><th>Serial No.</th><th>Confidence</th><th></th></tr></thead>
                <tbody>${rows}</tbody>
            </table>`;

        tableWrap.querySelectorAll('tbody tr').forEach((tr) => {
            tr.addEventListener('click', () => { window.location.href = `/review/${tr.dataset.id}?threshold=${thresholdSlider.value}`; });
        });
        tableWrap.querySelectorAll('.deleteDocBtn').forEach((btn) => {
            btn.addEventListener('click', async (e) => {
                e.stopPropagation();
                if (!confirm('Delete this document permanently? This cannot be undone.')) return;
                btn.disabled = true;
                await fetch(`/api/documents/${btn.dataset.id}`, { method: 'DELETE' });
                await loadResults();
            });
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
