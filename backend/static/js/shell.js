// Shared across every page: sidebar folder counts (polled live), the persistent threshold
// control, and the upload modal. Pages listen for `grn:threshold-changed` and
// `grn:upload-complete` custom events to refresh whatever they're showing.
window.GRN = (function () {
    const COUNTS_POLL_MS = 3000;
    const THRESHOLD_STORAGE_KEY = 'grn_threshold';

    const thresholdSlider = document.getElementById('sidebarThresholdSlider');
    const thresholdValue = document.getElementById('sidebarThresholdValue');
    const exportBtn = document.getElementById('sidebarExportBtn');
    const searchInput = document.getElementById('globalSearch');

    function getThreshold() {
        const stored = sessionStorage.getItem(THRESHOLD_STORAGE_KEY);
        return stored !== null ? Number(stored) : Number(thresholdSlider.value);
    }

    function setThreshold(value, { silent } = {}) {
        thresholdSlider.value = value;
        thresholdValue.textContent = `${value}%`;
        sessionStorage.setItem(THRESHOLD_STORAGE_KEY, String(value));
        exportBtn.href = `/api/export.csv?threshold=${value}`;
        if (!silent) {
            document.dispatchEvent(new CustomEvent('grn:threshold-changed', { detail: { threshold: value } }));
        }
    }

    async function refreshCounts() {
        try {
            const threshold = getThreshold();
            const res = await fetch(`/api/queue-counts?threshold=${threshold}`);
            if (!res.ok) return;
            const counts = await res.json();
            Object.keys(counts).forEach((key) => {
                const el = document.getElementById(`count-${key}`);
                if (el) el.textContent = counts[key];
            });
        } catch (err) {
            // transient network hiccup — next poll retries
        }
    }

    function highlightActiveFolder() {
        const params = new URLSearchParams(window.location.search);
        const folder = params.get('folder') || 'inbox';
        document.querySelectorAll('.nav-item[data-folder]').forEach((el) => {
            el.classList.toggle('active', el.dataset.folder === folder);
        });
    }

    let searchDebounce = null;
    if (searchInput) {
        searchInput.addEventListener('input', () => {
            clearTimeout(searchDebounce);
            searchDebounce = setTimeout(() => {
                document.dispatchEvent(new CustomEvent('grn:search-changed', { detail: { query: searchInput.value.trim().toLowerCase() } }));
            }, 150);
        });
    }

    thresholdSlider.addEventListener('input', () => setThreshold(Number(thresholdSlider.value)));

    // ---- Upload modal ----
    const overlay = document.getElementById('uploadModalOverlay');
    const openBtn = document.getElementById('sidebarUploadBtn');
    const closeBtn = document.getElementById('uploadModalClose');
    const cancelBtn = document.getElementById('uploadModalCancel');
    const dropzone = document.getElementById('uploadDropzone');
    const fileInput = document.getElementById('uploadFileInput');
    const fileListEl = document.getElementById('uploadFileList');
    const fieldGrid = document.getElementById('uploadFieldGrid');
    const startBtn = document.getElementById('uploadStartBtn');
    const errorText = document.getElementById('uploadErrorText');

    const MAX_FILES = 10;
    const MAX_MB = 50;
    const ALLOWED = ['.pdf', '.jpg', '.jpeg', '.png'];
    let selectedFiles = [];
    let fieldsLoaded = false;

    function showUploadError(msg) {
        errorText.textContent = msg;
        errorText.style.display = msg ? 'block' : 'none';
    }

    function extOf(name) {
        const i = name.lastIndexOf('.');
        return i >= 0 ? name.slice(i).toLowerCase() : '';
    }

    function renderFileList() {
        fileListEl.innerHTML = selectedFiles
            .map(
                (file, idx) => `
            <li class="file-row">
                <span>${file.name} <span class="file-meta">(${(file.size / (1024 * 1024)).toFixed(1)}MB)</span></span>
                <button class="remove-btn" data-idx="${idx}" title="Remove">✕</button>
            </li>`
            )
            .join('');
        fileListEl.querySelectorAll('.remove-btn').forEach((btn) => {
            btn.addEventListener('click', () => {
                selectedFiles.splice(Number(btn.dataset.idx), 1);
                renderFileList();
                startBtn.disabled = selectedFiles.length === 0;
            });
        });
    }

    function addFiles(files) {
        showUploadError('');
        for (const file of files) {
            if (selectedFiles.length >= MAX_FILES) { showUploadError(`Maximum ${MAX_FILES} files per batch.`); break; }
            if (!ALLOWED.includes(extOf(file.name))) { showUploadError(`"${file.name}" is not a supported file type.`); continue; }
            if (file.size > MAX_MB * 1024 * 1024) { showUploadError(`"${file.name}" exceeds the ${MAX_MB}MB limit.`); continue; }
            selectedFiles.push(file);
        }
        renderFileList();
        startBtn.disabled = selectedFiles.length === 0;
    }

    async function ensureFieldsLoaded() {
        if (fieldsLoaded) return;
        const fields = await fetch('/api/fields').then((r) => r.json());
        const group = (label, list) => `
            <label class="section-label" style="margin-top:12px; font-size:12px;">${label}</label>
            <div class="field-grid">
                ${list.map((f) => `
                    <label class="field-checkbox">
                        <input type="checkbox" name="uploadField" value="${f.key}" ${f.default_enabled ? 'checked' : ''}>
                        ${f.label}
                    </label>`).join('')}
            </div>`;
        fieldGrid.innerHTML = group('Document fields', fields.filter((f) => f.scope === 'header'))
            + group('Line item fields', fields.filter((f) => f.scope === 'line_item'));
        fieldsLoaded = true;
    }

    function openModal() {
        selectedFiles = [];
        renderFileList();
        showUploadError('');
        startBtn.disabled = true;
        startBtn.textContent = 'Upload & Extract';
        ensureFieldsLoaded();
        overlay.style.display = 'flex';
    }
    function closeModal() { overlay.style.display = 'none'; }

    openBtn.addEventListener('click', openModal);
    closeBtn.addEventListener('click', closeModal);
    cancelBtn.addEventListener('click', closeModal);
    dropzone.addEventListener('click', () => fileInput.click());
    fileInput.addEventListener('change', (e) => addFiles(Array.from(e.target.files)));
    ['dragenter', 'dragover'].forEach((evt) => dropzone.addEventListener(evt, (e) => { e.preventDefault(); dropzone.classList.add('dragover'); }));
    ['dragleave', 'drop'].forEach((evt) => dropzone.addEventListener(evt, (e) => { e.preventDefault(); dropzone.classList.remove('dragover'); }));
    dropzone.addEventListener('drop', (e) => addFiles(Array.from(e.dataTransfer.files)));

    startBtn.addEventListener('click', async () => {
        startBtn.disabled = true;
        startBtn.textContent = 'Uploading…';
        showUploadError('');

        const formData = new FormData();
        selectedFiles.forEach((f) => formData.append('files', f));

        try {
            const uploadRes = await fetch('/api/upload', { method: 'POST', body: formData });
            if (!uploadRes.ok) throw new Error(`Upload failed (${uploadRes.status})`);
            const uploadData = await uploadRes.json();
            if (uploadData.rejected && uploadData.rejected.length) {
                showUploadError(uploadData.rejected.map((r) => `${r.filename}: ${r.reason}`).join('; '));
            }
            if (uploadData.files.length === 0) {
                startBtn.disabled = false;
                startBtn.textContent = 'Upload & Extract';
                return;
            }

            const fields = Array.from(document.querySelectorAll('input[name="uploadField"]:checked')).map((el) => el.value);
            const model = document.querySelector('input[name="uploadModel"]:checked').value;
            const extractRes = await fetch('/api/extract', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ batch_id: uploadData.batch_id, fields, model, threshold: getThreshold() }),
            });
            if (!extractRes.ok) {
                const detail = await extractRes.json().catch(() => ({}));
                throw new Error(detail.detail || `Could not start extraction (${extractRes.status})`);
            }

            closeModal();
            refreshCounts();
            document.dispatchEvent(new CustomEvent('grn:upload-complete', { detail: { batchId: uploadData.batch_id } }));
            if (!window.location.search.includes('folder=inbox') && new URLSearchParams(window.location.search).get('folder')) {
                window.location.href = '/?folder=inbox';
            }
        } catch (err) {
            showUploadError(err.message || 'Upload failed. Please try again.');
        } finally {
            startBtn.disabled = false;
            startBtn.textContent = 'Upload & Extract';
        }
    });

    // ---- init ----
    (async function init() {
        const settings = await fetch('/api/settings').then((r) => r.json());
        const stored = sessionStorage.getItem(THRESHOLD_STORAGE_KEY);
        setThreshold(stored !== null ? Number(stored) : settings.default_auto_approve_threshold, { silent: true });
        highlightActiveFolder();
        refreshCounts();
        setInterval(refreshCounts, COUNTS_POLL_MS);
    })();

    return { getThreshold, setThreshold, refreshCounts };
})();
