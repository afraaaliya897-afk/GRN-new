(function () {
    const dashCards = document.getElementById('dashCards');
    const distributionBody = document.getElementById('distributionBody');

    const TIERS = [
        { key: 'auto_approved', label: 'Auto-Approved', tone: 'green' },
        { key: 'needs_review', label: 'Needs Review', tone: 'yellow' },
        { key: 'manual_entry', label: 'Manual Entry', tone: 'red' },
    ];

    function renderCards(summary) {
        const tierCards = TIERS.map(
            (t) => `
            <a href="/results?tier=${t.key}" class="stat-card ${t.tone} linkable">
                <div class="stat-value">${summary[t.key]}</div>
                <div class="stat-label">${t.label}</div>
            </a>`
        ).join('');
        const totalCard = `
            <div class="stat-card dark">
                <div class="stat-value">${summary.total}</div>
                <div class="stat-label">Total Documents</div>
            </div>`;
        dashCards.innerHTML = tierCards + totalCard;
    }

    const TONE_COLOR = { green: '#10B981', yellow: '#F59E0B', red: '#F43F5E' };
    const DONUT_R = 15.9155;
    const DONUT_C = 2 * Math.PI * DONUT_R;
    const GAP_DEG = 3; // small angular gap between segments, like the old bar's 2px gaps

    function polarToCartesian(cx, cy, r, angleDeg) {
        const rad = ((angleDeg - 90) * Math.PI) / 180;
        return { x: cx + r * Math.cos(rad), y: cy + r * Math.sin(rad) };
    }

    function describeArc(cx, cy, r, startAngle, endAngle) {
        const start = polarToCartesian(cx, cy, r, endAngle);
        const end = polarToCartesian(cx, cy, r, startAngle);
        const largeArcFlag = endAngle - startAngle <= 180 ? '0' : '1';
        return `M ${start.x} ${start.y} A ${r} ${r} 0 ${largeArcFlag} 0 ${end.x} ${end.y}`;
    }

    function renderDistribution(summary) {
        if (summary.total === 0) {
            distributionBody.innerHTML = `<div class="empty-state">No processed documents yet.</div>`;
            return;
        }
        const segments = TIERS.map((t) => ({ ...t, value: summary[t.key], pct: (summary[t.key] / summary.total) * 100 })).filter(
            (s) => s.value > 0
        );
        const multiSegment = segments.length > 1;

        let cumulativeDeg = 0;
        const arcsHtml = segments
            .map((s) => {
                const sweepDeg = (s.value / summary.total) * 360;
                const gap = multiSegment ? GAP_DEG : 0;
                const startAngle = cumulativeDeg + gap / 2;
                const endAngle = cumulativeDeg + sweepDeg - gap / 2;
                cumulativeDeg += sweepDeg;
                const path = describeArc(18, 18, DONUT_R, Math.max(startAngle, 0), Math.max(endAngle, startAngle));
                return `<path class="donut-segment" d="${path}" stroke="${TONE_COLOR[s.tone]}" fill="none">
                    <title>${s.label}: ${s.value} (${Math.round(s.pct)}%)</title>
                </path>`;
            })
            .join('');

        const donutHtml = `
            <svg viewBox="0 0 36 36" class="donut-chart" role="img" aria-label="Document distribution by review tier">
                ${arcsHtml}
                <text x="18" y="17.5" text-anchor="middle" class="donut-center-value">${summary.total}</text>
                <text x="18" y="23" text-anchor="middle" class="donut-center-label">Total</text>
            </svg>`;

        const legendHtml = segments
            .map(
                (s) => `
            <div class="dist-legend-item">
                <span class="dist-swatch ${s.tone}"></span>
                ${s.label} <span class="dist-legend-value">${s.value} (${Math.round(s.pct)}%)</span>
            </div>`
            )
            .join('');

        distributionBody.innerHTML = `<div class="donut-row">${donutHtml}<div class="dist-legend">${legendHtml}</div></div>`;
    }

    async function load() {
        const res = await fetch('/api/results');
        const data = await res.json();
        renderCards(data.summary);
        renderDistribution(data.summary);
    }

    load();
})();
