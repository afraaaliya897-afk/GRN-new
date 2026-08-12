(function () {
    const POLL_MS = 2500;
    const SLOW_THRESHOLD_SECONDS = 20;

    const summaryCards = document.getElementById('summaryCards');
    const folderTitle = document.getElementById('folderTitle');
    const docGrid = document.getElementById('docGrid');

    const FOLDER_LABELS = {
        inbox: 'Inbox', needs_review: 'Needs Review', manual_entry: 'Manual Entry',
        auto_approved: 'Auto-Approved', error: 'Error',
    };
    const STATUS_LABELS = {
        uploaded: 'Queued', queued: 'Queued', processing: 'Processing',
        retrying: 'Retrying', complete: 'Complete', failed: 'Failed',
    };

    let currentDocs = [];
    let searchQuery = '';

    function currentFolder() {
        return new URLSearchParams(window.location.search).get('folder') || 'inbox';
    }

    function fmtConfidence(score) {
        return score === null || score === undefined ? '—' : `${Math.round(score * 100)}%`;
    }

    async function loadSummary() {
        const threshold = window.GRN.getThreshold();
        const counts = await fetch(`/api/queue-counts?threshold=${threshold}`).then((r) => r.json());
        summaryCards.innerHTML = `
            <div class="stat-card green"><div class="stat-value">${counts.auto_approved}</div><div class="stat-label">Auto-Approved</div></div>
            <div class="stat-card yellow"><div class="stat-value">${counts.needs_review}</div><div class="stat-label">Needs Review</div></div>
            <div class="stat-card red"><div class="stat-value">${counts.manual_entry}</div><div class="stat-label">Manual Entry</div></div>
            <div class="stat-card indigo"><div class="stat-value">${counts.inbox}</div><div class="stat-label">Processing</div></div>
        `;
    }

    function matchesSearch(doc) {
        if (!searchQuery) return true;
        const haystack = [doc.filename, doc.vendor_guess, doc.header && doc.header.do_number].filter(Boolean).join(' ').toLowerCase();
        return haystack.includes(searchQuery);
    }

    function renderGrid() {
        const folder = currentFolder();
        const docs = currentDocs.filter(matchesSearch);
        folderTitle.textContent = `${FOLDER_LABELS[folder] || folder} (${docs.length})`;

        if (docs.length === 0) {
            docGrid.innerHTML = `<div class="empty-state" style="grid-column:1/-1;">
                ${folder === 'inbox' ? 'Nothing in the queue. Click "+ Upload Documents" to get started.' : 'No documents in this folder yet.'}
            </div>`;
            return;
        }

        docGrid.innerHTML = docs
            .map((doc) => {
                const inProgress = ['uploaded', 'queued', 'processing', 'retrying'].includes(doc.status);
                const isSlow = inProgress && doc.elapsed_seconds > SLOW_THRESHOLD_SECONDS;
                const vendor = (doc.header && doc.header.vendor_name) || doc.vendor_guess || '—';
                let footerRight;
                if (doc.status === 'failed') {
                    footerRight = `<span class="badge manual_entry">Failed</span>`;
                } else if (inProgress) {
                    footerRight = `<span class="badge inbox"><span class="spinner"></span>&nbsp;${STATUS_LABELS[doc.status]}</span>`;
                } else {
                    footerRight = `<span class="badge ${doc.tier}">${fmtConfidence(doc.confidence_score)}</span>`;
                }
                return `
                <div class="doc-card" data-id="${doc.id}">
                    <div class="doc-thumb"><img loading="lazy" src="/api/documents/${doc.id}/preview.png" onerror="this.parentElement.textContent='📄'"></div>
                    <div class="doc-filename">${doc.filename}</div>
                    <div class="doc-vendor">${vendor}</div>
                    <div class="doc-footer">
                        <span class="doc-elapsed ${isSlow ? 'slow' : ''}">${inProgress ? (isSlow ? 'Taking longer than usual' : `${(doc.elapsed_seconds || 0).toFixed(0)}s`) : ''}</span>
                        ${footerRight}
                    </div>
                </div>`;
            })
            .join('');

        docGrid.querySelectorAll('.doc-card').forEach((card) => {
            card.addEventListener('click', () => {
                window.location.href = `/review/${card.dataset.id}?folder=${encodeURIComponent(folder)}`;
            });
        });
    }

    async function loadGrid() {
        const folder = currentFolder();
        const threshold = window.GRN.getThreshold();
        currentDocs = await fetch(`/api/documents?folder=${folder}&threshold=${threshold}`).then((r) => r.json());
        renderGrid();
    }

    document.addEventListener('grn:threshold-changed', () => { loadSummary(); loadGrid(); });
    document.addEventListener('grn:upload-complete', () => { loadSummary(); loadGrid(); });
    document.addEventListener('grn:search-changed', (e) => { searchQuery = e.detail.query; renderGrid(); });

    loadSummary();
    loadGrid();
    setInterval(() => { loadSummary(); loadGrid(); }, POLL_MS);
})();
