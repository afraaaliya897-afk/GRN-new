(function () {
    const pathParts = window.location.pathname.split('/').filter(Boolean);
    const docId = pathParts[1]; // /review/{id}
    const params = new URLSearchParams(window.location.search);
    const threshold = params.get('threshold') || '90';

    const reviewFilename = document.getElementById('reviewFilename');
    const reviewSubtitle = document.getElementById('reviewSubtitle');
    const previewImage = document.getElementById('previewImage');
    const errorBanner = document.getElementById('reviewErrorBanner');
    const formBody = document.getElementById('reviewFormBody');
    const navPosition = document.getElementById('navPosition');
    const prevBtn = document.getElementById('prevBtn');
    const nextBtn = document.getElementById('nextBtn');
    const cancelBtn = document.getElementById('cancelBtn');
    const deleteDocBtn = document.getElementById('deleteDocBtn');
    const saveBtn = document.getElementById('saveBtn');
    const saveNextBtn = document.getElementById('saveNextBtn');
    const zoomInBtn = document.getElementById('zoomInBtn');
    const zoomOutBtn = document.getElementById('zoomOutBtn');
    const rotateBtn = document.getElementById('rotateBtn');

    const TIER_LABELS = { auto_approved: 'Auto-Approved', needs_review: 'Needs Review', manual_entry: 'Manual Entry' };
    const IN_PROGRESS = ['uploaded', 'queued', 'processing', 'retrying'];

    let fieldLabels = {};
    let lineItemFieldKeys = [];
    let queueIds = [];
    let currentDoc = null;
    let fieldStates = { header: {}, items: {} };
    let zoom = 1;
    let rotation = 0;
    let pollTimer = null;

    function esc(value) { return (value ?? '').toString().replace(/"/g, '&quot;'); }
    function fmtConfidence(score) { return score === null || score === undefined ? '—' : `${Math.round(score * 100)}%`; }

    function applyTransform() {
        previewImage.style.transform = `scale(${zoom}) rotate(${rotation}deg)`;
    }
    zoomInBtn.addEventListener('click', () => { zoom = Math.min(zoom + 0.25, 3); applyTransform(); });
    zoomOutBtn.addEventListener('click', () => { zoom = Math.max(zoom - 0.25, 0.5); applyTransform(); });
    rotateBtn.addEventListener('click', () => { rotation = (rotation + 90) % 360; applyTransform(); });

    async function loadFieldMeta() {
        const fields = await fetch('/api/fields').then((r) => r.json());
        fields.forEach((f) => { fieldLabels[f.key] = f.label; });
        lineItemFieldKeys = fields.filter((f) => f.scope === 'line_item').map((f) => f.key);
    }

    async function loadQueue() {
        const data = await fetch(`/api/results?threshold=${threshold}`).then((r) => r.json());
        queueIds = data.documents.map((d) => d.id);
        const idx = queueIds.indexOf(docId);
        navPosition.textContent = idx >= 0 ? `${idx + 1} / ${queueIds.length}` : '–';
        prevBtn.disabled = idx <= 0;
        nextBtn.disabled = idx < 0 || idx >= queueIds.length - 1;
        prevBtn.dataset.target = idx > 0 ? queueIds[idx - 1] : '';
        nextBtn.dataset.target = idx >= 0 && idx < queueIds.length - 1 ? queueIds[idx + 1] : '';
    }

    function goTo(id) {
        if (!id) return;
        window.location.href = `/review/${id}?threshold=${encodeURIComponent(threshold)}`;
    }
    prevBtn.addEventListener('click', () => goTo(prevBtn.dataset.target));
    nextBtn.addEventListener('click', () => goTo(nextBtn.dataset.target));
    cancelBtn.addEventListener('click', () => { window.location.href = '/results'; });
    deleteDocBtn.addEventListener('click', async () => {
        if (!confirm('Delete this document permanently? This cannot be undone.')) return;
        deleteDocBtn.disabled = true;
        await fetch(`/api/documents/${docId}`, { method: 'DELETE' });
        window.location.href = '/results';
    });

    function toggleGroup(container, activeBtn, isCorrect) {
        container.querySelectorAll('.correctness-toggle button').forEach((b) => b.classList.remove('selected', 'correct', 'incorrect'));
        activeBtn.classList.add('selected', isCorrect ? 'correct' : 'incorrect');
    }

    function renderProcessing() {
        formBody.innerHTML = `<div class="empty-state"><span class="spinner" style="width:16px;height:16px;"></span><p>Still processing — this will update automatically.</p></div>`;
        saveBtn.style.display = 'none';
        saveNextBtn.style.display = 'none';
    }

    function renderFailed(doc) {
        errorBanner.style.display = 'block';
        errorBanner.innerHTML = `
            <strong style="color:var(--red-text);">Extraction failed</strong>
            <p style="margin:6px 0 12px; font-size:13px;">${doc.error_message || 'Unknown error.'}</p>
            <button class="btn btn-secondary" id="retryBtn">↻ Retry extraction</button>
        `;
        document.getElementById('retryBtn').addEventListener('click', async () => {
            await fetch(`/api/documents/${docId}/retry`, { method: 'POST' });
            window.location.reload();
        });
        formBody.innerHTML = '';
        saveBtn.style.display = 'none';
        saveNextBtn.style.display = 'none';
    }

    function renderComplete(doc) {
        errorBanner.style.display = 'none';
        saveBtn.style.display = '';
        saveNextBtn.style.display = '';

        const extractedHeader = (doc.extracted_fields || {}).header || {};
        const correctedHeader = (doc.corrected_fields || {}).header || {};
        const headerKeys = doc.requested_fields.filter((k) => k in extractedHeader || k in correctedHeader);

        const headerUncertainMap = {};
        ((doc.extracted_fields || {}).header_uncertain_fields || []).forEach((u) => {
            if (u && u.field) headerUncertainMap[u.field] = u.note;
        });

        const headerHtml = headerKeys
            .map((key) => {
                const original = extractedHeader[key];
                const current = correctedHeader[key] ?? original ?? '';
                const note = headerUncertainMap[key];
                return `
                <div class="field-edit-row" data-key="${key}">
                    <label>${fieldLabels[key] || key}</label>
                    <input type="text" value="${esc(current)}" data-original="${esc(original)}">
                    ${note ? `<div class="note">⚠ ${esc(note)}</div>` : ''}
                    <div class="correctness-toggle">
                        <button type="button" class="mark-correct" data-key="${key}">✓ Correct</button>
                        <button type="button" class="mark-incorrect" data-key="${key}">✕ Incorrect</button>
                    </div>
                </div>`;
            })
            .join('');

        const extractedItems = (doc.extracted_fields || {}).line_items || [];
        const correctedItems = (doc.corrected_fields || {}).line_items || extractedItems;
        const requestedItemKeys = lineItemFieldKeys.filter((k) => extractedItems.some((i) => k in i) || correctedItems.some((i) => k in i))
            .length ? lineItemFieldKeys.filter((k) => extractedItems.some((i) => k in i) || correctedItems.some((i) => k in i))
            : doc.requested_fields.filter((k) => lineItemFieldKeys.includes(k));

        function itemRowHtml(item, rowIdx) {
            const original = extractedItems[rowIdx] || {};
            const uncertainMap = {};
            (original.uncertain_fields || []).forEach((u) => { if (u && u.field) uncertainMap[u.field] = u.note; });
            const cells = requestedItemKeys
                .map((k) => {
                    const val = item[k] ?? '';
                    const origVal = original[k] ?? '';
                    const note = uncertainMap[k];
                    const showToggle = k === 'serial_number' || Boolean(note);
                    return `<td>
                        <input type="text" value="${esc(val)}" data-original="${esc(origVal)}" data-row="${rowIdx}" data-key="${k}">
                        ${note ? `<div class="note">⚠ ${esc(note)}</div>` : ''}
                        ${showToggle ? `<div class="correctness-toggle">
                            <button type="button" class="mark-correct" data-row="${rowIdx}" data-key="${k}">✓</button>
                            <button type="button" class="mark-incorrect" data-row="${rowIdx}" data-key="${k}">✕</button>
                        </div>` : ''}
                    </td>`;
                })
                .join('');
            return `<tr data-row="${rowIdx}">${cells}<td><button type="button" class="remove-btn removeRowBtn" data-row="${rowIdx}" title="Remove row">✕</button></td></tr>`;
        }

        const itemsTableHtml = requestedItemKeys.length
            ? `<table class="line-items-table" id="lineItemsTable">
                <thead><tr>${requestedItemKeys.map((k) => `<th>${fieldLabels[k] || k}</th>`).join('')}<th></th></tr></thead>
                <tbody>${correctedItems.map((item, idx) => itemRowHtml(item, idx)).join('')}</tbody>
               </table>
               <button type="button" class="btn btn-secondary" id="addLineBtn" style="margin-top:10px; font-size:12px; padding:6px 12px;">+ Add Line</button>`
            : '<p class="helper-text">No line items were extracted for this document.</p>';

        formBody.innerHTML = `
            <div class="badge ${doc.tier}" style="margin-bottom:16px;">${TIER_LABELS[doc.tier] || doc.tier} · ${fmtConfidence(doc.confidence_score)}</div>
            ${headerHtml || '<p class="helper-text">No document-level fields were extracted.</p>'}
            <label class="section-label" style="margin-top:16px;">Line items</label>
            ${itemsTableHtml}
            <div id="matchingSection"></div>
        `;

        formBody.querySelectorAll('.field-edit-row .mark-correct, .field-edit-row .mark-incorrect').forEach((btn) => {
            btn.addEventListener('click', () => {
                const key = btn.dataset.key;
                const isCorrect = btn.classList.contains('mark-correct');
                fieldStates.header[key] = isCorrect ? 'correct' : 'incorrect';
                const row = formBody.querySelector(`.field-edit-row[data-key="${key}"]`);
                toggleGroup(row, btn, isCorrect);
                if (isCorrect) row.querySelector('input').value = row.querySelector('input').dataset.original;
            });
        });

        function wireItemToggle(btn) {
            btn.addEventListener('click', () => {
                const rowIdx = btn.dataset.row, key = btn.dataset.key;
                const isCorrect = btn.classList.contains('mark-correct');
                fieldStates.items[`${rowIdx}:${key}`] = isCorrect ? 'correct' : 'incorrect';
                toggleGroup(btn.closest('td'), btn, isCorrect);
                const input = formBody.querySelector(`input[data-row="${rowIdx}"][data-key="${key}"]`);
                if (isCorrect) input.value = input.dataset.original;
            });
        }
        formBody.querySelectorAll('td .mark-correct, td .mark-incorrect').forEach(wireItemToggle);

        formBody.querySelectorAll('.removeRowBtn').forEach((btn) => {
            btn.addEventListener('click', () => btn.closest('tr').remove());
        });

        const addLineBtn = document.getElementById('addLineBtn');
        if (addLineBtn) {
            addLineBtn.addEventListener('click', () => {
                const tbody = document.querySelector('#lineItemsTable tbody');
                const newIdx = tbody.querySelectorAll('tr').length + 1000; // high index = clearly a new/manual row
                const cells = requestedItemKeys
                    .map((k) => `<td><input type="text" value="" data-original="" data-row="${newIdx}" data-key="${k}"></td>`)
                    .join('');
                const tr = document.createElement('tr');
                tr.dataset.row = newIdx;
                tr.innerHTML = `${cells}<td><button type="button" class="remove-btn removeRowBtn" data-row="${newIdx}" title="Remove row">✕</button></td>`;
                tbody.appendChild(tr);
                tr.querySelector('.removeRowBtn').addEventListener('click', () => tr.remove());
            });
        }

        renderMatchingSection(doc);
    }

    let allPOsCache = null;
    async function loadAllPOs() {
        if (!allPOsCache) allPOsCache = await fetch('/api/purchase-orders').then((r) => r.json());
        return allPOsCache;
    }

    async function runMatching() {
        const btn = document.getElementById('runMatchBtn') || document.getElementById('reRunMatchBtn');
        if (btn) { btn.disabled = true; btn.textContent = 'Matching…'; }
        await fetch(`/api/documents/${docId}/match`, { method: 'POST' });
        await loadDoc();
    }

    async function renderMatchingSection(doc) {
        const section = document.getElementById('matchingSection');
        if (!section) return;
        const poNumber = doc.linked_po_number;

        if (!poNumber) {
            section.innerHTML = `
                <label class="section-label" style="margin-top:20px;">PO Item Matching</label>
                <p class="helper-text">No LPO/PO number was extracted from this document — matching is unavailable.</p>`;
            return;
        }

        const pos = await loadAllPOs();
        const po = pos.find((p) => p.po_number === poNumber);
        if (!po) {
            section.innerHTML = `
                <label class="section-label" style="margin-top:20px;">PO Item Matching</label>
                <p class="helper-text">No purchase order found with number "${esc(poNumber)}". <a href="/purchase-orders">Create one</a> to enable matching.</p>`;
            return;
        }

        if (doc.matching_status !== 'complete') {
            section.innerHTML = `
                <label class="section-label" style="margin-top:20px;">PO Item Matching</label>
                <p class="helper-text">Linked to PO ${esc(poNumber)} (${esc(po.vendor)}, ${(po.line_items || []).length} line items).</p>
                <button type="button" class="btn btn-secondary" id="runMatchBtn" style="font-size:12px; padding:6px 12px;">Run Matching</button>`;
            document.getElementById('runMatchBtn').addEventListener('click', runMatching);
            return;
        }

        const items = (doc.corrected_fields || {}).line_items || (doc.extracted_fields || {}).line_items || [];
        const results = doc.matching_result || [];
        const rows = items
            .map((item, idx) => {
                const r = results[idx] || {};
                const options = (po.line_items || [])
                    .map((pi) => {
                        const pid = String(pi.item_id || pi.item_description);
                        const selected = pid === r.matched_po_item_id ? 'selected' : '';
                        return `<option value="${esc(pid)}" ${selected}>${esc(pi.item_description)}</option>`;
                    })
                    .join('');
                const statusBadge =
                    r.match_status === 'confirmed'
                        ? '<span class="badge auto_approved">Confirmed</span>'
                        : r.match_status === 'matched'
                          ? `<span class="badge needs_review">Matched · ${Math.round((r.match_confidence || 0) * 100)}%</span>`
                          : '<span class="badge manual_entry">Unmatched</span>';
                return `<tr>
                    <td>${esc(item.item_description)}</td>
                    <td><select class="matchSelect" data-idx="${idx}"><option value="">— none —</option>${options}</select></td>
                    <td>${statusBadge}</td>
                    <td><button type="button" class="btn btn-secondary confirmMatchBtn" data-idx="${idx}" style="font-size:12px; padding:6px 10px;">Confirm</button></td>
                </tr>`;
            })
            .join('');

        section.innerHTML = `
            <label class="section-label" style="margin-top:20px;">PO Item Matching — ${esc(poNumber)}</label>
            <table class="line-items-table">
                <thead><tr><th>Delivered Item</th><th>Matched PO Item</th><th>Status</th><th></th></tr></thead>
                <tbody>${rows}</tbody>
            </table>
            <button type="button" class="btn btn-secondary" id="reRunMatchBtn" style="margin-top:10px; font-size:12px; padding:6px 12px;">↻ Re-run Matching</button>`;

        document.getElementById('reRunMatchBtn').addEventListener('click', runMatching);
        section.querySelectorAll('.confirmMatchBtn').forEach((btn) => {
            btn.addEventListener('click', async () => {
                const idx = btn.dataset.idx;
                const select = section.querySelector(`.matchSelect[data-idx="${idx}"]`);
                if (!select.value) return;
                btn.disabled = true;
                await fetch(`/api/documents/${docId}/match/${idx}/confirm`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ po_item_id: select.value }),
                });
                await loadDoc();
            });
        });
    }

    function render(doc) {
        currentDoc = doc;
        reviewFilename.textContent = doc.filename;
        const idpBadge = doc.idp_used ? ' · IDP: On' : '';
        reviewSubtitle.textContent = `${doc.model_used}${doc.status === 'complete' ? ' · ' + fmtConfidence(doc.confidence_score) : ''}${idpBadge}`;
        previewImage.src = `/api/documents/${docId}/preview.png?t=${Date.now()}`;

        if (IN_PROGRESS.includes(doc.status)) {
            renderProcessing();
            if (!pollTimer) pollTimer = setInterval(loadDoc, 2000);
        } else {
            if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
            if (doc.status === 'failed') renderFailed(doc);
            else renderComplete(doc);
        }
    }

    async function loadDoc() {
        const doc = await fetch(`/api/documents/${docId}`).then((r) => r.json());
        render(doc);
    }

    async function collectSavePayload() {
        const accuracyResults = [];
        const headerCorrections = {};

        formBody.querySelectorAll('.field-edit-row').forEach((row) => {
            const key = row.dataset.key;
            const input = row.querySelector('input');
            const toggle = fieldStates.header[key];
            if (toggle) {
                accuracyResults.push({ field: key, line_item_index: null, extracted_value: input.dataset.original, is_correct: toggle === 'correct', corrected_value: toggle === 'incorrect' ? input.value : null });
            } else if (input.value !== input.dataset.original) {
                headerCorrections[key] = input.value;
            }
        });

        const lineItemInputs = Array.from(formBody.querySelectorAll('#lineItemsTable td input[data-row]'));
        const rowOrder = [...new Set(Array.from(formBody.querySelectorAll('#lineItemsTable tbody tr')).map((tr) => tr.dataset.row))];
        const lineItems = rowOrder.map((rowIdx) => {
            const row = {};
            lineItemInputs.filter((el) => el.dataset.row === rowIdx).forEach((el) => { row[el.dataset.key] = el.value; });
            return row;
        });

        lineItemInputs.forEach((input) => {
            const rowIdx = input.dataset.row, key = input.dataset.key;
            const toggle = fieldStates.items[`${rowIdx}:${key}`];
            if (toggle) {
                accuracyResults.push({ field: key, line_item_index: Number(rowIdx), extracted_value: input.dataset.original, is_correct: toggle === 'correct', corrected_value: toggle === 'incorrect' ? input.value : null });
            }
        });

        return { accuracyResults, headerCorrections, lineItems };
    }

    async function save() {
        if (!currentDoc || currentDoc.status !== 'complete') return true;
        const { accuracyResults, headerCorrections, lineItems } = await collectSavePayload();
        const correctedFields = {};
        if (Object.keys(headerCorrections).length) correctedFields.header = headerCorrections;
        if (lineItems.length) correctedFields.line_items = lineItems;

        if (accuracyResults.length) {
            await fetch('/api/accuracy/log', {
                method: 'POST', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ document_id: docId, results: accuracyResults }),
            });
        }
        if (Object.keys(correctedFields).length) {
            await fetch(`/api/documents/${docId}`, {
                method: 'PATCH', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ corrected_fields: correctedFields }),
            });
        }
        return true;
    }

    saveBtn.addEventListener('click', async () => {
        saveBtn.disabled = true;
        await save();
        window.location.href = '/results';
    });
    saveNextBtn.addEventListener('click', async () => {
        saveNextBtn.disabled = true;
        await save();
        const next = nextBtn.dataset.target;
        if (next) goTo(next);
        else window.location.href = '/results';
    });

    (async function init() {
        await loadFieldMeta();
        await Promise.all([loadDoc(), loadQueue()]);
    })();
})();
