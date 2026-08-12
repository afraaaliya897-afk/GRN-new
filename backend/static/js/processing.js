(function () {
    const POLL_INTERVAL_MS = 1500;
    const SLOW_THRESHOLD_SECONDS = 20;

    const params = new URLSearchParams(window.location.search);
    const batchId = params.get('batch_id');
    const queueList = document.getElementById('queueList');
    const resultsBtn = document.getElementById('resultsBtn');
    const stepExtract = document.getElementById('stepExtract');
    const stepConfidence = document.getElementById('stepConfidence');
    const stepRoute = document.getElementById('stepRoute');

    if (!batchId) {
        window.location.href = '/';
        return;
    }

    const STATUS_LABELS = {
        uploaded: 'Queued',
        queued: 'Queued',
        processing: 'Processing',
        retrying: 'Temporarily busy — retrying',
        complete: 'Complete',
        failed: 'Failed',
    };

    function fmtElapsed(seconds) {
        if (seconds === null || seconds === undefined) return '—';
        return `${seconds.toFixed(1)}s`;
    }

    function renderRow(doc) {
        const label = STATUS_LABELS[doc.status] || doc.status;
        const showSpinner = ['queued', 'uploaded', 'processing', 'retrying'].includes(doc.status);
        const isSlow = doc.elapsed_seconds && doc.elapsed_seconds > SLOW_THRESHOLD_SECONDS && doc.status !== 'complete' && doc.status !== 'failed';
        const confidence = doc.confidence_score !== null && doc.confidence_score !== undefined ? `${Math.round(doc.confidence_score * 100)}%` : '—';

        let errorLine = '';
        if (doc.status === 'failed' && doc.error_message) {
            errorLine = `<div class="file-meta" style="grid-column: 1 / -1; color: var(--red-text);">${doc.error_message}</div>`;
        }
        if (isSlow) {
            errorLine = `<div class="file-meta" style="grid-column: 1 / -1; color: var(--yellow-text);">Taking longer than usual — still working on it.</div>`;
        }

        return `
            <li class="queue-row" style="flex-wrap: wrap;">
                <span class="fname">${doc.filename}</span>
                <span class="vendor">${doc.vendor_guess || '—'}</span>
                <span class="status-badge ${doc.status}">${showSpinner ? '<span class="spinner"></span>' : ''}${label}</span>
                <span class="elapsed ${isSlow ? 'slow' : ''}">${fmtElapsed(doc.elapsed_seconds)}</span>
                <span class="confidence-pct">${confidence}</span>
                ${errorLine}
            </li>`;
    }

    async function poll() {
        try {
            const res = await fetch(`/api/jobs?batch_id=${encodeURIComponent(batchId)}`);
            if (!res.ok) return;
            const data = await res.json();

            queueList.innerHTML = data.documents.map(renderRow).join('');

            // The confidence-check step isn't independently observable from the outside —
            // it happens inside the same extraction call as the model response — so we
            // animate "LLM Extract" and "Confidence Check" together while work is in flight.
            if (data.all_done) {
                stepExtract.classList.add('complete');
                stepExtract.classList.remove('active');
                stepConfidence.classList.add('complete');
                stepConfidence.classList.remove('active');
                stepRoute.classList.add('active');
                resultsBtn.style.display = 'inline-flex';
                clearInterval(timer);
                setTimeout(() => { window.location.href = '/results'; }, 1200);
            } else {
                stepExtract.classList.add('active');
                stepConfidence.classList.add('active');
            }
        } catch (err) {
            // Network hiccup — next poll tick will retry; no need to surface a raw error here.
        }
    }

    poll();
    const timer = setInterval(poll, POLL_INTERVAL_MS);
})();
