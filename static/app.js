document.addEventListener('DOMContentLoaded', () => {
  const themeToggle = document.getElementById('theme-toggle');
  if (themeToggle) {
    const key = 'domaincheck.theme';
    const lightHref = 'https://cdn.jsdelivr.net/npm/bootswatch@5.3.2/dist/zephyr/bootstrap.min.css';
    const darkHref = 'https://cdn.jsdelivr.net/npm/bootswatch@5.3.2/dist/darkly/bootstrap.min.css';
    const themeLink = document.getElementById('bootswatch-theme');
    const currentTheme = () => (document.documentElement.getAttribute('data-bs-theme') || 'light');
    const sunIcon = document.getElementById('theme-icon-sun');
    const moonIcon = document.getElementById('theme-icon-moon');
    const setTheme = (t) => {
      document.documentElement.setAttribute('data-bs-theme', t);
      try {
        window.localStorage.setItem(key, t);
      } catch (_) {
        // no-op
      }

       if (themeLink) {
         themeLink.setAttribute('href', t === 'dark' ? darkHref : lightHref);
       }
      // Show sun icon in dark mode (click to go light), moon in light mode (click to go dark)
      if (sunIcon && moonIcon) {
        sunIcon.classList.toggle('d-none', t !== 'dark');
        moonIcon.classList.toggle('d-none', t !== 'light');
      } else {
        themeToggle.textContent = t === 'dark' ? 'Light mode' : 'Dark mode';
      }
      themeToggle.setAttribute('aria-pressed', t === 'dark' ? 'true' : 'false');
    };

    setTheme(currentTheme());
    themeToggle.addEventListener('click', () => {
      const next = currentTheme() === 'dark' ? 'light' : 'dark';
      // Smooth theme switch: fade out, swap, fade in
      document.body.style.transition = 'opacity 150ms ease';
      document.body.style.opacity = '0';
      setTimeout(() => {
        setTheme(next);
        // Wait for stylesheet to apply then fade back in
        requestAnimationFrame(() => {
          requestAnimationFrame(() => {
            document.body.style.opacity = '1';
            setTimeout(() => { document.body.style.transition = ''; }, 200);
          });
        });
      }, 150);
    });
  }

  const qcFilter = document.getElementById('quick-check-filter');
  if (qcFilter) {
    const tbody = document.querySelector('#quick-check-history tbody');
    const rows = tbody ? Array.from(tbody.querySelectorAll('tr')) : [];
    const apply = () => {
      const q = (qcFilter.value || '').trim().toLowerCase();
      for (const tr of rows) {
        const text = (tr.innerText || tr.textContent || '').toLowerCase();
        tr.classList.toggle('d-none', !!q && !text.includes(q));
      }
    };
    qcFilter.addEventListener('input', apply);
    apply();
  }

  // Auto-dismiss flash alerts
  const alerts = Array.from(document.querySelectorAll('.alert'));
  for (const el of alerts) {
    const ms = el.classList.contains('alert-danger') ? 0 : 4500;
    if (!ms) continue;
    window.setTimeout(() => {
      el.classList.add('opacity-0');
      el.style.transition = 'opacity 240ms ease';
      window.setTimeout(() => el.remove(), 260);
    }, ms);
  }

  // Click-to-copy for code blocks and inline code
  const copyTargets = Array.from(document.querySelectorAll('pre.codeblock, code'));
  for (const el of copyTargets) {
    const text = (el.innerText || el.textContent || '').trim();
    if (!text) continue;
    if (text.length > 8000) continue;

    el.classList.add('copyable');
    el.addEventListener('click', async (e) => {
      if (window.getSelection && String(window.getSelection())) return;
      e.preventDefault();
      try {
        if (navigator.clipboard && navigator.clipboard.writeText) {
          await navigator.clipboard.writeText(text);
        } else {
          const ta = document.createElement('textarea');
          ta.value = text;
          ta.setAttribute('readonly', '');
          ta.style.position = 'absolute';
          ta.style.left = '-9999px';
          document.body.appendChild(ta);
          ta.select();
          document.execCommand('copy');
          ta.remove();
        }

        el.classList.add('copied');
        window.setTimeout(() => el.classList.remove('copied'), 900);
      } catch (_) {
        // no-op
      }
    });
  }

  const bulkBtn = document.getElementById('bulk-delete-btn');
  const bulkCheckBtn = document.getElementById('bulk-check-btn');
  const selectedCountEl = document.getElementById('bulk-selected-count');
  const bulkHelpText = document.getElementById('bulk-help-text');
  const selectAll = document.getElementById('domains-select-all');
  const selects = Array.from(document.querySelectorAll('input.domain-select'));
  const updateBulkBtn = () => {
    const checkedCount = selects.filter((c) => c.checked).length;
    const anyChecked = checkedCount > 0;
    if (bulkBtn) bulkBtn.disabled = !anyChecked;
    if (bulkCheckBtn) bulkCheckBtn.disabled = !anyChecked;
    if (selectedCountEl) selectedCountEl.textContent = String(checkedCount);
    if (bulkHelpText) bulkHelpText.classList.toggle('d-none', anyChecked);
  };

  const updateBulkCheckBtn = () => {
    if (!bulkCheckBtn) return;
    const checkedCount = selects.filter((c) => c.checked).length;
    if (checkedCount > 0) {
      bulkCheckBtn.textContent = `Run checks (${checkedCount})`;
    } else {
      bulkCheckBtn.textContent = 'Run checks';
    }
  };

  if (selectAll && selects.length) {
    selectAll.addEventListener('change', () => {
      for (const c of selects) c.checked = selectAll.checked;
      updateBulkBtn();
      updateBulkCheckBtn();
    });
  }

  for (const c of selects) {
    c.addEventListener('change', () => {
      if (selectAll) {
        const allChecked = selects.every((x) => x.checked);
        const noneChecked = selects.every((x) => !x.checked);
        selectAll.indeterminate = !allChecked && !noneChecked;
        selectAll.checked = allChecked;
      }
      updateBulkBtn();
      updateBulkCheckBtn();
    });
  }

  updateBulkBtn();
  updateBulkCheckBtn();

  const fillFormWithSelectedDomains = (form) => {
    if (!form) return;
    const existing = Array.from(form.querySelectorAll('input[name="domain_id"]'));
    for (const el of existing) el.remove();

    const checked = selects.filter((c) => c.checked);
    for (const c of checked) {
      const v = c.value;
      if (!v) continue;
      const input = document.createElement('input');
      input.type = 'hidden';
      input.name = 'domain_id';
      input.value = v;
      form.appendChild(input);
    }
  };

  const bulkDeleteForm = document.getElementById('bulk-delete-form');
  if (bulkDeleteForm) {
    bulkDeleteForm.addEventListener('submit', () => fillFormWithSelectedDomains(bulkDeleteForm));
  }

  const bulkCheckForm = document.getElementById('bulk-check-form');
  if (bulkCheckForm) {
    bulkCheckForm.addEventListener('submit', () => fillFormWithSelectedDomains(bulkCheckForm));
  }

  // ══════════════════════════════════════════════════════════
  // TOOLS SYSTEM — favorites, handlers, dashboard injection
  // ══════════════════════════════════════════════════════════

  const TOOL_ORDER = [
    'nslookup','ping','traceroute','headers','whois','portscan',
    'dnsprop','mtr','smtptest','spfdkim','emaildeliv','geoip','reversedns',
    'virustotal','dataconv','qrcode','passhash'
  ];
  const TOOL_LABELS = {
    nslookup:'NSLookup', ping:'Ping', traceroute:'Traceroute',
    headers:'HTTP Headers', whois:'Whois', portscan:'Port scan',
    dnsprop:'DNS Propagation', mtr:'MTR', smtptest:'SMTP Test',
    spfdkim:'SPF/DKIM/DMARC', emaildeliv:'Email test',
    geoip:'IP Geolocation', reversedns:'Reverse DNS',
    passhash:'Password / Hash', dataconv:'Data Converter',
    qrcode:'QR Code Generator', virustotal:'VirusTotal'
  };
  const TOOL_META = {
    nslookup:   { icon: 'search',         color: '#3b82f6' },
    ping:       { icon: 'activity',       color: '#22c55e' },
    traceroute: { icon: 'git-branch',     color: '#f59e0b' },
    headers:    { icon: 'file-text',      color: '#8b5cf6' },
    whois:      { icon: 'info',           color: '#06b6d4' },
    portscan:   { icon: 'shield',         color: '#ef4444' },
    dnsprop:    { icon: 'globe',          color: '#6366f1' },
    mtr:        { icon: 'trending-up',    color: '#14b8a6' },
    smtptest:   { icon: 'mail',           color: '#f97316' },
    spfdkim:    { icon: 'check-circle',   color: '#10b981' },
    emaildeliv: { icon: 'send',           color: '#ec4899' },
    geoip:      { icon: 'map-pin',        color: '#e11d48' },
    reversedns: { icon: 'corner-up-left', color: '#64748b' },
    virustotal: { icon: 'shield',         color: '#394eff' },
    dataconv:   { icon: 'hard-drive',     color: '#0ea5e9' },
    qrcode:     { icon: 'maximize',       color: '#1e293b' },
    passhash:   { icon: 'key',            color: '#a855f7' }
  };
  // ── Server-backed favorites (per-user) ─────────────────
  let _favCache = [];
  let _favLoaded = false;

  async function loadFavorites() {
    try {
      const res = await fetch('/api/favorites', { headers: { 'Accept': 'application/json' } });
      const d = await res.json();
      if (d && d.ok) { _favCache = d.favorites || []; _favLoaded = true; }
    } catch (_) {}
    return _favCache;
  }

  function getFavorites() { return _favCache; }
  function isFav(id) { return _favCache.includes(id); }

  async function toggleFav(id) {
    const wasFav = _favCache.includes(id);
    // Optimistic update
    if (wasFav) { _favCache = _favCache.filter(f => f !== id); }
    else { _favCache.push(id); }
    // Sync to server
    try {
      await fetch('/api/favorites', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'Accept': 'application/json' },
        body: JSON.stringify({ tool_id: id, action: wasFav ? 'remove' : 'add' })
      });
    } catch (_) {
      // Revert on failure
      if (wasFav) { _favCache.push(id); } else { _favCache = _favCache.filter(f => f !== id); }
    }
    return _favCache.includes(id);
  }

  // ── Tool result modal helper ────────────────────────────
  let _toolModal = null;
  let _embeddedResultPanel = null;

  function getEmbeddedToolContext() {
    const onToolsPage = window.location.pathname === '/tools' || window.location.pathname === '/tools/';
    if (!onToolsPage) return null;
    const params = new URLSearchParams(window.location.search || '');
    if (params.get('embed') !== '1') return null;
    const toolId = (params.get('tool') || '').trim();
    if (!toolId) return null;
    return { toolId };
  }

  function getEmbeddedResultPanel() {
    if (_embeddedResultPanel) return _embeddedResultPanel;
    const wrap = document.createElement('div');
    wrap.id = 'embedded-tool-result-panel';
    wrap.className = 'embedded-tool-result-panel d-none';
    wrap.innerHTML = [
      '<div class="embedded-tool-result-head">',
      '  <div class="embedded-tool-result-title" id="embedded-tool-result-title">Result</div>',
      '  <button type="button" class="btn-close" aria-label="Close"></button>',
      '</div>',
      '<div class="embedded-tool-result-body" id="embedded-tool-result-body"></div>'
    ].join('');

    const closeBtn = wrap.querySelector('.btn-close');
    if (closeBtn) {
      closeBtn.addEventListener('click', () => {
        wrap.classList.add('d-none');
        const modalEl = document.getElementById('toolResultModal');
        if (modalEl) modalEl.dispatchEvent(new Event('hidden.bs.modal'));
      });
    }

    _embeddedResultPanel = {
      el: wrap,
      titleEl: wrap.querySelector('#embedded-tool-result-title'),
      bodyEl: wrap.querySelector('#embedded-tool-result-body')
    };
    return _embeddedResultPanel;
  }

  function showToolModal(title) {
    const embedCtx = getEmbeddedToolContext();
    if (embedCtx) {
      const target = document.querySelector(`.tools-grid-item[data-tool-id="${embedCtx.toolId}"] .tool-card .card-body`) ||
                     document.querySelector(`.tools-grid-item[data-tool-id="${embedCtx.toolId}"] .tool-card`) ||
                     document.querySelector(`.tools-grid-item[data-tool-id="${embedCtx.toolId}"]`);
      const panel = getEmbeddedResultPanel();
      if (!target || !panel || !panel.bodyEl) return { body: null, render: () => {} };

      if (!panel.el.parentElement) target.appendChild(panel.el);
      if (panel.titleEl) panel.titleEl.textContent = title || 'Result';
      panel.bodyEl.innerHTML = '';
      panel.el.classList.remove('d-none');
      return { body: panel.bodyEl, render: (html) => { panel.bodyEl.innerHTML = html; } };
    }

    const modalEl = document.getElementById('toolResultModal');
    const titleEl = document.getElementById('toolResultModalTitle');
    const bodyEl = document.getElementById('toolResultModalBody');
    if (!modalEl || !bodyEl) return { body: null, render: () => {} };
    if (!_toolModal) _toolModal = new bootstrap.Modal(modalEl);
    if (titleEl) titleEl.textContent = title || 'Result';
    bodyEl.innerHTML = '';
    _toolModal.show();
    return { body: bodyEl, render: (html) => { bodyEl.innerHTML = html; } };
  }

  // ── Generic tool helper ──────────────────────────────────
  const toolRunner = (formId, inputId, btnId, resultId, apiFn, toolLabel) => {
    const form = document.getElementById(formId);
    const input = document.getElementById(inputId);
    const btn = document.getElementById(btnId);
    if (!form || !input) return;
    if (form.dataset.bound) return; form.dataset.bound = '1';
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      const val = (input.value || '').trim();
      if (!val) return;
      const m = showToolModal(toolLabel || 'Result');
      if (btn) btn.disabled = true;
      m.render('<div class="text-secondary">Running…</div>');
      try {
        const html = await apiFn(val);
        m.render(html);
      } catch (_) {
        m.render('<div class="text-danger">Request failed.</div>');
      } finally {
        if (btn) btn.disabled = false;
      }
    });
  };

  // ── Shared formatting helpers ────────────────────────────
  const esc = (s) => String(s||'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;').replace(/'/g,'&#39;');
  function latencyClass(ms) { if (ms <= 30) return 'latency-good'; if (ms <= 100) return 'latency-ok'; return 'latency-bad'; }
  function latencyBar(ms, max) { const w = Math.min(100, Math.max(4, (ms / (max||1)) * 100)); const cls = latencyClass(ms); return `<span class="latency-bar ${cls}" style="width:${w}px" title="${ms.toFixed(1)}ms"></span>`; }

  // Robust clipboard copy — tries multiple strategies
  function copyText(text, btnEl) {
    const ok = () => { if (btnEl) { btnEl.textContent = 'Copied!'; setTimeout(() => { btnEl.textContent = 'Copy'; }, 1500); } };
    const fail = () => {
      // Ultimate fallback: prompt dialog so user can Ctrl+C
      window.prompt('Copy this password (Ctrl+C then Enter):', text);
      if (btnEl) { btnEl.textContent = 'Copy'; }
    };

    // Strategy 1: Clipboard API (only in secure contexts)
    if (window.isSecureContext && navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
      navigator.clipboard.writeText(text).then(ok).catch(() => execCopy(text, ok, fail));
      return;
    }

    execCopy(text, ok, fail);
  }
  function execCopy(text, ok, fail) {
    // Place the hidden input inside the open modal (if any) so Bootstrap's
    // focus-trap doesn't steal focus before execCommand can fire.
    const modalBody = document.getElementById('toolResultModalBody');
    const container = (modalBody && modalBody.offsetParent !== null) ? modalBody : document.body;
    const inp = document.createElement('input');
    inp.type = 'text';
    inp.value = text;
    inp.style.cssText = 'position:absolute;left:-9999px;top:0;opacity:0.01;';
    container.appendChild(inp);
    inp.focus();
    inp.select();
    inp.setSelectionRange(0, text.length);
    let copied = false;
    try { copied = document.execCommand('copy'); } catch (_) {}
    container.removeChild(inp);
    if (copied) { ok(); } else { fail(); }
  }

  // Parse traceroute raw lines into structured hops
  function parseTraceroute(lines) {
    const hops = []; let headerLine = '';
    for (const line of lines) {
      const trimmed = line.trim();
      if (trimmed.startsWith('traceroute') || trimmed.startsWith('mtr')) { headerLine = trimmed; continue; }
      // Match hop lines: "1  host (ip)  1.234 ms  1.234 ms  1.234 ms"
      const m = trimmed.match(/^\s*(\d+)\s+(.+)/);
      if (!m) continue;
      const hop = parseInt(m[1]);
      const rest = m[2];
      if (rest.trim() === '* * *') { hops.push({ hop, host: '*', ip: '', times: [], timeout: true }); continue; }
      // Extract all ms values
      const times = []; let tm; const msRe = /([\d.]+)\s*ms/g;
      while ((tm = msRe.exec(rest)) !== null) times.push(parseFloat(tm[1]));
      // Extract host/ip
      const hostMatch = rest.match(/^(\S+)\s+\(([^)]+)\)/);
      let host = '', ip = '';
      if (hostMatch) { host = hostMatch[1]; ip = hostMatch[2]; }
      else { const parts = rest.split(/\s+/); host = parts[0] || ''; }
      // Handle partial timeouts (e.g. "* * host (ip) 1.234 ms")
      const stars = (rest.match(/\*/g) || []).length;
      hops.push({ hop, host, ip, times, timeout: false, stars });
    }
    return { headerLine, hops };
  }

  function formatTracerouteTable(lines, toolName) {
    const { headerLine, hops } = parseTraceroute(lines);
    if (!hops.length) return `<div class="text-secondary">No hops detected.</div>`;
    const maxMs = Math.max(1, ...hops.flatMap(h => h.times));
    let html = `<div class="tool-result-explain">`;
    if (toolName === 'MTR') html += `MTR combines traceroute and ping to show the route packets take and measure latency at each hop. Lower latency and 0% loss indicate a healthy path.`;
    else html += `Traceroute shows each network hop between you and the destination. Each hop is a router along the path. Lower latency means faster routing. Timeouts (*) may indicate firewalls blocking ICMP.`;
    html += `</div>`;
    if (headerLine) html += `<div class="text-secondary small mb-2">${esc(headerLine)}</div>`;
    html += `<table class="tool-result-table"><thead><tr><th>#</th><th>Host</th><th>IP</th>`;
    html += `<th>Latency</th><th></th></tr></thead><tbody>`;
    for (const h of hops) {
      const avg = h.times.length ? (h.times.reduce((a,b)=>a+b,0)/h.times.length) : 0;
      const timesStr = h.timeout ? '<span class="text-secondary">* * *</span>' : h.times.length ? h.times.map(t => `${t.toFixed(1)}`).join(' / ') + ' ms' : (h.stars ? `${'* '.repeat(h.stars).trim()}` : '—');
      const bar = h.timeout ? '<span class="latency-bar latency-timeout" style="width:100px"></span>' : h.times.length ? latencyBar(avg, maxMs) : '';
      const hostDisplay = h.host === '*' ? '<span class="text-secondary">*</span>' : esc(h.host);
      const ipDisplay = h.ip ? `<span class="mono">${esc(h.ip)}</span>` : '';
      html += `<tr><td class="text-secondary">${h.hop}</td><td>${hostDisplay}</td><td>${ipDisplay}</td><td class="mono">${timesStr}</td><td>${bar}</td></tr>`;
    }
    html += `</tbody></table>`;
    const totalHops = hops.length;
    const timeouts = hops.filter(h => h.timeout).length;
    const lastHop = hops[hops.length - 1];
    const finalMs = lastHop && lastHop.times.length ? lastHop.times[lastHop.times.length - 1].toFixed(1) + ' ms' : '—';
    html += `<div class="tool-stat-grid mt-2"><div class="tool-stat-card"><div class="stat-value">${totalHops}</div><div class="stat-label">Hops</div></div><div class="tool-stat-card"><div class="stat-value">${timeouts}</div><div class="stat-label">Timeouts</div></div><div class="tool-stat-card"><div class="stat-value">${finalMs}</div><div class="stat-label">Final Latency</div></div></div>`;
    return html;
  }

  // ── SSE stream runner (for Traceroute / MTR) ────────────
  const sseRunner = (formId, inputId, btnId, resultId, urlFn, toolLabel) => {
    const form = document.getElementById(formId);
    const input = document.getElementById(inputId);
    const btn = document.getElementById(btnId);
    if (!form || !input) return;
    if (form.dataset.bound) return; form.dataset.bound = '1';
    let activeSource = null;

    form.addEventListener('submit', (e) => {
      e.preventDefault();
      const val = (input.value || '').trim();
      if (!val) return;
      if (activeSource) { activeSource.close(); activeSource = null; }
      const m = showToolModal(toolLabel || 'Result');
      if (btn) btn.disabled = true;
      const liveDiv = document.createElement('div');
      liveDiv.className = 'tool-output';
      m.body.appendChild(liveDiv);
      const statusDiv = document.createElement('div');
      statusDiv.className = 'tool-stream-status text-secondary mt-1';
      statusDiv.textContent = 'Connecting…';
      m.body.appendChild(statusDiv);
      const url = urlFn(val);
      const es = new EventSource(url);
      activeSource = es;
      let lineCount = 0;
      const rawLines = [];
      const cleanup = () => { if (activeSource) { activeSource.close(); activeSource = null; } if (btn) btn.disabled = false; };
      const finalize = () => {
        cleanup();
        m.body.innerHTML = formatTracerouteTable(rawLines, toolLabel);
      };
      es.onmessage = (ev) => {
        try {
          const msg = JSON.parse(ev.data);
          if (msg.type === 'line') {
            lineCount++;
            rawLines.push(msg.text);
            const el = document.createElement('div');
            el.className = 'tool-output-line tool-line-appear';
            el.textContent = msg.text;
            liveDiv.appendChild(el);
            statusDiv.textContent = `Receiving hop ${lineCount}…`;
          } else if (msg.type === 'done') {
            finalize();
          } else if (msg.type === 'error') {
            statusDiv.innerHTML = `<span class="text-danger">${msg.text}</span>`;
            cleanup();
          }
        } catch (_) {}
      };
      es.onerror = () => {
        if (lineCount > 0) finalize();
        else { statusDiv.innerHTML = '<span class="text-danger">Connection failed.</span>'; cleanup(); }
      };
      document.getElementById('toolResultModal').addEventListener('hidden.bs.modal', cleanup, { once: true });
    });
  };

  // ── Bind all tool handlers (safe to call multiple times) ─
  function bindToolHandlers() {
    // NSLookup
    (() => {
      const nsForm = document.getElementById('nslookup-form');
      const nsDomain = document.getElementById('nslookup-domain');
      const nsType = document.getElementById('nslookup-type');
      const nsBtn = document.getElementById('nslookup-btn');
      if (!nsForm || !nsDomain || !nsType || nsForm.dataset.bound) return;
      nsForm.dataset.bound = '1';
      const typeExplain = {
        ALL: 'Showing all available DNS record types for this domain.',
        A: 'A records map a domain to an IPv4 address.',
        AAAA: 'AAAA records map a domain to an IPv6 address.',
        MX: 'MX records specify mail servers responsible for receiving email. Lower priority values are preferred.',
        NS: 'NS records indicate which name servers are authoritative for this domain.',
        TXT: 'TXT records hold arbitrary text, commonly used for SPF, DKIM, and domain verification.',
        CNAME: 'CNAME records create an alias from one domain name to another.',
        SOA: 'SOA (Start of Authority) records contain administrative information about the zone.',
        CAA: 'CAA records specify which certificate authorities are allowed to issue certificates for this domain.',
        SRV: 'SRV records define the location of servers for specific services.',
        PTR: 'PTR records map an IP address back to a domain name (reverse DNS).'
      };

      function renderMxTable(mxHosts) {
        let h = `<table class="tool-result-table"><thead><tr><th>Priority</th><th>Mail Server</th><th>IP Address</th><th>Reverse DNS (PTR)</th></tr></thead><tbody>`;
        for (const mx of mxHosts) {
          const ips = [...(Array.isArray(mx.a)?mx.a:[]), ...(Array.isArray(mx.aaaa)?mx.aaaa:[])];
          const ptrs = Array.isArray(mx.ptr) ? mx.ptr : [];
          if (!ips.length) {
            h += `<tr><td class="mono">${mx.preference != null ? mx.preference : '—'}</td><td><strong>${esc(mx.host)}</strong></td><td class="mono text-secondary">No A/AAAA</td><td class="mono text-secondary">—</td></tr>`;
          } else {
            ips.forEach((ip, idx) => {
              const ptrMatch = ptrs.find(p => p.ip === ip);
              const ptrVal = ptrMatch ? esc(ptrMatch.ptr) : '<span class="text-secondary">—</span>';
              h += `<tr>`;
              if (idx === 0) h += `<td class="mono" rowspan="${ips.length}">${mx.preference != null ? mx.preference : '—'}</td><td rowspan="${ips.length}"><strong>${esc(mx.host)}</strong></td>`;
              h += `<td class="mono">${esc(ip)}</td><td class="mono">${ptrVal}</td></tr>`;
            });
          }
        }
        h += `</tbody></table>`;
        return h;
      }

      function renderSoaInfo(soaInfo) {
        if (!soaInfo) return '';
        let h = `<table class="tool-result-table"><tbody>`;
        h += `<tr><td><strong>Primary NS</strong></td><td class="mono">${esc(soaInfo.mname || '—')}</td></tr>`;
        h += `<tr><td><strong>Admin Email</strong></td><td class="mono">${esc((soaInfo.rname || '').replace(/\./, '@'))}</td></tr>`;
        h += `<tr><td><strong>Serial</strong></td><td class="mono">${soaInfo.serial != null ? soaInfo.serial : '—'}</td></tr>`;
        h += `<tr><td><strong>Refresh</strong></td><td class="mono">${soaInfo.refresh != null ? soaInfo.refresh + 's' : '—'}</td></tr>`;
        h += `<tr><td><strong>Retry</strong></td><td class="mono">${soaInfo.retry != null ? soaInfo.retry + 's' : '—'}</td></tr>`;
        h += `<tr><td><strong>Expire</strong></td><td class="mono">${soaInfo.expire != null ? soaInfo.expire + 's' : '—'}</td></tr>`;
        h += `<tr><td><strong>Minimum TTL</strong></td><td class="mono">${soaInfo.minimum != null ? soaInfo.minimum + 's' : '—'}</td></tr>`;
        h += `</tbody></table>`;
        return h;
      }

      function renderAnswersTable(answers) {
        if (!answers || !answers.length) return '<div class="text-secondary">No records found.</div>';
        let h = `<table class="tool-result-table"><thead><tr><th>#</th><th>Value</th></tr></thead><tbody>`;
        answers.forEach((a, i) => { h += `<tr><td class="text-secondary">${i+1}</td><td class="mono" style="word-break:break-all">${esc(a)}</td></tr>`; });
        h += `</tbody></table>`;
        return h;
      }

      function renderSection(sec) {
        let h = '';
        if (sec.type === 'MX' && Array.isArray(sec.mx_hosts) && sec.mx_hosts.length) {
          h += renderMxTable(sec.mx_hosts);
        } else if (sec.type === 'SOA' && sec.soa_info) {
          h += renderSoaInfo(sec.soa_info);
        } else {
          h += renderAnswersTable(sec.answers);
        }
        return h;
      }

      nsForm.addEventListener('submit', async (e) => {
        e.preventDefault();
        const domain = (nsDomain.value || '').trim();
        const type = (nsType.value || 'ALL').trim();
        if (!domain) return;
        const m = showToolModal('NSLookup');
        if (nsBtn) nsBtn.disabled = true;
        m.render('<div class="text-secondary">Looking up…</div>');
        try {
          const url = `/api/nslookup?domain=${encodeURIComponent(domain)}&type=${encodeURIComponent(type)}`;
          const res = await fetch(url, { headers: { 'Accept': 'application/json' } });
          const payload = await res.json().catch(() => null);
          if (!payload) { m.render('<div class="text-danger">Lookup failed.</div>'); return; }
          if (!payload.ok) { m.render(`<div class="text-danger">${payload.error || 'Lookup failed.'}</div>`); return; }

          let html = `<div class="tool-result-explain">${typeExplain[payload.type] || 'DNS lookup results for the requested record type.'}</div>`;
          // Stats bar
          html += `<div class="tool-stat-grid">`;
          html += `<div class="tool-stat-card"><div class="stat-value">${esc(payload.domain)}</div><div class="stat-label">Domain</div></div>`;
          html += `<div class="tool-stat-card"><div class="stat-value">${payload.type}</div><div class="stat-label">Record Type</div></div>`;
          if (payload.ttl != null) html += `<div class="tool-stat-card"><div class="stat-value">${payload.ttl}s</div><div class="stat-label">TTL</div></div>`;
          if (payload.duration_ms != null) html += `<div class="tool-stat-card"><div class="stat-value">${payload.duration_ms} ms</div><div class="stat-label">Query Time</div></div>`;
          html += `</div>`;

          // ALL: multi-section rendering
          if (payload.type === 'ALL' && Array.isArray(payload.sections)) {
            if (!payload.sections.length) {
              html += '<div class="text-secondary">No DNS records found for this domain.</div>';
            } else {
              for (const sec of payload.sections) {
                const ttlBadge = sec.ttl != null ? ` <span class="text-secondary" style="font-weight:400;font-size:0.75rem;margin-left:0.25rem">TTL ${sec.ttl}s</span>` : '';
                const count = Array.isArray(sec.answers) ? sec.answers.length : 0;
                const countBadge = count > 0 ? `<span class="dns-record-count">${count}</span>` : '';
                html += `<div class="tool-section" data-type="${esc(sec.type)}"><div class="tool-section-title"><span class="dns-type-badge type-${esc(sec.type)}">${esc(sec.type)}</span> Records${countBadge}${ttlBadge}</div>`;
                html += renderSection(sec);
                html += `</div>`;
              }
            }
            m.render(html); return;
          }

          // Single type: MX
          const mxHosts = Array.isArray(payload.mx_hosts) ? payload.mx_hosts : null;
          if (payload.type === 'MX' && mxHosts && mxHosts.length) {
            html += renderMxTable(mxHosts);
            m.render(html); return;
          }
          // Single type: SOA
          if (payload.type === 'SOA' && payload.soa_info) {
            html += renderSoaInfo(payload.soa_info);
            m.render(html); return;
          }
          // Single type: generic
          const answers = Array.isArray(payload.answers) ? payload.answers : [];
          html += renderAnswersTable(answers);
          m.render(html);
        } catch (_) { m.render('<div class="text-danger">Lookup failed.</div>'); }
        finally { if (nsBtn) nsBtn.disabled = false; }
      });
    })();

    // Ping with continuous support
    (() => {
      const form = document.getElementById('ping-form');
      const input = document.getElementById('ping-host');
      const btn = document.getElementById('ping-btn');
      if (!form || !input || form.dataset.bound) return;
      form.dataset.bound = '1';
      let activeSource = null;
      const stop = () => {
        if (activeSource) { activeSource.close(); activeSource = null; }
        if (btn) btn.disabled = false;
      };

      function formatPingResults(rawLines) {
        const pings = []; let headerLine = ''; let statsLines = [];
        let inStats = false;
        for (const line of rawLines) {
          const t = line.trim();
          if (t.startsWith('PING ')) { headerLine = t; continue; }
          if (t.startsWith('---') || t.startsWith('rtt ') || t.includes('packets transmitted') || t.includes('packet loss')) { inStats = true; statsLines.push(t); continue; }
          if (inStats) { statsLines.push(t); continue; }
          // Parse "64 bytes from host (ip): icmp_seq=1 ttl=64 time=1.23 ms"
          const m = t.match(/(\d+)\s+bytes\s+from\s+([^:]+):\s+icmp_seq=(\d+)\s+ttl=(\d+)\s+time=([\d.]+)\s*ms/i);
          if (m) { pings.push({ bytes: parseInt(m[1]), from: m[2].trim(), seq: parseInt(m[3]), ttl: parseInt(m[4]), time: parseFloat(m[5]) }); continue; }
          // Timeout line
          if (t.includes('Request timeout') || t.includes('no answer yet') || (t.includes('icmp_seq') && !t.includes('time='))) {
            const seqM = t.match(/icmp_seq[= ](\d+)/); pings.push({ seq: seqM ? parseInt(seqM[1]) : pings.length + 1, timeout: true }); continue;
          }
        }
        if (!pings.length && !statsLines.length) return rawLines.map(l => `<div class="tool-output-line">${esc(l)}</div>`).join('');
        const maxMs = Math.max(1, ...pings.filter(p => !p.timeout).map(p => p.time));
        // Parse stats
        let sent = 0, received = 0, lossStr = '0%', rttMin = '', rttAvg = '', rttMax = '';
        for (const s of statsLines) {
          const pm = s.match(/(\d+)\s+packets?\s+transmitted.*?(\d+)\s+received.*?([\d.]+)%\s+packet\s+loss/);
          if (pm) { sent = parseInt(pm[1]); received = parseInt(pm[2]); lossStr = pm[3] + '%'; }
          const rm = s.match(/(?:rtt|round-trip)\s+min\/avg\/max(?:\/mdev)?\s*=\s*([\d.]+)\/([\d.]+)\/([\d.]+)/);
          if (rm) { rttMin = rm[1]; rttAvg = rm[2]; rttMax = rm[3]; }
        }
        if (!sent && pings.length) { sent = pings.length; received = pings.filter(p => !p.timeout).length; const loss = sent ? (((sent - received) / sent) * 100).toFixed(1) : 0; lossStr = loss + '%'; }
        if (!rttAvg && pings.filter(p => !p.timeout).length) { const times = pings.filter(p => !p.timeout).map(p => p.time); rttMin = Math.min(...times).toFixed(1); rttMax = Math.max(...times).toFixed(1); rttAvg = (times.reduce((a,b)=>a+b,0)/times.length).toFixed(1); }
        const lossNum = parseFloat(lossStr);
        const lossColor = lossNum === 0 ? 'text-success' : lossNum < 10 ? 'text-warning' : 'text-danger';

        let html = `<div class="tool-result-explain">Ping sends ICMP echo requests to measure round-trip time and packet loss. Lower latency and 0% loss indicate a healthy connection.</div>`;
        if (headerLine) html += `<div class="text-secondary small mb-2">${esc(headerLine)}</div>`;
        // Stats cards
        html += `<div class="tool-stat-grid">`;
        html += `<div class="tool-stat-card"><div class="stat-value">${sent}</div><div class="stat-label">Sent</div></div>`;
        html += `<div class="tool-stat-card"><div class="stat-value">${received}</div><div class="stat-label">Received</div></div>`;
        html += `<div class="tool-stat-card"><div class="stat-value ${lossColor}">${lossStr}</div><div class="stat-label">Loss</div></div>`;
        if (rttAvg) html += `<div class="tool-stat-card"><div class="stat-value">${rttAvg} ms</div><div class="stat-label">Avg Latency</div></div>`;
        if (rttMin) html += `<div class="tool-stat-card"><div class="stat-value">${rttMin} ms</div><div class="stat-label">Min</div></div>`;
        if (rttMax) html += `<div class="tool-stat-card"><div class="stat-value">${rttMax} ms</div><div class="stat-label">Max</div></div>`;
        html += `</div>`;
        // Ping table
        html += `<table class="tool-result-table"><thead><tr><th>Seq</th><th>From</th><th>TTL</th><th>Time</th><th></th></tr></thead><tbody>`;
        for (const p of pings) {
          if (p.timeout) { html += `<tr class="text-secondary"><td>${p.seq}</td><td colspan="2">—</td><td>Timeout</td><td><span class="latency-bar latency-timeout" style="width:100px"></span></td></tr>`; continue; }
          html += `<tr><td class="text-secondary">${p.seq}</td><td>${esc(p.from)}</td><td>${p.ttl}</td><td class="mono">${p.time.toFixed(1)} ms</td><td>${latencyBar(p.time, maxMs)}</td></tr>`;
        }
        html += `</tbody></table>`;
        return html;
      }

      form.addEventListener('submit', (e) => {
        e.preventDefault();
        const val = (input.value || '').trim();
        if (!val) return;
        stop();
        const countEl = document.getElementById('ping-count');
        const c = countEl ? countEl.value : '4';
        const isContinuous = c === '0';
        const m = showToolModal('Ping');
        if (btn) btn.disabled = true;
        const liveDiv = document.createElement('div'); liveDiv.className = 'tool-output'; m.body.appendChild(liveDiv);
        const statusRow = document.createElement('div'); statusRow.className = 'd-flex align-items-center gap-2 mt-2'; m.body.appendChild(statusRow);
        const statusDiv = document.createElement('span'); statusDiv.className = 'text-secondary'; statusDiv.textContent = 'Connecting…'; statusRow.appendChild(statusDiv);
        if (isContinuous) {
          const modalStop = document.createElement('button'); modalStop.className = 'btn btn-sm btn-outline-danger'; modalStop.textContent = 'Stop'; statusRow.appendChild(modalStop);
          modalStop.addEventListener('click', () => { stop(); m.body.innerHTML = formatPingResults(rawLines); });
        }
        const es = new EventSource(`/api/ping?host=${encodeURIComponent(val)}&count=${c}`);
        activeSource = es;
        let lineCount = 0;
        const rawLines = [];
        es.onmessage = (ev) => {
          try {
            const msg = JSON.parse(ev.data);
            if (msg.type === 'line') {
              lineCount++;
              rawLines.push(msg.text);
              const el = document.createElement('div'); el.className = 'tool-output-line tool-line-appear'; el.textContent = msg.text; liveDiv.appendChild(el);
              statusDiv.textContent = isContinuous ? `Continuous · ${lineCount} packets` : `Received ${lineCount} packet${lineCount !== 1 ? 's' : ''}…`;
            } else if (msg.type === 'done') {
              stop(); m.body.innerHTML = formatPingResults(rawLines);
            } else if (msg.type === 'error') {
              statusDiv.innerHTML = `<span class="text-danger">${msg.text}</span>`; stop();
            }
          } catch (_) {}
        };
        es.onerror = () => {
          if (lineCount > 0) { stop(); m.body.innerHTML = formatPingResults(rawLines); }
          else { statusDiv.innerHTML = '<span class="text-danger">Connection failed.</span>'; stop(); }
        };
        document.getElementById('toolResultModal').addEventListener('hidden.bs.modal', stop, { once: true });
      });
    })();
    sseRunner('traceroute-form', 'traceroute-host', 'traceroute-btn', 'traceroute-result', (host) => `/api/traceroute?host=${encodeURIComponent(host)}`, 'Traceroute');
    sseRunner('mtr-form', 'mtr-host', 'mtr-btn', 'mtr-result', (host) => {
      const c = document.getElementById('mtr-count'); return `/api/mtr?host=${encodeURIComponent(host)}&count=${c?c.value:'5'}`;
    }, 'MTR');

    toolRunner('headers-form', 'headers-url', 'headers-btn', 'headers-result', async (url) => {
      const res = await fetch(`/api/httpheaders?url=${encodeURIComponent(url)}`, {headers:{'Accept':'application/json'}});
      const d = await res.json(); if (!d) return '<div class="text-danger">Request failed.</div>'; if (d.error) return `<div class="text-danger">${d.error}</div>`;
      const secHeaders = { 'strict-transport-security': 'HSTS — Forces HTTPS connections', 'content-security-policy': 'CSP — Controls allowed content sources', 'x-frame-options': 'Prevents clickjacking attacks', 'x-content-type-options': 'Prevents MIME-type sniffing', 'x-xss-protection': 'Legacy XSS filter', 'referrer-policy': 'Controls referrer information', 'permissions-policy': 'Controls browser feature access' };
      const statusColor = d.status < 300 ? 'text-success' : d.status < 400 ? 'text-warning' : 'text-danger';
      let html = `<div class="tool-result-explain">HTTP headers reveal server configuration, security policies, caching behavior, and technology stack. Security headers help protect against common web attacks.</div>`;
      html += `<div class="tool-stat-grid"><div class="tool-stat-card"><div class="stat-value ${statusColor}">${d.status}</div><div class="stat-label">Status</div></div><div class="tool-stat-card"><div class="stat-value">${d.duration_ms||0} ms</div><div class="stat-label">Response Time</div></div><div class="tool-stat-card"><div class="stat-value">${Object.keys(d.headers||{}).length}</div><div class="stat-label">Headers</div></div></div>`;
      // Security header check
      const hdrs = d.headers || {};
      const hdrsLower = {}; for (const [k,v] of Object.entries(hdrs)) hdrsLower[k.toLowerCase()] = v;
      const secChecks = Object.entries(secHeaders).map(([h, desc]) => {
        const present = hdrsLower[h] != null;
        return `<div class="tool-check-item"><span class="tool-check-icon">${present ? '<span class="text-success">&#10003;</span>' : '<span class="text-danger">&#10007;</span>'}</span><div class="tool-check-body"><div class="tool-check-title">${esc(h)}</div><div class="tool-check-detail">${desc}${present ? ' — <code>' + esc(String(hdrsLower[h]).substring(0, 80)) + (String(hdrsLower[h]).length > 80 ? '…' : '') + '</code>' : ' — Missing'}</div></div></div>`;
      }).join('');
      html += `<div class="tool-section"><div class="tool-section-title">Security Headers</div>${secChecks}</div>`;
      // All headers table
      html += `<div class="tool-section"><div class="tool-section-title">All Headers</div><table class="tool-result-table"><thead><tr><th>Header</th><th>Value</th></tr></thead><tbody>`;
      for (const [k,v] of Object.entries(hdrs)) html += `<tr><td class="tool-kv-key">${esc(k)}</td><td class="mono" style="word-break:break-all">${esc(v)}</td></tr>`;
      html += `</tbody></table></div>`;
      return html;
    }, 'HTTP Headers');

    toolRunner('whois-form', 'whois-domain', 'whois-btn', 'whois-result', async (domain) => {
      const res = await fetch(`/api/whois?domain=${encodeURIComponent(domain)}`, {headers:{'Accept':'application/json'}});
      const d = await res.json(); if (!d) return '<div class="text-danger">Whois failed.</div>'; if (d.error) return `<div class="text-danger">${d.error}</div>`;
      const parsed = d.parsed||{}; const keys = Object.keys(parsed);
      let html = `<div class="tool-result-explain">WHOIS provides registration details for a domain including the registrar, creation/expiry dates, name servers, and registrant information. This data is useful for verifying domain ownership and checking expiration.</div>`;
      if (!keys.length) { html += `<pre class="tool-output mb-0" style="white-space:pre-wrap;word-break:break-all;max-height:400px;overflow-y:auto;font-size:0.78rem;">${esc(d.raw||'')}</pre>`; return html; }
      // Highlight key fields
      const keyFields = ['Domain Name', 'Registrar', 'Creation Date', 'Updated Date', 'Registry Expiry Date', 'Name Server'];
      const highlights = [];
      for (const kf of keyFields) {
        const match = keys.find(k => k.toLowerCase().replace(/\s+/g,' ') === kf.toLowerCase());
        if (match && parsed[match] && parsed[match].length) highlights.push([kf, parsed[match][0]]);
      }
      if (highlights.length) {
        html += `<div class="tool-stat-grid">`;
        for (const [label, val] of highlights) {
          const short = val.length > 25 ? val.substring(0,22) + '…' : val;
          html += `<div class="tool-stat-card"><div class="stat-value" style="font-size:0.82rem">${esc(short)}</div><div class="stat-label">${esc(label)}</div></div>`;
        }
        html += `</div>`;
      }
      // Full details table
      html += `<div class="tool-section"><div class="tool-section-title">Registration Details</div><table class="tool-result-table"><thead><tr><th>Field</th><th>Value</th></tr></thead><tbody>`;
      for (const k of keys) html += `<tr><td class="tool-kv-key">${esc(k)}</td><td class="mono" style="word-break:break-all">${parsed[k].map(v=>esc(v)).join('<br>')}</td></tr>`;
      html += `</tbody></table></div>`;
      // Raw output toggle
      const uid = 'whois-raw-' + Date.now();
      html += `<div><a class="small text-secondary" data-bs-toggle="collapse" href="#${uid}">Show raw WHOIS output</a></div><div class="collapse mt-1" id="${uid}"><pre class="tool-output mb-0" style="white-space:pre-wrap;word-break:break-all;max-height:300px;overflow-y:auto;font-size:0.78rem;">${esc(d.raw||'')}</pre></div>`;
      return html;
    }, 'Whois');

    toolRunner('portscan-form', 'portscan-host', 'portscan-btn', 'portscan-result', async (host) => {
      const modeEl = document.getElementById('portscan-mode'); const mode = modeEl ? modeEl.value : 'common';
      const res = await fetch(`/api/portscan?host=${encodeURIComponent(host)}&mode=${mode}`, {headers:{'Accept':'application/json'}});
      const d = await res.json(); if (!d) return '<div class="text-danger">Scan failed.</div>'; if (d.error) return `<div class="text-danger">${d.error}</div>`;
      const ports = d.ports || []; const openPorts = ports.filter(p => p.open); const closedPorts = ports.filter(p => !p.open);
      const isAll = d.mode === 'all';
      let html = `<div class="tool-result-explain">Port scanning checks which network ports are accepting connections on the target host. Open ports indicate running services. ${isAll ? 'A full scan checks all 65,535 TCP ports — only open ports are shown.' : 'Common scan checks 16 well-known service ports.'}</div>`;
      html += `<div class="tool-stat-grid">`;
      html += `<div class="tool-stat-card"><div class="stat-value">${esc(d.host)}</div><div class="stat-label">Host</div></div>`;
      if (d.ip) html += `<div class="tool-stat-card"><div class="stat-value mono" style="font-size:0.85rem">${esc(d.ip)}</div><div class="stat-label">IP Address</div></div>`;
      html += `<div class="tool-stat-card"><div class="stat-value text-success">${openPorts.length}</div><div class="stat-label">Open</div></div>`;
      if (!isAll) html += `<div class="tool-stat-card"><div class="stat-value text-secondary">${closedPorts.length}</div><div class="stat-label">Closed</div></div>`;
      html += `<div class="tool-stat-card"><div class="stat-value">${isAll ? '65,535' : ports.length}</div><div class="stat-label">Scanned</div></div>`;
      html += `</div>`;
      if (!ports.length) { html += `<div class="text-secondary">${isAll ? 'No open ports found.' : 'No ports scanned.'}</div>`; return html; }
      html += `<table class="tool-result-table"><thead><tr><th>Port</th><th>Service</th><th>Status</th></tr></thead><tbody>`;
      for (const p of ports) {
        const badge = p.open ? '<span class="badge text-bg-success">Open</span>' : '<span class="badge text-bg-secondary">Closed</span>';
        html += `<tr><td class="mono">${p.port}</td><td>${p.service ? '<strong>' + esc(p.service) + '</strong>' : '<span class="text-secondary">—</span>'}</td><td>${badge}</td></tr>`;
      }
      html += `</tbody></table>`;
      return html;
    }, 'Port Scan');

    toolRunner('dnsprop-form', 'dnsprop-domain', 'dnsprop-btn', 'dnsprop-result', async (domain) => {
      const t = document.getElementById('dnsprop-type'); const qtype = t?t.value:'A';
      const res = await fetch(`/api/dnsprop?domain=${encodeURIComponent(domain)}&type=${encodeURIComponent(qtype)}`, {headers:{'Accept':'application/json'}});
      const d = await res.json(); if (!d) return '<div class="text-danger">Check failed.</div>'; if (d.error) return `<div class="text-danger">${d.error}</div>`;
      const results = d.results || [];
      let html = `<div class="tool-result-explain">DNS propagation checks whether your DNS records return the same answer across multiple global resolvers. After a DNS change, it can take up to 48 hours for all resolvers to update. Consistent results mean propagation is complete.</div>`;
      html += `<div class="tool-stat-grid">`;
      html += `<div class="tool-stat-card"><div class="stat-value">${esc(d.domain)}</div><div class="stat-label">Domain</div></div>`;
      html += `<div class="tool-stat-card"><div class="stat-value">${d.type}</div><div class="stat-label">Record</div></div>`;
      html += `<div class="tool-stat-card"><div class="stat-value ${d.consistent ? 'text-success' : 'text-warning'}">${d.consistent ? 'Consistent' : 'Inconsistent'}</div><div class="stat-label">Status</div></div>`;
      html += `<div class="tool-stat-card"><div class="stat-value">${results.length}</div><div class="stat-label">Resolvers</div></div>`;
      html += `</div>`;
      if (!results.length) { html += `<div class="text-secondary">No results.</div>`; return html; }
      html += `<table class="tool-result-table"><thead><tr><th>Resolver</th><th>IP</th><th>Answer</th><th>TTL</th><th>Time</th></tr></thead><tbody>`;
      for (const r of results) {
        const ans = r.answers && r.answers.length ? r.answers.map(a => esc(a)).join(', ') : '<span class="text-secondary">No answer</span>';
        const err = r.error ? `<div class="text-danger small">${esc(r.error)}</div>` : '';
        html += `<tr><td><strong>${esc(r.resolver)}</strong></td><td class="mono">${esc(r.ip)}</td><td class="mono">${ans}${err}</td><td class="text-secondary">${r.ttl != null ? r.ttl + 's' : '—'}</td><td class="mono">${r.ms} ms</td></tr>`;
      }
      html += `</tbody></table>`;
      return html;
    }, 'DNS Propagation');

    toolRunner('smtptest-form', 'smtptest-host', 'smtptest-btn', 'smtptest-result', async (host) => {
      const p = document.getElementById('smtptest-port'); const port = p?p.value:'587';
      const res = await fetch(`/api/smtptest?host=${encodeURIComponent(host)}&port=${port}`, {headers:{'Accept':'application/json'}});
      const d = await res.json(); if (!d) return '<div class="text-danger">Test failed.</div>'; if (d.error) return `<div class="text-danger">${d.error}</div>`;
      const checks = d.checks || []; const passed = checks.filter(c => c.ok).length;
      let html = `<div class="tool-result-explain">SMTP test connects to the mail server and verifies connectivity, EHLO response, STARTTLS support, and TLS configuration. Port 587 is the standard submission port, 25 is for relay, and 465 is for implicit TLS.</div>`;
      html += `<div class="tool-stat-grid">`;
      html += `<div class="tool-stat-card"><div class="stat-value">${esc(d.host)}</div><div class="stat-label">Host</div></div>`;
      html += `<div class="tool-stat-card"><div class="stat-value">${d.port}</div><div class="stat-label">Port</div></div>`;
      html += `<div class="tool-stat-card"><div class="stat-value ${passed === checks.length ? 'text-success' : 'text-warning'}">${passed}/${checks.length}</div><div class="stat-label">Checks Passed</div></div>`;
      if (d.tls_info) html += `<div class="tool-stat-card"><div class="stat-value" style="font-size:0.82rem">${esc(d.tls_info.version)}</div><div class="stat-label">TLS Version</div></div>`;
      html += `</div>`;
      if (d.hint) html += `<div class="alert alert-warning py-2 px-3 small mb-2">${esc(d.hint)}</div>`;
      if (d.banner) html += `<div class="tool-section"><div class="tool-section-title">Server Banner</div><code class="small">${esc(d.banner)}</code></div>`;
      // Checks
      html += `<div class="tool-section"><div class="tool-section-title">Connection Tests</div>`;
      for (const c of checks) {
        html += `<div class="tool-check-item"><span class="tool-check-icon">${c.ok ? '<span class="text-success">&#10003;</span>' : '<span class="text-danger">&#10007;</span>'}</span><div class="tool-check-body"><div class="tool-check-title">${esc(c.test)}</div><div class="tool-check-detail">${esc(c.detail)}</div></div></div>`;
      }
      html += `</div>`;
      if (d.tls_info && d.tls_info.cipher) html += `<div class="tool-section"><div class="tool-section-title">TLS Details</div><div class="tool-kv-row"><span class="tool-kv-key">Version</span><span class="tool-kv-val">${esc(d.tls_info.version)}</span></div><div class="tool-kv-row"><span class="tool-kv-key">Cipher</span><span class="tool-kv-val">${esc(d.tls_info.cipher)}</span></div></div>`;
      if (d.ehlo_features && d.ehlo_features.length) { const uid='smtp-ehlo-'+Date.now(); html += `<div><a class="small text-secondary" data-bs-toggle="collapse" href="#${uid}">Show EHLO features (${d.ehlo_features.length})</a></div><div class="collapse mt-1" id="${uid}"><table class="tool-result-table"><tbody>${d.ehlo_features.map(f=>`<tr><td class="mono">${esc(f)}</td></tr>`).join('')}</tbody></table></div>`; }
      return html;
    }, 'SMTP Test');

    toolRunner('spfdkim-form', 'spfdkim-domain', 'spfdkim-btn', 'spfdkim-result', async (domain) => {  // SPF/DKIM/DMARC
      const res = await fetch(`/api/spfdkimdmarc?domain=${encodeURIComponent(domain)}`, {headers:{'Accept':'application/json'}});
      const d = await res.json(); if (!d) return '<div class="text-danger">Validation failed.</div>'; if (d.error) return `<div class="text-danger">${d.error}</div>`;
      const r = d.results||{};
      const spf = r.spf||{}, dkim = r.dkim||{}, dmarc = r.dmarc||{};
      const total = 3, passed = (spf.valid?1:0) + (dkim.valid?1:0) + (dmarc.valid?1:0);
      let html = `<div class="tool-result-explain">SPF, DKIM, and DMARC are email authentication standards that help prevent spoofing and phishing. <strong>SPF</strong> specifies which servers can send email for your domain. <strong>DKIM</strong> adds a cryptographic signature to verify message integrity. <strong>DMARC</strong> tells receivers how to handle messages that fail SPF/DKIM checks.</div>`;
      html += `<div class="tool-stat-grid">`;
      html += `<div class="tool-stat-card"><div class="stat-value">${esc(d.domain)}</div><div class="stat-label">Domain</div></div>`;
      html += `<div class="tool-stat-card"><div class="stat-value ${passed===total?'text-success':passed>0?'text-warning':'text-danger'}">${passed}/${total}</div><div class="stat-label">Passed</div></div>`;
      html += `<div class="tool-stat-card"><div class="stat-value">${spf.valid?'<span class="text-success">&#10003;</span>':'<span class="text-danger">&#10007;</span>'}</div><div class="stat-label">SPF</div></div>`;
      html += `<div class="tool-stat-card"><div class="stat-value">${dkim.valid?'<span class="text-success">&#10003;</span>':'<span class="text-warning">&#9888;</span>'}</div><div class="stat-label">DKIM</div></div>`;
      html += `<div class="tool-stat-card"><div class="stat-value">${dmarc.valid?'<span class="text-success">&#10003;</span>':'<span class="text-danger">&#10007;</span>'}</div><div class="stat-label">DMARC</div></div>`;
      html += `</div>`;
      // SPF section
      html += `<div class="tool-section"><div class="tool-section-title">${spf.valid?'<span class="text-success">&#10003;</span>':'<span class="text-danger">&#10007;</span>'} SPF <span class="text-secondary" style="font-weight:400;font-size:0.78rem">— Sender Policy Framework</span></div>`;
      if (spf.records&&spf.records.length) html += spf.records.map(rec=>`<code class="d-block small mb-1" style="word-break:break-all">${esc(rec)}</code>`).join('');
      else html += `<div class="text-secondary small">No SPF record found.</div>`;
      if (spf.errors&&spf.errors.length) html += spf.errors.map(e=>`<div class="text-danger small">${esc(e)}</div>`).join('');
      html += `</div>`;
      // DKIM section
      html += `<div class="tool-section"><div class="tool-section-title">${dkim.valid?'<span class="text-success">&#10003;</span>':'<span class="text-warning">&#9888;</span>'} DKIM <span class="text-secondary" style="font-weight:400;font-size:0.78rem">— DomainKeys Identified Mail</span></div>`;
      if (dkim.found&&dkim.found.length) {
        html += `<table class="tool-result-table"><thead><tr><th>Selector</th><th>Record</th></tr></thead><tbody>`;
        for (const f of dkim.found) html += `<tr><td><strong>${esc(f.selector)}</strong>._domainkey</td><td class="mono" style="word-break:break-all;font-size:0.72rem">${esc(f.record.substring(0,120))}${f.record.length>120?'…':''}</td></tr>`;
        html += `</tbody></table>`;
      } else html += `<div class="text-secondary small">No DKIM records found for common selectors (${(dkim.selectors_checked||[]).join(', ')})</div>`;
      html += `</div>`;
      // DMARC section
      html += `<div class="tool-section"><div class="tool-section-title">${dmarc.valid?'<span class="text-success">&#10003;</span>':'<span class="text-danger">&#10007;</span>'} DMARC <span class="text-secondary" style="font-weight:400;font-size:0.78rem">— Domain-based Message Authentication</span></div>`;
      if (dmarc.record) {
        html += `<code class="d-block small mb-1" style="word-break:break-all">${esc(dmarc.record)}</code>`;
        const dp = dmarc.parsed||{};
        if (Object.keys(dp).length) {
          html += `<table class="tool-result-table mt-1"><thead><tr><th>Tag</th><th>Value</th><th>Meaning</th></tr></thead><tbody>`;
          const dmarcTags = { p: 'Policy for domain', sp: 'Policy for subdomains', rua: 'Aggregate report recipients', ruf: 'Forensic report recipients', pct: 'Percentage of messages filtered', adkim: 'DKIM alignment mode', aspf: 'SPF alignment mode', fo: 'Failure reporting options' };
          for (const [k,v] of Object.entries(dp)) html += `<tr><td class="mono"><strong>${esc(k)}</strong></td><td class="mono">${esc(v)}</td><td class="text-secondary small">${dmarcTags[k]||''}</td></tr>`;
          html += `</tbody></table>`;
        }
      } else html += `<div class="text-secondary small">No DMARC record found.</div>`;
      if (dmarc.errors&&dmarc.errors.length) html += dmarc.errors.map(e=>`<div class="text-danger small">${esc(e)}</div>`).join('');
      html += `</div>`;
      return html;
    }, 'SPF / DKIM / DMARC');

    toolRunner('emaildeliv-form', 'emaildeliv-email', 'emaildeliv-btn', 'emaildeliv-result', async (email) => {
      const res = await fetch(`/api/emaildelivery?email=${encodeURIComponent(email)}`, {headers:{'Accept':'application/json'}});
      const d = await res.json(); if (!d) return '<div class="text-danger">Test failed.</div>'; if (d.error) return `<div class="text-danger">${d.error}</div>`;
      const checks = d.checks || []; const passed = checks.filter(c => c.ok === true).length;
      const verdictColor = d.deliverable === true ? 'text-success' : d.deliverable === false ? 'text-danger' : 'text-secondary';
      const verdictText = d.deliverable === true ? 'Likely Deliverable' : d.deliverable === false ? 'Not Deliverable' : 'Inconclusive';
      let html = `<div class="tool-result-explain">Email deliverability testing checks whether an email address is likely to receive messages. It verifies the domain's MX records, connects to the mail server, and checks if the mailbox exists. Note: some servers don't reveal mailbox existence for security reasons.</div>`;
      html += `<div class="tool-stat-grid">`;
      html += `<div class="tool-stat-card"><div class="stat-value" style="font-size:0.85rem">${esc(d.email)}</div><div class="stat-label">Email</div></div>`;
      html += `<div class="tool-stat-card"><div class="stat-value ${verdictColor}">${verdictText}</div><div class="stat-label">Verdict</div></div>`;
      html += `<div class="tool-stat-card"><div class="stat-value">${passed}/${checks.length}</div><div class="stat-label">Checks Passed</div></div>`;
      html += `</div>`;
      html += `<div class="tool-section"><div class="tool-section-title">Verification Steps</div>`;
      for (const c of checks) {
        const icon = c.ok === true ? '<span class="text-success">&#10003;</span>' : c.ok === false ? '<span class="text-danger">&#10007;</span>' : '<span class="text-secondary">?</span>';
        html += `<div class="tool-check-item"><span class="tool-check-icon">${icon}</span><div class="tool-check-body"><div class="tool-check-title">${esc(c.test)}</div><div class="tool-check-detail">${esc(c.detail)}</div></div></div>`;
      }
      html += `</div>`;
      return html;
    }, 'Email Deliverability');

    toolRunner('geoip-form', 'geoip-ip', 'geoip-btn', 'geoip-result', async (ip) => {
      const res = await fetch(`/api/geoip?ip=${encodeURIComponent(ip)}`, {headers:{'Accept':'application/json'}});
      const d = await res.json(); if (!d) return '<div class="text-danger">Lookup failed.</div>'; if (d.error) return `<div class="text-danger">${d.error}</div>`;
      let html = `<div class="tool-result-explain">IP geolocation estimates the physical location and network information associated with an IP address. Results are approximate and based on regional internet registry data and ISP information.</div>`;
      // Top stat cards
      html += `<div class="tool-stat-grid">`;
      html += `<div class="tool-stat-card"><div class="stat-value mono" style="font-size:0.85rem">${esc(d.ip)}</div><div class="stat-label">IP Address</div></div>`;
      if (d.country) html += `<div class="tool-stat-card"><div class="stat-value">${esc(d.country)}</div><div class="stat-label">Country</div></div>`;
      if (d.city) html += `<div class="tool-stat-card"><div class="stat-value">${esc(d.city)}</div><div class="stat-label">City</div></div>`;
      if (d.isp) html += `<div class="tool-stat-card"><div class="stat-value" style="font-size:0.82rem">${esc(d.isp)}</div><div class="stat-label">ISP</div></div>`;
      html += `</div>`;
      // Details table
      const fields = [['IP Address', d.ip], ['Country', d.country], ['Region', d.region], ['City', d.city], ['ZIP / Postal', d.zip], ['Timezone', d.timezone], ['ISP', d.isp], ['Organization', d.org], ['ASN', d.asn], ['Coordinates', d.lat != null ? `${d.lat}, ${d.lon}` : null]];
      html += `<div class="tool-section"><div class="tool-section-title">Location Details</div>`;
      for (const [k, v] of fields) { if (!v) continue; html += `<div class="tool-kv-row"><span class="tool-kv-key">${esc(k)}</span><span class="tool-kv-val">${esc(v)}</span></div>`; }
      html += `</div>`;
      if (d.input && d.input !== d.ip) html += `<div class="text-secondary small mt-1">Resolved: ${esc(d.input)} → ${esc(d.ip)}</div>`;
      return html;
    }, 'IP Geolocation');

    toolRunner('reversedns-form', 'reversedns-ip', 'reversedns-btn', 'reversedns-result', async (ip) => {
      const res = await fetch(`/api/reversedns?ip=${encodeURIComponent(ip)}`, {headers:{'Accept':'application/json'}});
      const d = await res.json(); if (!d) return '<div class="text-danger">Lookup failed.</div>'; if (d.error) return `<div class="text-danger">${d.error}</div>`;
      const results = d.results || [];
      let html = `<div class="tool-result-explain">Reverse DNS (rDNS) resolves an IP address back to a hostname by querying PTR records. A <strong>forward-confirmed</strong> result means the hostname resolves back to the same IP, which is important for email deliverability and security verification.</div>`;
      html += `<div class="tool-stat-grid">`;
      html += `<div class="tool-stat-card"><div class="stat-value mono" style="font-size:0.85rem">${esc(d.ip)}</div><div class="stat-label">IP Address</div></div>`;
      html += `<div class="tool-stat-card"><div class="stat-value">${results.length}</div><div class="stat-label">PTR Records</div></div>`;
      const confirmed = results.filter(r => r.forward_confirmed).length;
      html += `<div class="tool-stat-card"><div class="stat-value ${confirmed > 0 ? 'text-success' : 'text-warning'}">${confirmed}</div><div class="stat-label">Forward Confirmed</div></div>`;
      html += `</div>`;
      if (d.resolved_from) html += `<div class="text-secondary small mb-2">Resolved: ${esc(d.resolved_from)} → ${esc(d.ip)}</div>`;
      if (!results.length) { html += `<div class="text-secondary">No PTR records found for this IP address.</div>`; return html; }
      html += `<table class="tool-result-table"><thead><tr><th>Hostname</th><th>Source</th><th>Forward IP</th><th>Confirmed</th></tr></thead><tbody>`;
      for (const r of results) {
        const badge = r.forward_confirmed ? '<span class="badge text-bg-success">Yes</span>' : '<span class="badge text-bg-warning">No</span>';
        html += `<tr><td><strong>${esc(r.hostname)}</strong></td><td class="text-secondary">${esc(r.source)}</td><td class="mono">${r.forward_ip ? esc(r.forward_ip) : '<span class="text-secondary">—</span>'}</td><td>${badge}</td></tr>`;
        if (r.aliases && r.aliases.length) {
          for (const a of r.aliases) html += `<tr><td class="ps-3 text-secondary">${esc(a)} <span class="small">(alias)</span></td><td></td><td></td><td></td></tr>`;
        }
      }
      html += `</tbody></table>`;
      return html;
    }, 'Reverse DNS');

    // Password / Passphrase / Hash
    (() => {
      const modeBtns = Array.from(document.querySelectorAll('.passhash-mode'));
      const form = document.getElementById('passhash-form');
      const btn = document.getElementById('passhash-btn');
      const pwOpts = document.getElementById('passhash-pw-opts');
      const ppOpts = document.getElementById('passhash-pp-opts');
      const hashOpts = document.getElementById('passhash-hash-opts');
      const slider = document.getElementById('passhash-length-slider');
      const numInput = document.getElementById('passhash-length-num');
      if (!form || form.dataset.bound) return;
      form.dataset.bound = '1';
      let mode = 'password';

      // Sync slider ↔ number input
      if (slider && numInput) {
        slider.addEventListener('input', () => { numInput.value = slider.value; });
        numInput.addEventListener('input', () => { slider.value = numInput.value; });
      }

      // Mode switching
      for (const mb of modeBtns) {
        mb.addEventListener('click', () => {
          mode = mb.getAttribute('data-mode') || 'password';
          for (const b of modeBtns) b.classList.toggle('active', b === mb);
          if (pwOpts) pwOpts.classList.toggle('d-none', mode !== 'password');
          if (ppOpts) ppOpts.classList.toggle('d-none', mode !== 'passphrase');
          if (hashOpts) hashOpts.classList.toggle('d-none', mode !== 'hash');
          if (btn) btn.textContent = mode === 'hash' ? 'Hash' : mode === 'passphrase' ? 'Generate Passphrase' : 'Generate Password';
        });
      }

      form.addEventListener('submit', async (e) => {
        e.preventDefault();
        if (btn) btn.disabled = true;
        let url, modalTitle;

        if (mode === 'password') {
          modalTitle = 'Password Generator';
          const length = numInput ? numInput.value : '20';
          const chars = [];
          if (document.getElementById('ph-upper')?.checked) chars.push('upper');
          if (document.getElementById('ph-lower')?.checked) chars.push('lower');
          if (document.getElementById('ph-digits')?.checked) chars.push('digits');
          if (document.getElementById('ph-symbols')?.checked) chars.push('symbols');
          const minNum = document.getElementById('ph-min-numbers')?.value || '0';
          const minSym = document.getElementById('ph-min-symbols')?.value || '0';
          const noAmb = document.getElementById('ph-no-ambiguous')?.checked ? '1' : '0';
          url = `/api/passhash?mode=password&length=${length}&chars=${chars.join(',')}&min_numbers=${minNum}&min_symbols=${minSym}&no_ambiguous=${noAmb}`;
        } else if (mode === 'passphrase') {
          modalTitle = 'Passphrase Generator';
          const words = document.getElementById('pp-words')?.value || '4';
          const sep = document.getElementById('pp-separator')?.value ?? '-';
          const cap = document.getElementById('pp-capitalize')?.checked ? '1' : '0';
          const incNum = document.getElementById('pp-number')?.checked ? '1' : '0';
          url = `/api/passhash?mode=passphrase&words=${words}&separator=${encodeURIComponent(sep)}&capitalize=${cap}&include_number=${incNum}`;
        } else {
          modalTitle = 'Hash';
          const text = document.getElementById('passhash-hash-input')?.value?.trim();
          if (!text) { if (btn) btn.disabled = false; return; }
          url = `/api/passhash?mode=hash&text=${encodeURIComponent(text)}`;
        }

        const m = showToolModal(modalTitle);
        m.render('<div class="text-secondary">Working…</div>');
        try {
          const res = await fetch(url, {headers:{'Accept':'application/json'}}); const d = await res.json();
          if (!d || d.error) { m.render(`<div class="text-danger">${d ? d.error : 'Failed.'}</div>`); return; }
          let html = '';
          if (d.password) {
            const isPhrase = d.mode === 'passphrase';
            html += `<div class="tool-result-explain">${isPhrase
              ? 'A passphrase uses random dictionary words separated by a delimiter. Passphrases are easier to remember while still being very secure due to the large number of possible word combinations.'
              : 'A cryptographically random password has been generated. The strength depends on length and character variety. The hashes below can be used for secure storage — never store passwords in plain text.'}</div>`;
            // Password display with large monospace + copy
            html += `<div class="tool-section"><div class="tool-section-title">${isPhrase ? 'Generated Passphrase' : 'Generated Password'} <span class="text-secondary" style="font-weight:400;font-size:0.78rem">(${d.length} characters${d.words ? ', ' + d.words + ' words' : ''})</span></div>`;
            html += `<input type="text" class="form-control font-monospace mb-2" id="ph-generated-pw" value="${esc(d.password)}" readonly style="font-size:1rem;letter-spacing:0.02em;" />`;
            html += `<div class="d-flex gap-2"><button class="btn btn-sm btn-outline-primary ph-copy-btn" type="button">Copy</button><button class="btn btn-sm btn-outline-secondary ph-regen-btn" type="button">Regenerate</button><button class="btn btn-sm btn-outline-secondary ph-history-btn" type="button">History</button></div></div>`;
          }
          if (d.text) {
            html += `<div class="tool-result-explain">Hashing converts text into a fixed-length string using a one-way function. Different algorithms produce different hash lengths and security levels. SHA-256 and SHA-512 are recommended for most uses.</div>`;
            html += `<div class="text-secondary small mb-2">Input: <code>${esc(d.text)}</code></div>`;
          }
          const hashes = d.hashes || {};
          const algoInfo = { md5: '128-bit · Fast but insecure, avoid for security', sha1: '160-bit · Deprecated, vulnerable to collisions', sha256: '256-bit · Recommended for general use', sha512: '512-bit · Strongest, recommended for passwords' };
          if (Object.keys(hashes).length) {
            html += `<div class="tool-section"><div class="tool-section-title">Hash Values</div>`;
            html += `<table class="tool-result-table"><thead><tr><th>Algorithm</th><th>Hash</th></tr></thead><tbody>`;
            for (const [algo, hash] of Object.entries(hashes)) {
              const info = algoInfo[algo.toLowerCase()] || '';
              html += `<tr><td><strong class="text-uppercase">${esc(algo)}</strong>${info ? '<div class="tool-check-detail">' + info + '</div>' : ''}</td><td class="mono user-select-all" style="word-break:break-all;font-size:0.72rem">${esc(hash)}</td></tr>`;
            }
            html += `</tbody></table></div>`;
          }
          m.render(html);
          // Copy button — select from the visible input inside the modal
          const copyBtn = m.body.querySelector('.ph-copy-btn');
          const pwInput = m.body.querySelector('#ph-generated-pw');
          if (copyBtn && pwInput) {
            copyBtn.addEventListener('click', () => {
              pwInput.focus();
              pwInput.select();
              pwInput.setSelectionRange(0, pwInput.value.length);
              let copied = false;
              try { copied = document.execCommand('copy'); } catch(_) {}
              if (!copied && window.isSecureContext && navigator.clipboard) {
                navigator.clipboard.writeText(pwInput.value).then(() => {
                  copyBtn.textContent = 'Copied!'; setTimeout(() => { copyBtn.textContent = 'Copy'; }, 1500);
                }).catch(() => {
                  window.prompt('Copy this password (Ctrl+C then Enter):', pwInput.value);
                  copyBtn.textContent = 'Copy';
                });
              } else if (copied) {
                copyBtn.textContent = 'Copied!'; setTimeout(() => { copyBtn.textContent = 'Copy'; }, 1500);
              } else {
                window.prompt('Copy this password (Ctrl+C then Enter):', pwInput.value);
                copyBtn.textContent = 'Copy';
              }
            });
          }
          // Regenerate button — re-submits the form
          const regenBtn = m.body.querySelector('.ph-regen-btn');
          if (regenBtn) regenBtn.addEventListener('click', () => { document.getElementById('toolResultModal')?.querySelector('.btn-close')?.click(); setTimeout(() => form.requestSubmit(), 200); });
          // History button
          const histBtn = m.body.querySelector('.ph-history-btn');
          if (histBtn) histBtn.addEventListener('click', () => showPasswordHistory(m));
        } catch (_) { m.render('<div class="text-danger">Request failed.</div>'); }
        finally { if (btn) btn.disabled = false; }
      });

      async function showPasswordHistory(m) {
        m.render('<div class="text-secondary">Loading history…</div>');
        document.getElementById('toolResultModalTitle').textContent = 'Password History';
        try {
          const res = await fetch('/api/password-history', {headers:{'Accept':'application/json'}});
          const d = await res.json();
          if (!d || !d.ok) { m.render('<div class="text-danger">Failed to load history.</div>'); return; }
          const history = d.history || [];
          if (!history.length) { m.render('<div class="text-secondary">No passwords generated yet.</div>'); return; }
          let html = `<div class="tool-result-explain">Your last ${history.length} generated passwords and passphrases. Click copy to use one. Passwords are stored per-user and only visible to you.</div>`;
          html += `<div class="d-flex justify-content-between align-items-center mb-2"><span class="text-secondary small">${history.length} entries</span><button class="btn btn-sm btn-outline-danger ph-clear-history" type="button">Clear All</button></div>`;
          html += `<table class="tool-result-table"><thead><tr><th>Password</th><th>Type</th><th>Length</th><th>Date</th><th></th></tr></thead><tbody>`;
          for (const h of history) {
            const masked = h.password.length > 30 ? h.password.substring(0, 27) + '…' : h.password;
            const modeLabel = h.mode === 'passphrase' ? '<span class="badge text-bg-info">Phrase</span>' : '<span class="badge text-bg-secondary">Password</span>';
            html += `<tr>`;
            html += `<td class="mono" style="font-size:0.75rem;word-break:break-all;max-width:220px" title="${esc(h.password)}">${esc(masked)}</td>`;
            html += `<td>${modeLabel}</td>`;
            html += `<td class="text-secondary">${h.length || '—'}</td>`;
            html += `<td class="text-secondary small text-nowrap">${h.created_at || '—'}</td>`;
            html += `<td><button class="btn btn-sm btn-outline-primary ph-hist-copy" data-pw="${esc(h.password)}" type="button">Copy</button></td>`;
            html += `</tr>`;
          }
          html += `</tbody></table>`;
          html += `<div class="mt-2"><button class="btn btn-sm btn-outline-secondary ph-hist-back" type="button">Back</button></div>`;
          m.render(html);
          // Wire up copy buttons
          m.body.querySelectorAll('.ph-hist-copy').forEach(b => {
            b.addEventListener('click', () => copyText(b.getAttribute('data-pw'), b));
          });
          // Clear all
          const clearBtn = m.body.querySelector('.ph-clear-history');
          if (clearBtn) clearBtn.addEventListener('click', async () => {
            await fetch('/api/password-history', {method:'DELETE'});
            showPasswordHistory(m);
          });
          // Back button
          const backBtn = m.body.querySelector('.ph-hist-back');
          if (backBtn) backBtn.addEventListener('click', () => { document.getElementById('toolResultModal')?.querySelector('.btn-close')?.click(); });
        } catch (_) { m.render('<div class="text-danger">Failed to load history.</div>'); }
      }
    })();

    // Data Size Converter (client-side only)
    (() => {
      const form = document.getElementById('dataconv-form');
      const valInput = document.getElementById('dataconv-value');
      const fromSel = document.getElementById('dataconv-from');
      const toSel = document.getElementById('dataconv-to');
      const btn = document.getElementById('dataconv-btn');
      if (!form || !valInput || form.dataset.bound) return;
      form.dataset.bound = '1';

      // Decimal: 1 KB = 1000 B, Binary: 1 KB = 1024 B
      const DECIMAL_FACTORS = { B: 1, KB: 1e3, MB: 1e6, GB: 1e9, TB: 1e12, PB: 1e15 };
      const BINARY_FACTORS  = { B: 1, KB: 1024, MB: Math.pow(1024,2), GB: Math.pow(1024,3), TB: Math.pow(1024,4), PB: Math.pow(1024,5) };
      const UNIT_NAMES = { B:'Bytes', KB:'Kilobytes', MB:'Megabytes', GB:'Gigabytes', TB:'Terabytes', PB:'Petabytes' };

      function fmt(n) {
        if (Number.isInteger(n) && Math.abs(n) < 1e15) return n.toLocaleString();
        if (Math.abs(n) >= 0.01 && Math.abs(n) < 1e15) return parseFloat(n.toPrecision(12)).toLocaleString(undefined, {maximumFractionDigits: 6});
        return n.toExponential(4);
      }

      form.addEventListener('submit', (e) => {
        e.preventDefault();
        const val = parseFloat(valInput.value);
        if (isNaN(val)) return;
        const from = fromSel.value;
        const to = toSel.value;

        // Decimal conversion (×1000 based)
        const bytesDecimal = val * (DECIMAL_FACTORS[from] || 1);
        const resultDecimal = bytesDecimal / (DECIMAL_FACTORS[to] || 1);

        // Binary conversion (×1024 based)
        const bytesBinary = val * (BINARY_FACTORS[from] || 1);
        const resultBinary = bytesBinary / (BINARY_FACTORS[to] || 1);

        const m = showToolModal('Data Converter');
        const fromName = UNIT_NAMES[from] || from;
        const toName = UNIT_NAMES[to] || to;

        let html = `<div class="tool-result-explain">${esc(fromName)} → ${esc(toName)} conversion</div>`;

        // Main results
        html += `<div class="tool-section" data-type="A"><div class="tool-section-title"><span class="dns-type-badge type-A">SI</span> ${esc(from)} → ${esc(to)} <span class="text-secondary" style="font-weight:400;font-size:0.78rem">(in decimal)</span></div>`;
        html += `<div style="font-size:1.2rem;font-weight:700;padding:0.5rem 0;font-family:ui-monospace,SFMono-Regular,Menlo,Monaco,Consolas,monospace">${fmt(val)} ${esc(from)} = <span style="color:#3b82f6">${fmt(resultDecimal)} ${esc(to)}</span></div>`;
        html += `</div>`;

        html += `<div class="tool-section" data-type="AAAA"><div class="tool-section-title"><span class="dns-type-badge type-AAAA">BIN</span> ${esc(from)} → ${esc(to)} <span class="text-secondary" style="font-weight:400;font-size:0.78rem">(in binary)</span></div>`;
        html += `<div style="font-size:1.2rem;font-weight:700;padding:0.5rem 0;font-family:ui-monospace,SFMono-Regular,Menlo,Monaco,Consolas,monospace">${fmt(val)} ${esc(from)} = <span style="color:#6366f1">${fmt(resultBinary)} ${esc(to)}</span></div>`;
        html += `</div>`;

        // All conversions table
        html += `<div class="tool-section" data-type="NS"><div class="tool-section-title"><span class="dns-type-badge type-NS">ALL</span> ${fmt(val)} ${esc(from)} in other units</div>`;
        html += `<table class="tool-result-table"><thead><tr><th>Unit</th><th>Decimal (×1000)</th><th>Binary (×1024)</th></tr></thead><tbody>`;
        const units = ['B','KB','MB','GB','TB','PB'];
        for (const u of units) {
          const dv = bytesDecimal / (DECIMAL_FACTORS[u] || 1);
          const bv = bytesBinary / (BINARY_FACTORS[u] || 1);
          const hl = u === to ? ' style="font-weight:700"' : '';
          html += `<tr${hl}><td class="mono"><strong>${u}</strong></td><td class="mono">${fmt(dv)}</td><td class="mono">${fmt(bv)}</td></tr>`;
        }
        html += `</tbody></table></div>`;
        m.render(html);
      });
    })();

    // QR Code Generator (client-side using qrcode.js CDN)
    (() => {
      const form = document.getElementById('qrcode-form');
      const btn = document.getElementById('qrcode-btn');
      const modeSelect = document.getElementById('qr-mode-select');
      if (!form || form.dataset.bound) return;
      form.dataset.bound = '1';
      let qrMode = 'url';

      // Mode switching via select dropdown
      if (modeSelect) {
        modeSelect.addEventListener('change', () => {
          qrMode = modeSelect.value;
          document.querySelectorAll('.qr-fields').forEach(f => f.classList.add('d-none'));
          const target = document.getElementById('qr-fields-' + qrMode);
          if (target) target.classList.remove('d-none');
        });
      }

      function getQrData() {
        switch (qrMode) {
          case 'url': return (document.getElementById('qr-url')?.value || '').trim();
          case 'text': return (document.getElementById('qr-text')?.value || '').trim();
          case 'wifi': {
            const ssid = (document.getElementById('qr-wifi-ssid')?.value || '').trim();
            const pass = (document.getElementById('qr-wifi-pass')?.value || '').trim();
            const enc = document.getElementById('qr-wifi-enc')?.value || 'WPA';
            if (!ssid) return '';
            return `WIFI:T:${enc};S:${ssid};P:${pass};;`;
          }
          case 'email': {
            const addr = (document.getElementById('qr-email-addr')?.value || '').trim();
            const subj = (document.getElementById('qr-email-subj')?.value || '').trim();
            if (!addr) return '';
            return subj ? `mailto:${addr}?subject=${encodeURIComponent(subj)}` : `mailto:${addr}`;
          }
          case 'phone': {
            const ph = (document.getElementById('qr-phone')?.value || '').trim();
            return ph ? `tel:${ph}` : '';
          }
          default: return '';
        }
      }

      // Lazy-load QRCode library
      let qrLibLoaded = typeof QRCode !== 'undefined';
      function loadQrLib() {
        return new Promise((resolve, reject) => {
          if (qrLibLoaded || typeof QRCode !== 'undefined') { qrLibLoaded = true; resolve(); return; }
          const s = document.createElement('script');
          s.src = 'https://cdn.jsdelivr.net/npm/qrcodejs@1.0.0/qrcode.min.js';
          s.onload = () => { qrLibLoaded = true; resolve(); };
          s.onerror = reject;
          document.head.appendChild(s);
        });
      }

      form.addEventListener('submit', async (e) => {
        e.preventDefault();
        const data = getQrData();
        if (!data) return;
        const size = parseInt(document.getElementById('qr-size')?.value || '300');
        const modeLabels = { url:'Link / URL', text:'Text', wifi:'WiFi', email:'Email', phone:'Phone' };

        const m = showToolModal('QR Code Generator');
        if (btn) btn.disabled = true;
        m.render('<div class="text-secondary">Generating QR code…</div>');

        try {
          await loadQrLib();
          let html = `<div class="tool-result-explain">QR Code generated for <strong>${esc(modeLabels[qrMode] || qrMode)}</strong> mode.</div>`;
          html += `<div class="tool-stat-grid">`;
          html += `<div class="tool-stat-card"><div class="stat-value">${esc(modeLabels[qrMode])}</div><div class="stat-label">Type</div></div>`;
          html += `<div class="tool-stat-card"><div class="stat-value">${size}px</div><div class="stat-label">Size</div></div>`;
          html += `<div class="tool-stat-card"><div class="stat-value">${data.length}</div><div class="stat-label">Characters</div></div>`;
          html += `</div>`;
          html += `<div class="text-center mb-3"><div id="qr-render-target" style="display:inline-block;padding:16px;background:#fff;border-radius:12px;border:1px solid var(--app-border)"></div></div>`;
          html += `<div class="tool-section" data-type="TXT"><div class="tool-section-title"><span class="dns-type-badge type-TXT">DATA</span> Encoded Content</div>`;
          html += `<div class="mono" style="word-break:break-all;font-size:0.8rem;padding:0.4rem 0">${esc(data)}</div></div>`;
          html += `<div class="text-center"><button class="btn btn-sm btn-outline-secondary" id="qr-download-btn">Download PNG</button></div>`;
          m.render(html);

          // Render QR code into the target div
          const target = document.getElementById('qr-render-target');
          if (target) {
            target.innerHTML = '';
            new QRCode(target, { text: data, width: size, height: size, colorDark: '#000000', colorLight: '#ffffff', correctLevel: QRCode.CorrectLevel.H });
          }

          // Download button
          const dlBtn = document.getElementById('qr-download-btn');
          if (dlBtn) {
            dlBtn.addEventListener('click', () => {
              const canvas = target?.querySelector('canvas');
              if (!canvas) return;
              const link = document.createElement('a');
              link.download = 'qrcode.png';
              link.href = canvas.toDataURL('image/png');
              link.click();
            });
          }
        } catch (_) { m.render('<div class="text-danger">Failed to generate QR code. Check your internet connection.</div>'); }
        finally { if (btn) btn.disabled = false; }
      });
    })();

    // VirusTotal Lookup + File Upload
    (() => {
      const lookupForm = document.getElementById('virustotal-form');
      const uploadForm = document.getElementById('virustotal-upload-form');
      const btn = document.getElementById('vt-btn');
      const uploadBtn = document.getElementById('vt-upload-btn');
      const modeBtns = Array.from(document.querySelectorAll('.vt-mode-btn'));
      if (!lookupForm || lookupForm.dataset.bound) return;
      lookupForm.dataset.bound = '1';

      // Mode switching
      modeBtns.forEach(b => {
        b.addEventListener('click', () => {
          const mode = b.getAttribute('data-mode');
          modeBtns.forEach(x => x.classList.toggle('active', x === b));
          if (mode === 'upload') {
            lookupForm.classList.add('d-none');
            uploadForm && uploadForm.classList.remove('d-none');
          } else {
            lookupForm.classList.remove('d-none');
            uploadForm && uploadForm.classList.add('d-none');
          }
        });
      });

      // Update placeholder based on type
      const typeSelect = document.getElementById('vt-type');
      const queryInput = document.getElementById('vt-query');
      const placeholders = { domain: 'example.com', ip: '8.8.8.8', url: 'https://example.com', hash: 'SHA-256, SHA-1 or MD5 hash' };
      if (typeSelect && queryInput) {
        typeSelect.addEventListener('change', () => { queryInput.placeholder = placeholders[typeSelect.value] || ''; });
      }

      // Shared: render VT scan results
      function renderVtResults(d, m, label) {
        const s = d.summary;
        const total = d.total_engines || 0;
        const flagged = s.malicious + s.suspicious;
        const statusColor = flagged === 0 ? '#22c55e' : flagged <= 3 ? '#f59e0b' : '#ef4444';
        const statusLabel = flagged === 0 ? 'Clean' : flagged <= 3 ? 'Suspicious' : 'Malicious';

        let html = `<div class="tool-result-explain">${label}</div>`;
        html += `<div class="text-center mb-3"><span style="display:inline-block;font-size:1.5rem;font-weight:700;color:${statusColor};border:3px solid ${statusColor};border-radius:50%;width:80px;height:80px;line-height:74px;text-align:center">${flagged}/${total}</span>`;
        html += `<div class="mt-1 fw-semibold" style="color:${statusColor}">${statusLabel}</div></div>`;

        html += `<div class="tool-stat-grid">`;
        html += `<div class="tool-stat-card"><div class="stat-value" style="color:#22c55e">${s.harmless}</div><div class="stat-label">Harmless</div></div>`;
        html += `<div class="tool-stat-card"><div class="stat-value" style="color:#ef4444">${s.malicious}</div><div class="stat-label">Malicious</div></div>`;
        html += `<div class="tool-stat-card"><div class="stat-value" style="color:#f59e0b">${s.suspicious}</div><div class="stat-label">Suspicious</div></div>`;
        html += `<div class="tool-stat-card"><div class="stat-value">${s.undetected}</div><div class="stat-label">Undetected</div></div>`;
        html += `</div>`;

        // Type-specific metadata (lookup only)
        if (d.type) {
          const meta = [];
          if (d.type === 'domain') {
            if (d.reputation != null) meta.push(['Reputation', d.reputation]);
            if (d.registrar) meta.push(['Registrar', d.registrar]);
            if (d.categories && Object.keys(d.categories).length) meta.push(['Categories', Object.values(d.categories).join(', ')]);
          } else if (d.type === 'ip') {
            if (d.country) meta.push(['Country', d.country]);
            if (d.as_owner) meta.push(['AS Owner', d.as_owner]);
            if (d.asn) meta.push(['ASN', 'AS' + d.asn]);
            if (d.network) meta.push(['Network', d.network]);
            if (d.reputation != null) meta.push(['Reputation', d.reputation]);
          } else if (d.type === 'hash') {
            if (d.file_name) meta.push(['File Name', d.file_name]);
            if (d.file_type) meta.push(['File Type', d.file_type]);
            if (d.file_size) meta.push(['File Size', (d.file_size / 1024).toFixed(1) + ' KB']);
            if (d.sha256) meta.push(['SHA-256', d.sha256]);
            if (d.md5) meta.push(['MD5', d.md5]);
          } else if (d.type === 'url') {
            if (d.final_url) meta.push(['Final URL', d.final_url]);
            if (d.title) meta.push(['Page Title', d.title]);
            if (d.categories && Object.keys(d.categories).length) meta.push(['Categories', Object.values(d.categories).join(', ')]);
          }
          if (meta.length) {
            html += `<div class="tool-section"><div class="tool-section-title"><span class="dns-type-badge type-A">INFO</span> Details</div>`;
            meta.forEach(([k, v]) => { html += `<div class="tool-kv-row"><span class="tool-kv-key">${esc(k)}</span><span class="tool-kv-val mono">${esc(String(v))}</span></div>`; });
            html += `</div>`;
          }
        }

        if (d.detections && d.detections.length) {
          html += `<div class="tool-section"><div class="tool-section-title"><span class="dns-type-badge type-MX" style="background:#ef4444">FLAGGED</span> Detections (${d.detections.length})</div>`;
          html += `<div class="table-responsive"><table class="tool-result-table"><thead><tr><th>Engine</th><th>Category</th><th>Result</th></tr></thead><tbody>`;
          d.detections.forEach(det => {
            const catColor = det.category === 'malicious' ? '#ef4444' : '#f59e0b';
            html += `<tr><td class="mono">${esc(det.engine)}</td><td><span style="color:${catColor};font-weight:600">${esc(det.category)}</span></td><td class="mono">${esc(det.result || '—')}</td></tr>`;
          });
          html += `</tbody></table></div></div>`;
        }

        // Link to VT
        let vtLink = '';
        if (d.type === 'domain') vtLink = `https://www.virustotal.com/gui/domain/${encodeURIComponent(d.query)}`;
        else if (d.type === 'ip') vtLink = `https://www.virustotal.com/gui/ip-address/${encodeURIComponent(d.query)}`;
        else if (d.type === 'hash') vtLink = `https://www.virustotal.com/gui/file/${encodeURIComponent(d.query)}`;
        else if (d.type === 'url') vtLink = `https://www.virustotal.com/gui/url/${encodeURIComponent(d.query)}`;
        else if (d.sha256) vtLink = `https://www.virustotal.com/gui/file/${d.sha256}`;
        if (vtLink) html += `<div class="text-center mt-3"><a href="${vtLink}" target="_blank" rel="noopener" class="btn btn-sm btn-outline-secondary">View on VirusTotal &rarr;</a></div>`;

        m.render(html);
      }

      // Lookup form submit
      lookupForm.addEventListener('submit', (e) => {
        e.preventDefault();
        const query = (queryInput?.value || '').trim();
        const qtype = typeSelect?.value || 'domain';
        if (!query) return;
        if (btn) btn.disabled = true;
        const m = showToolModal('VirusTotal');
        m.render('<div class="text-secondary">Scanning…</div>');

        fetch(`/api/virustotal?query=${encodeURIComponent(query)}&type=${encodeURIComponent(qtype)}`)
          .then(r => r.json())
          .then(d => {
            if (!d.ok) { m.render(`<div class="text-danger">${esc(d.error)}</div>`); return; }
            renderVtResults(d, m, `${esc(d.type.toUpperCase())} scan for <strong>${esc(d.query)}</strong> — ${d.duration_ms} ms`);
          })
          .catch(() => { m.render('<div class="text-danger">Request failed.</div>'); })
          .finally(() => { if (btn) btn.disabled = false; });
      });

      // File upload form submit
      if (uploadForm) {
        uploadForm.addEventListener('submit', (e) => {
          e.preventDefault();
          const fileInput = document.getElementById('vt-file');
          if (!fileInput || !fileInput.files.length) return;
          if (uploadBtn) uploadBtn.disabled = true;

          const m = showToolModal('VirusTotal');
          m.render('<div class="text-secondary">Uploading file to VirusTotal…</div>');

          const fd = new FormData();
          fd.append('file', fileInput.files[0]);

          fetch('/api/virustotal/upload', { method: 'POST', body: fd })
            .then(r => r.json())
            .then(d => {
              if (!d.ok) { m.render(`<div class="text-danger">${esc(d.error)}</div>`); return; }

              const filename = d.filename;
              const sizeKB = (d.size / 1024).toFixed(1);
              m.render(`<div class="text-secondary">File uploaded (${esc(filename)}, ${sizeKB} KB). Waiting for analysis…</div>`);

              // Poll for analysis results
              const analysisId = d.analysis_id;
              let pollCount = 0;
              const maxPolls = 60; // 5 minutes max (every 5s)

              function pollAnalysis() {
                pollCount++;
                fetch(`/api/virustotal/analysis?id=${encodeURIComponent(analysisId)}`)
                  .then(r => r.json())
                  .then(a => {
                    if (!a.ok) { m.render(`<div class="text-danger">${esc(a.error)}</div>`); return; }
                    if (a.status === 'completed') {
                      renderVtResults(a, m, `File scan for <strong>${esc(filename)}</strong> (${sizeKB} KB)`);
                    } else if (pollCount >= maxPolls) {
                      m.render('<div class="text-warning">Analysis is still running. Check VirusTotal later for results.</div>');
                    } else {
                      const engines = a.total_engines || 0;
                      m.render(`<div class="text-secondary">Analyzing <strong>${esc(filename)}</strong>… (${engines} engines scanned, poll ${pollCount}/${maxPolls})</div>`);
                      setTimeout(pollAnalysis, 5000);
                    }
                  })
                  .catch(() => { m.render('<div class="text-danger">Failed to check analysis status.</div>'); });
              }
              setTimeout(pollAnalysis, 5000);
            })
            .catch(() => { m.render('<div class="text-danger">Upload failed.</div>'); })
            .finally(() => { if (uploadBtn) uploadBtn.disabled = false; });
        });
      }
    })();
  }

  // ── Favorite star handling (Tools index + tool pages) ────
  function initFavStars() {
    document.querySelectorAll('.tool-fav-star').forEach(star => {
      const toolId = star.getAttribute('data-tool');
      star.textContent = isFav(toolId) ? '\u2605' : '\u2606';
      star.classList.toggle('fav-active', isFav(toolId));
      if (star.dataset.favBound) return;
      star.dataset.favBound = '1';
      star.addEventListener('click', async (e) => {
        e.preventDefault(); e.stopPropagation();
        const nowFav = await toggleFav(toolId);
        star.textContent = nowFav ? '\u2605' : '\u2606';
        star.classList.toggle('fav-active', nowFav);
      });
    });
  }

  // ── Dashboard: render favorite tool forms inline ─────────
  function initDashFavorites() {
    const grid = document.getElementById('dash-fav-grid');
    const emptyMsg = document.getElementById('dash-fav-empty');
    if (!grid) return;

    const favs = getFavorites().filter(id => TOOL_ORDER.includes(id));
    const ordered = TOOL_ORDER.filter(id => favs.includes(id));

    if (!ordered.length) {
      emptyMsg && emptyMsg.classList.remove('d-none');
      grid.classList.add('d-none');
      return;
    }
    emptyMsg && emptyMsg.classList.add('d-none');
    grid.classList.remove('d-none');

    // Fetch the /tools page to extract full tool cards
    fetch('/tools', { headers: { 'Accept': 'text/html' } })
      .then(r => r.text())
      .then(html => {
        const doc = new DOMParser().parseFromString(html, 'text/html');
        ordered.forEach(id => {
          const srcItem = doc.querySelector(`.tools-grid-item[data-tool-id="${id}"]`);
          if (!srcItem) return;
          const clone = srcItem.cloneNode(true);
          grid.appendChild(clone);
        });
        initFavStars();
        bindToolHandlers();
        renderToolIcons();
        initGridLayout(grid, 'it-tools.dash-layout', 'dash-reset-layout');
      })
      .catch(() => {
        emptyMsg && emptyMsg.classList.remove('d-none');
        grid.classList.add('d-none');
      });
  }

  // ── Render tool icons (inline SVG) ─────────────────────
  function renderToolIcons() {
    const ICON_PATHS = {
      'search': '<circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/>',
      'activity': '<polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/>',
      'git-branch': '<line x1="6" y1="3" x2="6" y2="15"/><circle cx="18" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><path d="M18 9a9 9 0 0 1-9 9"/>',
      'file-text': '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="16" y1="13" x2="8" y2="13"/><line x1="16" y1="17" x2="8" y2="17"/><polyline points="10 9 9 9 8 9"/>',
      'info': '<circle cx="12" cy="12" r="10"/><line x1="12" y1="16" x2="12" y2="12"/><line x1="12" y1="8" x2="12.01" y2="8"/>',
      'shield': '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>',
      'globe': '<circle cx="12" cy="12" r="10"/><line x1="2" y1="12" x2="22" y2="12"/><path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/>',
      'trending-up': '<polyline points="23 6 13.5 15.5 8.5 10.5 1 18"/><polyline points="17 6 23 6 23 12"/>',
      'mail': '<path d="M4 4h16c1.1 0 2 .9 2 2v12c0 1.1-.9 2-2 2H4c-1.1 0-2-.9-2-2V6c0-1.1.9-2 2-2z"/><polyline points="22,6 12,13 2,6"/>',
      'check-circle': '<path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/><polyline points="22 4 12 14.01 9 11.01"/>',
      'send': '<line x1="22" y1="2" x2="11" y2="13"/><polygon points="22 2 15 22 11 13 2 9 22 2"/>',
      'map-pin': '<path d="M21 10c0 7-9 13-9 13s-9-6-9-13a9 9 0 0 1 18 0z"/><circle cx="12" cy="10" r="3"/>',
      'corner-up-left': '<polyline points="9 14 4 9 9 4"/><path d="M20 20v-7a4 4 0 0 0-4-4H4"/>',
      'key': '<path d="M21 2l-2 2m-7.61 7.61a5.5 5.5 0 1 1-7.778 7.778 5.5 5.5 0 0 1 7.777-7.777zm0 0L15.5 7.5m0 0l3 3L22 7l-3-3m-3.5 3.5L19 4"/>',
      'hard-drive': '<line x1="22" y1="12" x2="2" y2="12"/><path d="M5.45 5.11L2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z"/><line x1="6" y1="16" x2="6.01" y2="16"/><line x1="10" y1="16" x2="10.01" y2="16"/>',
      'maximize': '<path d="M8 3H5a2 2 0 0 0-2 2v3m18 0V5a2 2 0 0 0-2-2h-3m0 18h3a2 2 0 0 0 2-2v-3M3 16v3a2 2 0 0 0 2 2h3"/>'
    };
    document.querySelectorAll('svg.tool-icon[data-tool-icon]').forEach(svg => {
      const name = svg.getAttribute('data-tool-icon');
      const paths = ICON_PATHS[name];
      if (paths) {
        svg.setAttribute('viewBox', '0 0 24 24');
        svg.innerHTML = paths;
      }
    });
  }

  // ── Shared grid layout: drag-and-drop + size picker ──
  const SIZE_OPTIONS = [
    { key: 'normal',  label: '1' },
    { key: 'wide',    label: '2' },
    { key: 'triple',  label: '3' },
    { key: 'full',    label: '▣' },
  ];

  function initGridLayout(grid, storageKey, resetBtnId) {
    if (!grid || !grid.classList.contains('tools-grid')) return;

    function getLayout() {
      try { return JSON.parse(localStorage.getItem(storageKey)) || {}; } catch(_) { return {}; }
    }
    function saveLayout(layout) {
      try { localStorage.setItem(storageKey, JSON.stringify(layout)); } catch(_) {}
    }

    function applySizeClass(el, size) {
      el.classList.remove('tool-wide', 'tool-triple', 'tool-full');
      if (size === 'wide') el.classList.add('tool-wide');
      else if (size === 'triple') el.classList.add('tool-triple');
      else if (size === 'full') el.classList.add('tool-full');
    }

    function getCurrentSize(el) {
      if (el.classList.contains('tool-full')) return 'full';
      if (el.classList.contains('tool-triple')) return 'triple';
      if (el.classList.contains('tool-wide')) return 'wide';
      return 'normal';
    }

    // Build size picker replacing old resize button
    function buildSizePickers() {
      grid.querySelectorAll('.tools-grid-item').forEach(item => {
        const oldBtn = item.querySelector('.tool-resize-btn');
        if (!oldBtn) return;
        // Don't rebuild if already converted
        if (item.querySelector('.tool-size-picker')) { oldBtn.remove(); return; }

        const toolId = oldBtn.getAttribute('data-tool-id');
        const picker = document.createElement('span');
        picker.className = 'tool-size-picker';
        picker.setAttribute('data-tool-id', toolId);

        const currentSize = getCurrentSize(item);
        SIZE_OPTIONS.forEach(opt => {
          const b = document.createElement('button');
          b.className = 'size-btn' + (opt.key === currentSize ? ' active' : '');
          b.type = 'button';
          b.textContent = opt.label;
          b.setAttribute('data-size', opt.key);
          b.title = opt.key === 'full' ? 'Full row' : opt.label + ' column' + (opt.label !== '1' ? 's' : '');
          picker.appendChild(b);
        });

        oldBtn.replaceWith(picker);
      });
    }

    function updatePickerActive(item) {
      const current = getCurrentSize(item);
      item.querySelectorAll('.tool-size-picker .size-btn').forEach(b => {
        b.classList.toggle('active', b.getAttribute('data-size') === current);
      });
    }

    // Apply saved layout: order + sizes
    function applyLayout() {
      const layout = getLayout();
      const items = Array.from(grid.querySelectorAll('.tools-grid-item'));
      const itemMap = {};
      items.forEach(el => { itemMap[el.getAttribute('data-tool-id')] = el; });

      // Apply order
      if (layout.order && Array.isArray(layout.order)) {
        const ordered = [];
        layout.order.forEach(id => { if (itemMap[id]) ordered.push(itemMap[id]); });
        items.forEach(el => { if (!ordered.includes(el)) ordered.push(el); });
        ordered.forEach(el => grid.appendChild(el));
      }

      // Apply sizes
      const sizes = layout.sizes || {};
      grid.querySelectorAll('.tools-grid-item').forEach(el => {
        const id = el.getAttribute('data-tool-id');
        applySizeClass(el, sizes[id] || 'normal');
      });
    }

    function getCurrentOrder() {
      return Array.from(grid.querySelectorAll('.tools-grid-item')).map(el => el.getAttribute('data-tool-id'));
    }

    applyLayout();
    buildSizePickers();

    // Init SortableJS
    if (typeof Sortable !== 'undefined') {
      Sortable.create(grid, {
        handle: '.tool-drag-handle',
        animation: 200,
        ghostClass: 'sortable-ghost',
        dragClass: 'sortable-drag',
        onEnd: function() {
          const layout = getLayout();
          layout.order = getCurrentOrder();
          saveLayout(layout);
        }
      });
    }

    // Size picker click handler
    grid.addEventListener('click', (e) => {
      const sizeBtn = e.target.closest('.tool-size-picker .size-btn');
      if (!sizeBtn) return;
      e.preventDefault();
      e.stopPropagation();

      const picker = sizeBtn.closest('.tool-size-picker');
      const toolId = picker.getAttribute('data-tool-id');
      const item = sizeBtn.closest('.tools-grid-item');
      if (!item || !toolId) return;

      const newSize = sizeBtn.getAttribute('data-size');
      applySizeClass(item, newSize);
      updatePickerActive(item);

      const layout = getLayout();
      if (!layout.sizes) layout.sizes = {};
      if (newSize === 'normal') { delete layout.sizes[toolId]; } else { layout.sizes[toolId] = newSize; }
      saveLayout(layout);
    });

    // Reset button
    const resetBtn = resetBtnId ? document.getElementById(resetBtnId) : null;
    if (resetBtn) {
      resetBtn.classList.remove('d-none');
      resetBtn.addEventListener('click', () => {
        try { localStorage.removeItem(storageKey); } catch(_) {}
        location.reload();
      });
    }
  }

  // ── Scroll-to-tool helper (used by global search + hash) ──
  function scrollToTool(toolId) {
    if (!toolId) return;
    const el = document.querySelector(`.tools-grid-item[data-tool-id="${toolId}"]`);
    if (!el) return;
    // Scroll into view
    el.scrollIntoView({ behavior: 'smooth', block: 'center' });
    // Highlight with a pulse
    el.classList.add('tool-highlight');
    setTimeout(() => el.classList.remove('tool-highlight'), 2000);
    // Focus the first input inside the tool card
    const input = el.querySelector('input[type="text"], input:not([type="hidden"]), select, textarea');
    if (input) setTimeout(() => input.focus(), 400);
  }

  function initEmbeddedToolView(toolsGrid) {
    if (!toolsGrid) return false;
    const onToolsPage = window.location.pathname === '/tools' || window.location.pathname === '/tools/';
    if (!onToolsPage) return false;

    const params = new URLSearchParams(window.location.search || '');
    const isEmbed = params.get('embed') === '1';
    if (!isEmbed) return false;

    const targetToolId = (params.get('tool') || window.location.hash.replace('#', '') || '').trim();
    if (!targetToolId) return false;

    const items = Array.from(toolsGrid.querySelectorAll('.tools-grid-item'));
    const target = items.find((item) => (item.getAttribute('data-tool-id') || '') === targetToolId);
    if (!target) return false;

    // Keep only the selected tool in quick-open mode
    items.forEach((item) => {
      if (item !== target) item.remove();
    });

    toolsGrid.classList.add('embed-single-tool-grid');
    target.classList.add('embed-single-tool-item');
    document.body.classList.add('embed-single-tool-mode');
    document.documentElement.classList.add('embed-single-tool-mode');

    // Make iframe page background transparent so parent modal glass shows through
    document.documentElement.style.background = 'transparent';
    document.body.style.background = 'transparent';
    const mainEl = document.querySelector('main');
    if (mainEl) mainEl.style.background = 'transparent';

    // Make selected tool full width and hide layout controls
    target.classList.remove('tool-wide', 'tool-triple');
    target.classList.add('tool-full');
    target.querySelectorAll('.tool-drag-handle, .tool-resize-btn, .tool-size-picker, .tool-fav-star').forEach((el) => {
      el.classList.add('d-none');
    });

    // Remove tools page header in embed quick-open mode
    const toolsHeader = document.querySelector('.dash-header');
    if (toolsHeader) toolsHeader.remove();

    // Focus first field inside selected tool
    const firstInput = target.querySelector('input[type="text"], input:not([type="hidden"]), select, textarea');
    if (firstInput) setTimeout(() => firstInput.focus(), 250);

    return true;
  }

  // ── Initialize based on which page we're on ─────────────
  // Load favorites from server first, then init UI
  loadFavorites().then(() => {
    initFavStars();
    bindToolHandlers();
    renderToolIcons();
    // Tools page layout
    const toolsGrid = document.getElementById('tools-grid');
    if (toolsGrid && toolsGrid.classList.contains('tools-grid')) {
      const embeddedSingleTool = initEmbeddedToolView(toolsGrid);
      if (!embeddedSingleTool) {
        initGridLayout(toolsGrid, 'it-tools.layout', 'tools-reset-layout');
        // Handle hash fragment → scroll to specific tool
        const hash = window.location.hash.replace('#', '');
        if (hash) setTimeout(() => scrollToTool(hash), 300);
      }
    }
    // Domains page layout (all cards in one grid)
    const domainsGrid = document.getElementById('domains-grid');
    if (domainsGrid && domainsGrid.classList.contains('tools-grid')) {
      initGridLayout(domainsGrid, 'it-tools.domains-layout', 'domains-reset-layout');
    }
    // Dashboard favorites
    if (document.getElementById('dash-fav-grid')) {
      initDashFavorites();
    }
  });

  const colToggles = Array.from(document.querySelectorAll('.domains-col-toggle'));
  if (colToggles.length) {
    const storageKey = 'domaincheck.domains.columns';
    const defaults = {
      mx: true,
      spf: true,
      dmarc: true,
      dnsbl: true,
      domainbl: true,
      tls: true,
      issues: true,
    };

    const readState = () => {
      try {
        const raw = window.localStorage.getItem(storageKey);
        if (!raw) return { ...defaults };
        const parsed = JSON.parse(raw);
        return { ...defaults, ...(parsed || {}) };
      } catch (_) {
        return { ...defaults };
      }
    };

    const writeState = (state) => {
      try {
        window.localStorage.setItem(storageKey, JSON.stringify(state));
      } catch (_) {
        // no-op
      }
    };

    const applyState = (state) => {
      const root = document.documentElement;
      for (const key of Object.keys(defaults)) {
        root.classList.toggle(`hide-col-${key}`, !state[key]);
      }
    };

    const state = readState();
    applyState(state);

    for (const el of colToggles) {
      const key = el.getAttribute('data-col') || '';
      if (!key) continue;
      el.checked = !!state[key];
      el.addEventListener('change', () => {
        state[key] = !!el.checked;
        writeState(state);
        applyState(state);
      });
    }

    const resetBtns = Array.from(document.querySelectorAll('.domains-cols-reset'));
    for (const btn of resetBtns) {
      btn.addEventListener('click', (e) => {
        e.preventDefault();
        for (const k of Object.keys(defaults)) state[k] = defaults[k];
        writeState(state);
        applyState(state);
        for (const el of colToggles) {
          const key = el.getAttribute('data-col') || '';
          if (!key) continue;
          el.checked = !!state[key];
        }
      });
    }
  }

  const activeRunEl = document.querySelector('[data-active-run-api]');
  const pollActiveRun = async () => {
    if (!activeRunEl) return;
    const apiUrl = activeRunEl.getAttribute('data-active-run-api');
    if (!apiUrl) return;

    try {
      const res = await fetch(apiUrl, { headers: { 'Accept': 'application/json' } });
      if (!res.ok) return;
      const payload = await res.json();
      if (!payload || !payload.active || !payload.run) {
        return;
      }

      const run = payload.run;
      const pct = Math.max(0, Math.min(100, parseInt(run.pct, 10) || 0));

      const bar = document.getElementById('active-run-progress-bar');
      if (bar) {
        bar.style.width = `${pct}%`;
        bar.textContent = `${pct}%`;
      }

      const totalEl = document.getElementById('active-run-total');
      if (totalEl) totalEl.textContent = `Total: ${run.domains_total ?? 0}`;
      const doneEl = document.getElementById('active-run-done');
      if (doneEl) doneEl.textContent = `Done: ${run.done ?? 0}`;
      const failedEl = document.getElementById('active-run-failed');
      if (failedEl) failedEl.textContent = `Failed: ${run.domains_error ?? 0}`;

      const statusEl = document.getElementById('active-run-status');
      if (statusEl) statusEl.textContent = run.status === 'running' ? 'Running' : (run.status || '—');

      const viewLink = document.getElementById('active-run-view-results');
      if (viewLink && run.id) viewLink.href = `/runs/bulk/${run.id}`;
      const csvLink = document.getElementById('active-run-csv');
      if (csvLink && run.id) csvLink.href = `/runs/bulk/${run.id}.csv`;
    } catch (_) {
      // no-op
    }
  };

  if (activeRunEl) {
    pollActiveRun();
    window.setInterval(pollActiveRun, 5000);
  }

  const progressBars = Array.from(document.querySelectorAll('[data-progress-pct]'));
  for (const bar of progressBars) {
    const raw = bar.getAttribute('data-progress-pct') || '';
    const pct = Math.max(0, Math.min(100, parseInt(raw, 10) || 0));
    bar.style.width = `${pct}%`;
    bar.textContent = `${pct}%`;
  }

  const modalEl = document.getElementById('domainReportModal');
  const modalIframe = document.getElementById('domainReportModalIframe');
  const modalTitle = document.getElementById('domainReportModalTitle');
  const modalLinks = Array.from(document.querySelectorAll('[data-report-url]'));
  if (modalEl && modalIframe && modalTitle && modalLinks.length && window.bootstrap && window.bootstrap.Modal) {
    const modal = new window.bootstrap.Modal(modalEl);
    for (const a of modalLinks) {
      a.addEventListener('click', (e) => {
        e.preventDefault();
        const url = a.getAttribute('data-report-url');
        const title = a.getAttribute('data-domain') || 'Domain report';
        if (!url) return;
        modalTitle.textContent = title;
        modalIframe.src = url;
        modal.show();
      });
    }

    modalEl.addEventListener('hidden.bs.modal', () => {
      modalIframe.src = 'about:blank';
    });
  }

  // ══════════════════════════════════════════════════════════
  // QOL: Toast notification system
  // ══════════════════════════════════════════════════════════
  function showToast(message, type = 'info') {
    const container = document.getElementById('toastContainer');
    if (!container) return;
    const colors = { success: 'text-bg-success', danger: 'text-bg-danger', warning: 'text-bg-warning', info: 'text-bg-info' };
    const el = document.createElement('div');
    el.className = `toast align-items-center ${colors[type] || colors.info} border-0`;
    el.setAttribute('role', 'alert');
    el.innerHTML = `<div class="d-flex"><div class="toast-body">${message}</div><button type="button" class="btn-close btn-close-white me-2 m-auto" data-bs-dismiss="toast"></button></div>`;
    container.appendChild(el);
    const toast = new bootstrap.Toast(el, { delay: 3500 });
    toast.show();
    el.addEventListener('hidden.bs.toast', () => el.remove());
  }

  // ══════════════════════════════════════════════════════════
  // QOL: Global search (Ctrl+K)
  // ══════════════════════════════════════════════════════════
  const globalSearchModal = document.getElementById('globalSearchModal');
  const globalSearchInput = document.getElementById('globalSearchInput');
  const globalSearchResults = document.getElementById('globalSearchResults');
  const globalSearchBtn = document.getElementById('global-search-btn');
  const toolQuickOpenModal = document.getElementById('toolQuickOpenModal');
  const toolQuickOpenIframe = document.getElementById('toolQuickOpenIframe');
  const toolQuickOpenTitle = document.getElementById('toolQuickOpenTitle');

  const SEARCH_ITEMS = [
    { label: 'Dashboard', url: '/domains', keywords: 'dashboard home overview stats' },
    { label: 'All Domains', url: '/domains/all', keywords: 'domains list manage' },
    { label: 'Tools', url: '/tools', keywords: 'tools utilities network dns' },
    { label: 'Settings', url: '/admin/settings', keywords: 'settings smtp email notifications' },
    { label: 'NSLookup', url: '/tools#nslookup', keywords: 'nslookup dns query records', toolId: 'nslookup' },
    { label: 'Ping', url: '/tools#ping', keywords: 'ping latency icmp', toolId: 'ping' },
    { label: 'Traceroute', url: '/tools#traceroute', keywords: 'traceroute hops network path', toolId: 'traceroute' },
    { label: 'HTTP Headers', url: '/tools#headers', keywords: 'headers http security', toolId: 'headers' },
    { label: 'Whois', url: '/tools#whois', keywords: 'whois registration domain', toolId: 'whois' },
    { label: 'Port Scan', url: '/tools#portscan', keywords: 'portscan ports services', toolId: 'portscan' },
    { label: 'DNS Propagation', url: '/tools#dnsprop', keywords: 'dns propagation resolvers', toolId: 'dnsprop' },
    { label: 'MTR', url: '/tools#mtr', keywords: 'mtr traceroute ping combined', toolId: 'mtr' },
    { label: 'SMTP Test', url: '/tools#smtptest', keywords: 'smtp mail server test', toolId: 'smtptest' },
    { label: 'SPF/DKIM/DMARC', url: '/tools#spfdkim', keywords: 'spf dkim dmarc email authentication', toolId: 'spfdkim' },
    { label: 'Email Deliverability', url: '/tools#emaildeliv', keywords: 'email deliverability test', toolId: 'emaildeliv' },
    { label: 'IP Geolocation', url: '/tools#geoip', keywords: 'geoip geolocation ip location', toolId: 'geoip' },
    { label: 'Reverse DNS', url: '/tools#reversedns', keywords: 'reverse dns ptr', toolId: 'reversedns' },
    { label: 'Password Generator', url: '/tools#passhash', keywords: 'password hash generator', toolId: 'passhash' },
    { label: 'Data Converter', url: '/tools#dataconv', keywords: 'data size converter bytes', toolId: 'dataconv' },
    { label: 'QR Code', url: '/tools#qrcode', keywords: 'qr code generator', toolId: 'qrcode' },
    { label: 'VirusTotal', url: '/tools#virustotal', keywords: 'virustotal malware scan', toolId: 'virustotal' },
  ];

  if (globalSearchModal && globalSearchInput && globalSearchResults) {
    let searchModalInstance = null;
    let quickOpenModalInstance = null;
    const getSearchModal = () => {
      if (!searchModalInstance) searchModalInstance = new bootstrap.Modal(globalSearchModal);
      return searchModalInstance;
    };
    const getQuickOpenModal = () => {
      if (!toolQuickOpenModal) return null;
      if (!quickOpenModalInstance) quickOpenModalInstance = new bootstrap.Modal(toolQuickOpenModal);
      return quickOpenModalInstance;
    };

    function renderSearchResults(query) {
      const q = (query || '').trim().toLowerCase();
      const matches = (!q ? SEARCH_ITEMS : SEARCH_ITEMS.filter(item =>
        item.label.toLowerCase().includes(q) || item.keywords.includes(q)
      )).slice(0, 10);

      if (!matches.length) {
        globalSearchResults.innerHTML = '<div class="text-secondary small p-2">No results.</div>';
        return;
      }

      globalSearchResults.innerHTML = matches.map(m => {
        const meta = m.toolId ? TOOL_META[m.toolId] : null;
        const icon = meta
          ? `<span class="search-result-icon"><svg class="tool-icon search-result-tool-icon" data-tool-icon="${meta.icon}" style="color:${meta.color};stroke:${meta.color};"></svg></span>`
          : '<span class="search-result-icon search-result-page-dot">•</span>';
        const badge = m.toolId ? '<span class="search-result-kind">Tool</span>' : '<span class="search-result-kind">Page</span>';
        return `<a href="${m.url}" class="d-flex align-items-center gap-2 px-3 py-2 text-decoration-none rounded search-result-item" data-tool-id="${m.toolId || ''}" data-label="${m.label}">${icon}<span class="search-result-label">${m.label}</span>${badge}</a>`;
      }).join('');
      renderToolIcons();

      // Intercept clicks on tool results to open popup tool modal
      globalSearchResults.querySelectorAll('a[data-tool-id]').forEach(a => {
        const tid = a.getAttribute('data-tool-id');
        if (tid) {
          a.addEventListener('click', (ev) => {
            ev.preventDefault();
            openToolQuick(tid, a.getAttribute('data-label') || tid);
          });
        }
      });
    }

    function openToolQuick(toolId, label) {
      if (!toolId || !toolQuickOpenIframe) return;
      const modal = getQuickOpenModal();
      if (!modal) return;
      getSearchModal().hide();
      if (toolQuickOpenTitle) toolQuickOpenTitle.textContent = label || 'Tool';
      toolQuickOpenIframe.src = `/tools?embed=1&tool=${encodeURIComponent(toolId)}`;
      modal.show();
    }

    if (toolQuickOpenModal && toolQuickOpenIframe) {
      toolQuickOpenModal.addEventListener('hidden.bs.modal', () => {
        toolQuickOpenIframe.src = 'about:blank';
      });
    }

    const openSearch = () => {
      getSearchModal().show();
      renderSearchResults(globalSearchInput.value || '');
    };

    if (globalSearchBtn) globalSearchBtn.addEventListener('click', openSearch);
    globalSearchModal.addEventListener('shown.bs.modal', () => {
      globalSearchInput.focus();
      globalSearchInput.select();
      renderSearchResults(globalSearchInput.value || '');
    });

    function navigateToTool(toolId, label) {
      openToolQuick(toolId, label || toolId);
    }

    globalSearchInput.addEventListener('input', () => {
      renderSearchResults(globalSearchInput.value || '');
    });

    globalSearchInput.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') {
        const first = globalSearchResults.querySelector('a');
        if (!first) return;
        const tid = first.getAttribute('data-tool-id');
        if (tid) { e.preventDefault(); navigateToTool(tid, first.getAttribute('data-label') || tid); }
        else {
          getSearchModal().hide();
          window.location.href = first.href;
        }
      }
    });
  }

  // ══════════════════════════════════════════════════════════
  // QOL: Keyboard shortcuts
  // ══════════════════════════════════════════════════════════
  document.addEventListener('keydown', (e) => {
    // Ctrl+K or Cmd+K → Global search
    if ((e.ctrlKey || e.metaKey) && e.key === 'k') {
      e.preventDefault();
      if (globalSearchModal) {
        const m = bootstrap.Modal.getOrCreateInstance(globalSearchModal);
        m.show();
      }
    }
    // Escape → close any open modal
    if (e.key === 'Escape') {
      const openModals = document.querySelectorAll('.modal.show');
      openModals.forEach(m => {
        const inst = bootstrap.Modal.getInstance(m);
        if (inst) inst.hide();
      });
    }
  });

  // ══════════════════════════════════════════════════════════
  // QOL: Auto-refresh Dashboard stats
  // ══════════════════════════════════════════════════════════
  const dashStatTiles = document.querySelectorAll('.stat-tile .h4');
  if (dashStatTiles.length) {
    const REFRESH_KEY = 'domaincheck.autoRefresh';
    let autoRefreshInterval = null;
    const refreshMs = 60000; // 60 seconds

    async function refreshDashStats() {
      try {
        const res = await fetch('/api/dashboard-stats', { headers: { 'Accept': 'application/json' } });
        const d = await res.json();
        if (!d || !d.ok) return;
        const s = d.stats;
        // Update stat tile values by matching text content
        const tiles = document.querySelectorAll('.stat-tile');
        tiles.forEach(tile => {
          const label = tile.querySelector('.text-secondary');
          const value = tile.querySelector('.h4');
          if (!label || !value) return;
          const text = (label.textContent || '').trim().toLowerCase();
          if (text === 'ok' && s.ok != null) value.textContent = s.ok;
          else if (text === 'attention' && s.attention != null) value.textContent = s.attention;
          else if (text === 'review' && s.warn != null) value.textContent = s.warn;
          else if (text.includes('not checked') && s.not_checked != null) value.textContent = s.not_checked;
          else if (text === 'total' && d.total != null) value.textContent = d.total;
        });
        // Update alert badge
        updateAlertBadge(d.unread_alerts || 0);
      } catch (_) {}
    }

    autoRefreshInterval = setInterval(refreshDashStats, refreshMs);
    // Initial alert count fetch
    refreshDashStats();
  }

  // ══════════════════════════════════════════════════════════
  // QOL: Health alerts notification bell
  // ══════════════════════════════════════════════════════════
  function updateAlertBadge(count) {
    const badge = document.getElementById('alert-badge');
    if (!badge) return;
    if (count > 0) {
      badge.textContent = count > 99 ? '99+' : String(count);
      badge.classList.remove('d-none');
    } else {
      badge.classList.add('d-none');
    }
  }

  // Fetch alert count on load
  (async function() {
    try {
      const res = await fetch('/api/health-alerts', { headers: { 'Accept': 'application/json' } });
      const d = await res.json();
      if (d && d.ok) updateAlertBadge(d.unread || 0);
    } catch(_) {}
  })();

  // Load alerts when modal opens
  const healthAlertsModal = document.getElementById('healthAlertsModal');
  const healthAlertsBody = document.getElementById('healthAlertsBody');
  if (healthAlertsModal && healthAlertsBody) {
    healthAlertsModal.addEventListener('show.bs.modal', async () => {
      healthAlertsBody.innerHTML = '<div class="text-secondary">Loading…</div>';
      try {
        const res = await fetch('/api/health-alerts', { headers: { 'Accept': 'application/json' } });
        const d = await res.json();
        if (!d || !d.ok) { healthAlertsBody.innerHTML = '<div class="text-danger">Failed to load.</div>'; return; }
        const alerts = d.alerts || [];
        if (!alerts.length) { healthAlertsBody.innerHTML = '<div class="text-secondary text-center py-3">No health alerts yet.</div>'; return; }
        const healthColors = { ok: 'success', warn: 'warning', attention: 'danger', unknown: 'secondary' };
        const healthLabels = { ok: 'OK', warn: 'Review', attention: 'Attention', unknown: 'Unknown' };
        let html = '';
        for (const a of alerts) {
          const oldBadge = a.old_health ? `<span class="badge text-bg-${healthColors[a.old_health] || 'secondary'}">${healthLabels[a.old_health] || a.old_health}</span>` : '<span class="text-secondary">—</span>';
          const newBadge = `<span class="badge text-bg-${healthColors[a.new_health] || 'secondary'}">${healthLabels[a.new_health] || a.new_health}</span>`;
          const unread = !a.acknowledged ? ' style="border-left:3px solid #6366f1;padding-left:0.5rem"' : '';
          html += `<div class="d-flex align-items-center gap-2 py-2 border-bottom"${unread}>`;
          html += `<div class="flex-grow-1"><div class="fw-semibold small">${a.domain}</div><div class="d-flex align-items-center gap-1 small">${oldBadge} → ${newBadge}</div></div>`;
          html += `<div class="text-secondary small text-nowrap">${a.created_at}</div></div>`;
        }
        healthAlertsBody.innerHTML = html;
      } catch(_) { healthAlertsBody.innerHTML = '<div class="text-danger">Failed to load.</div>'; }
    });

    const ackBtn = document.getElementById('ackAllAlerts');
    if (ackBtn) {
      ackBtn.addEventListener('click', async () => {
        try {
          await fetch('/api/health-alerts/acknowledge', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({})
          });
          updateAlertBadge(0);
          showToast('All alerts marked as read.', 'success');
          bootstrap.Modal.getInstance(healthAlertsModal)?.hide();
        } catch(_) { showToast('Failed to acknowledge alerts.', 'danger'); }
      });
    }
  }

  // ══════════════════════════════════════════════════════════
  // QOL: Tools page search/filter
  // ══════════════════════════════════════════════════════════
  const toolsGridEl = document.getElementById('tools-grid');
  if (toolsGridEl) {
    const _qs = new URLSearchParams(window.location.search || '');
    const _embedToolsSingle = _qs.get('embed') === '1' && !!(_qs.get('tool') || window.location.hash.replace('#', ''));
    if (!_embedToolsSingle) {
      // Add search input above tools grid if not already present
      const toolsContainer = toolsGridEl.closest('.dash-container') || toolsGridEl.parentElement;
      const existingSearch = document.getElementById('tools-search-input');
      if (!existingSearch && toolsContainer) {
        const searchRow = document.createElement('div');
        searchRow.className = 'mb-3';
        searchRow.innerHTML = '<input type="text" id="tools-search-input" class="form-control form-control-sm" placeholder="Filter tools…" style="max-width:300px" />';
        toolsContainer.insertBefore(searchRow, toolsGridEl);
      }

      const toolsSearchInput = document.getElementById('tools-search-input');
      if (toolsSearchInput) {
        toolsSearchInput.addEventListener('input', () => {
          const q = (toolsSearchInput.value || '').trim().toLowerCase();
          const items = toolsGridEl.querySelectorAll('.tools-grid-item');
          items.forEach(item => {
            const text = (item.textContent || '').toLowerCase();
            const toolId = (item.getAttribute('data-tool-id') || '').toLowerCase();
            item.style.display = (!q || text.includes(q) || toolId.includes(q)) ? '' : 'none';
          });
        });
      }
    }
  }

  // ══════════════════════════════════════════════════════════
  // QOL: Export selected domains as CSV
  // ══════════════════════════════════════════════════════════
  const exportCsvBtn = document.getElementById('bulk-export-btn');
  if (exportCsvBtn) {
    exportCsvBtn.addEventListener('click', async () => {
      const checked = Array.from(document.querySelectorAll('input.domain-select:checked'));
      const ids = checked.map(c => parseInt(c.value)).filter(Boolean);
      try {
        const res = await fetch('/api/domains/export-csv', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ domain_ids: ids })
        });
        const blob = await res.blob();
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url; a.download = 'domains_export.csv'; a.click();
        URL.revokeObjectURL(url);
        showToast('CSV exported.', 'success');
      } catch(_) { showToast('Export failed.', 'danger'); }
    });
  }

  // ══════════════════════════════════════════════════════════
  // QOL: API Key Management (Settings page)
  // ══════════════════════════════════════════════════════════
  const apiKeyCreateBtn = document.getElementById('api-key-create-btn');
  const apiKeysList = document.getElementById('api-keys-list');

  async function loadApiKeys() {
    if (!apiKeysList) return;
    try {
      const res = await fetch('/api/keys', { headers: { 'Accept': 'application/json' } });
      const d = await res.json();
      if (!d || !d.ok) { apiKeysList.innerHTML = '<div class="text-danger small">Failed to load.</div>'; return; }
      const keys = d.keys || [];
      if (!keys.length) { apiKeysList.innerHTML = '<div class="text-secondary small">No API keys yet.</div>'; return; }
      let html = '<table class="table table-sm table-hover align-middle mb-0"><thead><tr><th>Name</th><th>Prefix</th><th>Created</th><th>Last Used</th><th>Status</th><th></th></tr></thead><tbody>';
      for (const k of keys) {
        const status = k.is_active ? '<span class="badge text-bg-success">Active</span>' : '<span class="badge text-bg-secondary">Revoked</span>';
        html += `<tr><td class="fw-semibold">${esc(k.name)}</td><td class="mono small">${esc(k.prefix)}…</td><td class="text-secondary small">${k.created_at}</td><td class="text-secondary small">${k.last_used_at || 'Never'}</td><td>${status}</td>`;
        html += `<td class="text-end"><div class="d-flex gap-1 justify-content-end">`;
        if (k.is_active) html += `<button class="btn btn-sm btn-outline-warning api-key-revoke" data-id="${k.id}">Revoke</button>`;
        html += `<button class="btn btn-sm btn-outline-danger api-key-delete" data-id="${k.id}">Delete</button></div></td></tr>`;
      }
      html += '</tbody></table>';
      apiKeysList.innerHTML = html;

      apiKeysList.querySelectorAll('.api-key-revoke').forEach(btn => {
        btn.addEventListener('click', async () => {
          await fetch(`/api/keys/${btn.dataset.id}/revoke`, { method: 'POST' });
          showToast('Key revoked.', 'warning');
          loadApiKeys();
        });
      });
      apiKeysList.querySelectorAll('.api-key-delete').forEach(btn => {
        btn.addEventListener('click', async () => {
          if (!confirm('Delete this API key?')) return;
          await fetch(`/api/keys/${btn.dataset.id}`, { method: 'DELETE' });
          showToast('Key deleted.', 'success');
          loadApiKeys();
        });
      });
    } catch(_) { apiKeysList.innerHTML = '<div class="text-danger small">Failed to load.</div>'; }
  }

  if (apiKeyCreateBtn) {
    apiKeyCreateBtn.addEventListener('click', async () => {
      const nameInput = document.getElementById('api-key-name');
      const name = (nameInput?.value || '').trim();
      if (!name) { showToast('Enter a key name.', 'warning'); return; }
      try {
        const res = await fetch('/api/keys', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ name })
        });
        const d = await res.json();
        if (!d || !d.ok) { showToast(d?.error || 'Failed.', 'danger'); return; }
        const createdDiv = document.getElementById('api-key-created');
        const valueEl = document.getElementById('api-key-value');
        if (createdDiv && valueEl) {
          valueEl.textContent = d.key;
          createdDiv.classList.remove('d-none');
        }
        if (nameInput) nameInput.value = '';
        showToast('API key created.', 'success');
        loadApiKeys();
      } catch(_) { showToast('Failed to create key.', 'danger'); }
    });
    loadApiKeys();
  }

  // ══════════════════════════════════════════════════════════
  // QOL: Domain Tags Management (Settings page)
  // ══════════════════════════════════════════════════════════
  const tagCreateBtn = document.getElementById('tag-create-btn');
  const tagsList = document.getElementById('tags-list');

  async function loadTags() {
    if (!tagsList) return;
    try {
      const res = await fetch('/api/tags', { headers: { 'Accept': 'application/json' } });
      const d = await res.json();
      if (!d || !d.ok) { tagsList.innerHTML = '<div class="text-danger small">Failed to load.</div>'; return; }
      const tags = d.tags || [];
      if (!tags.length) { tagsList.innerHTML = '<div class="text-secondary small">No tags yet.</div>'; return; }
      let html = '<div class="d-flex flex-wrap gap-2">';
      for (const t of tags) {
        html += `<span class="badge d-inline-flex align-items-center gap-1 px-2 py-1" style="background:${esc(t.color)};font-size:0.8rem">`;
        html += `${esc(t.name)} <span class="text-white-50 small">(${t.count})</span>`;
        html += ` <button class="btn-close btn-close-white tag-delete" data-id="${t.id}" style="font-size:0.5rem;margin-left:0.25rem" title="Delete tag"></button>`;
        html += `</span>`;
      }
      html += '</div>';
      tagsList.innerHTML = html;

      tagsList.querySelectorAll('.tag-delete').forEach(btn => {
        btn.addEventListener('click', async (e) => {
          e.stopPropagation();
          if (!confirm('Delete this tag?')) return;
          await fetch(`/api/tags/${btn.dataset.id}`, { method: 'DELETE' });
          showToast('Tag deleted.', 'success');
          loadTags();
        });
      });
    } catch(_) { tagsList.innerHTML = '<div class="text-danger small">Failed to load.</div>'; }
  }

  if (tagCreateBtn) {
    tagCreateBtn.addEventListener('click', async () => {
      const nameInput = document.getElementById('tag-name');
      const colorInput = document.getElementById('tag-color');
      const name = (nameInput?.value || '').trim();
      const color = colorInput?.value || '#6366f1';
      if (!name) { showToast('Enter a tag name.', 'warning'); return; }
      try {
        const res = await fetch('/api/tags', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ name, color })
        });
        const d = await res.json();
        if (!d || !d.ok) { showToast(d?.error || 'Failed.', 'danger'); return; }
        if (nameInput) nameInput.value = '';
        showToast('Tag created.', 'success');
        loadTags();
      } catch(_) { showToast('Failed to create tag.', 'danger'); }
    });
    loadTags();
  }

  // ══════════════════════════════════════════════════════════
  // QOL: Domain check history (per-domain timeline)
  // ══════════════════════════════════════════════════════════
  document.addEventListener('click', async (e) => {
    const histBtn = e.target.closest('.domain-history-btn');
    if (!histBtn) return;
    e.preventDefault();
    const domainId = histBtn.dataset.domainId;
    const domainName = histBtn.dataset.domain || 'Domain';
    if (!domainId) return;

    const m = showToolModal(`${domainName} — Check History`);
    m.render('<div class="text-secondary">Loading history…</div>');
    try {
      const res = await fetch(`/api/domains/${domainId}/history`, { headers: { 'Accept': 'application/json' } });
      const d = await res.json();
      if (!d || !d.ok) { m.render('<div class="text-danger">Failed to load history.</div>'); return; }
      const history = d.history || [];
      if (!history.length) { m.render('<div class="text-secondary">No check history for this domain.</div>'); return; }

      const healthColors = { ok: 'success', warn: 'warning', attention: 'danger', unknown: 'secondary' };
      const healthLabels = { ok: 'OK', warn: 'Review', attention: 'Attention', unknown: 'Unknown' };

      let html = `<div class="tool-result-explain">Check history for <strong>${esc(d.domain)}</strong> showing the last ${history.length} runs. Track how domain health has changed over time.</div>`;
      html += `<table class="tool-result-table"><thead><tr><th>Date</th><th>Status</th><th>Health</th><th>MX</th><th>SPF</th><th>DMARC</th><th>TLS</th></tr></thead><tbody>`;
      for (const h of history) {
        const hBadge = `<span class="badge text-bg-${healthColors[h.health] || 'secondary'}">${healthLabels[h.health] || h.health}</span>`;
        const sBadge = h.status === 'ok' ? '<span class="badge text-bg-success">OK</span>' : `<span class="badge text-bg-danger">${esc(h.status)}</span>`;
        const mx = h.has_mx === true ? '✓' : h.has_mx === false ? '✗' : '—';
        const spf = h.has_spf === true ? '✓' : h.has_spf === false ? '✗' : '—';
        const dmarc = h.has_dmarc === true ? '✓' : h.has_dmarc === false ? '✗' : '—';
        const tls = h.tls_ok === true ? '✓' : h.tls_ok === false ? '✗' : '—';
        const tlsDays = h.tls_days != null ? ` <span class="text-secondary small">(${h.tls_days}d)</span>` : '';
        html += `<tr><td class="text-secondary small text-nowrap">${h.started_at}</td><td>${sBadge}</td><td>${hBadge}</td>`;
        html += `<td class="${h.has_mx ? 'text-success' : 'text-danger'}">${mx}</td>`;
        html += `<td class="${h.has_spf ? 'text-success' : 'text-danger'}">${spf}</td>`;
        html += `<td class="${h.has_dmarc ? 'text-success' : 'text-danger'}">${dmarc}</td>`;
        html += `<td class="${h.tls_ok ? 'text-success' : 'text-danger'}">${tls}${tlsDays}</td></tr>`;
      }
      html += '</tbody></table>';
      m.render(html);
    } catch(_) { m.render('<div class="text-danger">Failed to load history.</div>'); }
  });

  // ══════════════════════════════════════════════════════════
  // QOL: Export domain report as PDF (print-based)
  // ══════════════════════════════════════════════════════════
  document.addEventListener('click', (e) => {
    const pdfBtn = e.target.closest('.export-pdf-btn');
    if (!pdfBtn) return;
    e.preventDefault();
    const iframe = document.getElementById('domainReportModalIframe');
    if (iframe && iframe.contentWindow) {
      try {
        iframe.contentWindow.print();
      } catch(_) {
        showToast('Use Ctrl+P to print/save as PDF.', 'info');
      }
    } else {
      showToast('Open a domain report first, then click Export PDF.', 'info');
    }
  });

  // ══════════════════════════════════════════════════════════
  // QOL: Domain drag-and-drop ordering (All Domains page)
  // ══════════════════════════════════════════════════════════
  const domainsTbody = document.querySelector('.table-sticky-header tbody');
  if (domainsTbody && typeof Sortable !== 'undefined') {
    Sortable.create(domainsTbody, {
      handle: 'td:first-child',
      animation: 200,
      ghostClass: 'sortable-ghost',
      onEnd: async function() {
        const rows = Array.from(domainsTbody.querySelectorAll('tr'));
        const order = rows.map(r => {
          const cb = r.querySelector('input.domain-select');
          return cb ? parseInt(cb.value) : null;
        }).filter(Boolean);
        try {
          await fetch('/api/domains/reorder', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ order })
          });
        } catch(_) {}
      }
    });
  }
});
