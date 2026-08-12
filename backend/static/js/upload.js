(function () {
    const MAX_FILES = 10;
    const MAX_MB = 50;
    const ALLOWED = ['.pdf', '.jpg', '.jpeg', '.png'];

    const dropzone = document.getElementById('dropzone');
    const fileInput = document.getElementById('fileInput');
    const fileList = document.getElementById('fileList');
    const continueBtn = document.getElementById('continueBtn');
    const errorText = document.getElementById('errorText');

    let selectedFiles = [];

    function showError(msg) {
        errorText.textContent = msg;
        errorText.style.display = msg ? 'block' : 'none';
    }

    function extOf(name) {
        const i = name.lastIndexOf('.');
        return i >= 0 ? name.slice(i).toLowerCase() : '';
    }

    function renderList() {
        fileList.innerHTML = '';
        selectedFiles.forEach((file, idx) => {
            const li = document.createElement('li');
            li.className = 'file-row';
            const sizeMb = (file.size / (1024 * 1024)).toFixed(1);
            li.innerHTML = `
                <span>${file.name} <span class="file-meta">(${sizeMb}MB)</span></span>
                <button class="remove-btn" data-idx="${idx}" title="Remove">✕</button>
            `;
            fileList.appendChild(li);
        });
        fileList.querySelectorAll('.remove-btn').forEach((btn) => {
            btn.addEventListener('click', () => {
                selectedFiles.splice(Number(btn.dataset.idx), 1);
                renderList();
            });
        });
        continueBtn.disabled = selectedFiles.length === 0;
    }

    function addFiles(fileArray) {
        showError('');
        for (const file of fileArray) {
            if (selectedFiles.length >= MAX_FILES) {
                showError(`Maximum ${MAX_FILES} files per batch.`);
                break;
            }
            if (!ALLOWED.includes(extOf(file.name))) {
                showError(`"${file.name}" is not a supported file type.`);
                continue;
            }
            if (file.size > MAX_MB * 1024 * 1024) {
                showError(`"${file.name}" exceeds the ${MAX_MB}MB limit.`);
                continue;
            }
            selectedFiles.push(file);
        }
        renderList();
    }

    dropzone.addEventListener('click', () => fileInput.click());
    fileInput.addEventListener('change', (e) => addFiles(Array.from(e.target.files)));

    ['dragenter', 'dragover'].forEach((evt) =>
        dropzone.addEventListener(evt, (e) => {
            e.preventDefault();
            dropzone.classList.add('dragover');
        })
    );
    ['dragleave', 'drop'].forEach((evt) =>
        dropzone.addEventListener(evt, (e) => {
            e.preventDefault();
            dropzone.classList.remove('dragover');
        })
    );
    dropzone.addEventListener('drop', (e) => addFiles(Array.from(e.dataTransfer.files)));

    continueBtn.addEventListener('click', async () => {
        continueBtn.disabled = true;
        continueBtn.textContent = 'Uploading…';
        showError('');

        const formData = new FormData();
        selectedFiles.forEach((f) => formData.append('files', f));

        try {
            const res = await fetch('/api/upload', { method: 'POST', body: formData });
            if (!res.ok) {
                const detail = await res.text();
                throw new Error(detail || `Upload failed (${res.status})`);
            }
            const data = await res.json();
            if (data.rejected && data.rejected.length) {
                const msgs = data.rejected.map((r) => `${r.filename}: ${r.reason}`).join('; ');
                showError(`Some files were rejected — ${msgs}`);
            }
            if (data.files.length === 0) {
                continueBtn.disabled = false;
                continueBtn.textContent = 'Upload & Continue →';
                return;
            }
            window.location.href = `/select-fields?batch_id=${encodeURIComponent(data.batch_id)}`;
        } catch (err) {
            showError(err.message || 'Upload failed. Please try again.');
            continueBtn.disabled = false;
            continueBtn.textContent = 'Upload & Continue →';
        }
    });
})();
