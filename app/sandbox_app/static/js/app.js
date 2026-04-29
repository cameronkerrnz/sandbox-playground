/**
 * Sandbox Jail Playground - Frontend
 */

(function() {
  'use strict';

  var form = document.getElementById('url-form');
  var urlInput = document.getElementById('url-input');
  var goBtn = document.getElementById('go-btn');
  var refreshBtn = document.getElementById('refresh-btn');
  var resultsSection = document.getElementById('results');
  var resultsGrid = document.getElementById('results-grid');
  var selectorDiv = document.getElementById('sandbox-selector');
  var rendererDiv = document.getElementById('renderer-selector');
  var pollInterval = null;
  var currentJobId = null;
  var sandboxInfo = {};
  var rendererConfig = { available: [], default: 'playwright' };

  // Fetch sandbox metadata and renderer config on load
  fetch('/api/sandbox-info')
    .then(function(r) { return r.json(); })
    .then(function(data) {
      sandboxInfo = data;
      buildSelector();
    });

  fetch('/api/renderers')
    .then(function(r) { return r.json(); })
    .then(function(data) {
      rendererConfig = data;
      buildRendererSelector();
    });

  form.addEventListener('submit', function(e) {
    e.preventDefault();
    submitUrl();
  });

  refreshBtn.addEventListener('click', function() {
    if (currentJobId) pollStatus();
  });

  // --- Selector ---

  function buildSelector() {
    var keys = Object.keys(sandboxInfo);
    selectorDiv.innerHTML = '<span class="selector-label">Sandboxes:</span> ' +
      keys.map(function(key) {
        var info = sandboxInfo[key];
        return '<label class="sandbox-checkbox">' +
          '<input type="checkbox" value="' + key + '" checked> ' +
          info.label +
        '</label>';
      }).join(' ');
  }

  function getSelectedSandboxes() {
    var checks = selectorDiv.querySelectorAll('input[type="checkbox"]');
    var sel = [];
    checks.forEach(function(cb) { if (cb.checked) sel.push(cb.value); });
    return sel;
  }

  function buildRendererSelector() {
    var avail = rendererConfig.available || [];
    if (avail.length <= 1) {
      // Only one renderer — no need to show a selector
      rendererDiv.innerHTML = '';
      return;
    }
    var labels = { phantomjs: 'PhantomJS', playwright: 'Playwright' };
    rendererDiv.innerHTML = '<span class="selector-label">Renderer:</span> ' +
      avail.map(function(r) {
        var checked = (r === rendererConfig.default) ? ' checked' : '';
        return '<label class="renderer-radio">' +
          '<input type="radio" name="renderer" value="' + r + '"' + checked + '> ' +
          (labels[r] || r) +
        '</label>';
      }).join(' ');
  }

  function getSelectedRenderer() {
    var radios = rendererDiv.querySelectorAll('input[name="renderer"]');
    for (var i = 0; i < radios.length; i++) {
      if (radios[i].checked) return radios[i].value;
    }
    return rendererConfig.default;
  }

  // --- Submit ---

  function submitUrl() {
    var url = urlInput.value.trim();
    if (!url) return;

    var selected = getSelectedSandboxes();
    if (selected.length === 0) {
      alert('Select at least one sandbox.');
      return;
    }

    goBtn.disabled = true;
    goBtn.textContent = 'Running...';
    refreshBtn.classList.add('hidden');
    resultsSection.classList.remove('hidden');

    buildResultColumns(selected);

    fetch('/api/submit', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url: url, sandboxes: selected, renderer: getSelectedRenderer() })
    })
    .then(function(r) { return r.json(); })
    .then(function(data) {
      if (data.error) {
        alert('Error: ' + data.error);
        resetForm();
        return;
      }
      currentJobId = data.job_id;
      startPolling();
    })
    .catch(function(err) {
      alert('Request failed: ' + err.message);
      resetForm();
    });
  }

  // --- Result columns ---

  function buildResultColumns(selected) {
    resultsGrid.innerHTML = '';
    // Adjust grid columns to match selection count
    resultsGrid.style.gridTemplateColumns = 'repeat(' + selected.length + ', 1fr)';

    selected.forEach(function(key) {
      var info = sandboxInfo[key] || {};
      var col = document.createElement('div');
      col.className = 'sandbox-col';
      col.setAttribute('data-sandbox', key);
      col.innerHTML =
        '<h2>' + esc(info.label || key) + '</h2>' +
        '<div class="status-badge pending">Pending</div>' +
        '<div class="bats-summary"></div>' +
        '<div class="screenshot-container"></div>' +
        renderProsConsHtml(info.pros_cons) +
        renderAvailabilityHtml(info.availability) +
        renderCommentaryHtml(info.commentary) +
        '<details class="sandbox-description">' +
          '<summary>How it works</summary>' +
          '<pre>' + esc(info.description || '') + '</pre>' +
        '</details>' +
        '<details class="sandbox-command">' +
          '<summary>Run command</summary>' +
          '<pre>' + esc(info.run_command || '') + '</pre>' +
        '</details>' +
        '<details class="sandbox-command">' +
          '<summary>Interactive shell</summary>' +
          '<pre>' + esc(info.shell_command || '') + '</pre>' +
        '</details>' +
        '<details class="tap-output">' +
          '<summary>Test output</summary>' +
          '<pre></pre>' +
        '</details>' +
        '<details class="log-output">' +
          '<summary>Sandbox log</summary>' +
          '<pre></pre>' +
        '</details>' +
        '<div class="error-message"></div>';
      resultsGrid.appendChild(col);
    });
  }

  // --- Polling ---

  function startPolling() {
    if (pollInterval) clearInterval(pollInterval);
    pollInterval = setInterval(pollStatus, 2000);
    pollStatus();
  }

  function stopPolling() {
    if (pollInterval) {
      clearInterval(pollInterval);
      pollInterval = null;
    }
    resetForm();
    refreshBtn.classList.remove('hidden');
  }

  function pollStatus() {
    if (!currentJobId) return;

    fetch('/api/status/' + currentJobId)
      .then(function(r) { return r.json(); })
      .then(function(data) {
        updateResults(data);

        var sandboxes = data.sandboxes || {};
        var allDone = true;
        for (var key in sandboxes) {
          if (sandboxes[key].status !== 'completed' && sandboxes[key].status !== 'failed') {
            allDone = false;
            break;
          }
        }
        if (allDone) stopPolling();
      })
      .catch(function(err) {
        console.error('Polling error:', err);
      });
  }

  // --- Render results ---

  function updateResults(data) {
    var sandboxes = data.sandboxes || {};

    for (var stype in sandboxes) {
      var info = sandboxes[stype];
      var col = document.querySelector('.sandbox-col[data-sandbox="' + stype + '"]');
      if (!col) continue;

      var badge = col.querySelector('.status-badge');
      badge.className = 'status-badge ' + info.status;
      badge.textContent = capitalize(info.status);

      var summary = col.querySelector('.bats-summary');
      if (info.bats_passed !== null || info.bats_failed !== null) {
        var p = info.bats_passed || 0;
        var f = info.bats_failed || 0;
        summary.innerHTML =
          '<span class="passed">' + p + ' passed</span> / ' +
          '<span class="failed">' + f + ' failed</span>' +
          ' (' + (p + f) + ' total)';
      }

      var screenshotDiv = col.querySelector('.screenshot-container');
      if (info.screenshot_url && !screenshotDiv.dataset.loaded) {
        screenshotDiv.dataset.loaded = '1';
        screenshotDiv.innerHTML =
          '<img src="' + info.screenshot_url + '" alt="Screenshot">' +
          '<a href="' + info.screenshot_url + '" target="_blank" class="screenshot-link">Open full image</a>';
        screenshotDiv.addEventListener('click', function(e) {
          if (e.target.tagName === 'A') return; // let the link work normally
          this.classList.toggle('expanded');
        });
      }

      var tapPre = col.querySelector('.tap-output pre');
      if (info.bats_output) {
        tapPre.innerHTML = colorizeTap(info.bats_output);
      }

      var logPre = col.querySelector('.log-output pre');
      if (info.log_output) {
        logPre.textContent = info.log_output;
      }

      var errorDiv = col.querySelector('.error-message');
      if (info.error_message) {
        errorDiv.textContent = info.error_message;
      }
    }
  }

  // --- Helpers ---

  function renderProsConsHtml(pc) {
    if (!pc) return '';
    var html = '<details class="pros-cons"><summary>Pros &amp; Cons</summary><div class="pros-cons-body">';
    html += '<div class="pros-list"><h4>Pros</h4><ul>';
    (pc.pros || []).forEach(function(p) { html += '<li>' + esc(p) + '</li>'; });
    html += '</ul></div>';
    html += '<div class="cons-list"><h4>Cons</h4><ul>';
    (pc.cons || []).forEach(function(c) { html += '<li>' + esc(c) + '</li>'; });
    html += '</ul></div>';
    if (pc.permissions) {
      html += '<div class="permissions"><h4>Permissions</h4><p>' + esc(pc.permissions) + '</p></div>';
    }
    if (pc.best_for) {
      html += '<div class="best-for"><strong>Best for:</strong> ' + esc(pc.best_for) + '</div>';
    }
    html += '</div></details>';
    return html;
  }

  function renderAvailabilityHtml(avail) {
    if (!avail) return '';
    var html = '<details class="availability"><summary>Availability</summary><div class="availability-body">';
    if (avail.debian) {
      html += '<div class="avail-row"><span class="avail-label">Debian/Ubuntu:</span> ' + esc(avail.debian) + '</div>';
    }
    if (avail.redhat) {
      html += '<div class="avail-row"><span class="avail-label">RHEL/Fedora:</span> ' + esc(avail.redhat) + '</div>';
    }
    if (avail.notes) {
      html += '<div class="avail-notes">' + esc(avail.notes) + '</div>';
    }
    html += '</div></details>';
    return html;
  }

  function renderCommentaryHtml(md) {
    if (!md) return '';
    return '<details class="commentary">' +
      '<summary>Human Commentary</summary>' +
      '<div class="commentary-body">' + renderMarkdown(md) + '</div>' +
    '</details>';
  }

  function renderMarkdown(text) {
    // Simple markdown to HTML: headings, bold, italic, code blocks, inline code, lists, blockquotes, paragraphs
    var html = esc(text);

    // Fenced code blocks (``` ... ```)
    html = html.replace(/```(\w*)\n([\s\S]*?)```/g, function(_, lang, code) {
      return '<pre><code>' + code.trim() + '</code></pre>';
    });

    // Headings (#### to #)
    html = html.replace(/^#### (.+)$/gm, '<h6>$1</h6>');
    html = html.replace(/^### (.+)$/gm, '<h5>$1</h5>');
    html = html.replace(/^## (.+)$/gm, '<h4>$1</h4>');
    html = html.replace(/^# (.+)$/gm, '<h3>$1</h3>');

    // Bold and italic
    html = html.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
    html = html.replace(/\*(.+?)\*/g, '<em>$1</em>');

    // Inline code
    html = html.replace(/`([^`]+)`/g, '<code>$1</code>');

    // Blockquotes
    html = html.replace(/^&gt; (.+)$/gm, '<blockquote>$1</blockquote>');

    // Bullet lists: collapse consecutive "- " lines into <ul>
    html = html.replace(/(^- .+\n?)+/gm, function(block) {
      var items = block.trim().split('\n').map(function(line) {
        return '<li>' + line.replace(/^- /, '') + '</li>';
      }).join('');
      return '<ul>' + items + '</ul>';
    });

    // Paragraphs: wrap remaining text blocks separated by blank lines
    html = html.replace(/\n{2,}/g, '</p><p>');
    // Don't wrap block elements in <p>
    html = '<p>' + html + '</p>';
    html = html.replace(/<p>\s*(<(?:h[3-6]|ul|pre|blockquote))/g, '$1');
    html = html.replace(/(<\/(?:h[3-6]|ul|pre|blockquote)>)\s*<\/p>/g, '$1');
    html = html.replace(/<p>\s*<\/p>/g, '');

    return html;
  }

  function colorizeTap(text) {
    return esc(text)
      .replace(/^(ok .*)$/gm, '<span class="tap-ok">$1</span>')
      .replace(/^(not ok .*)$/gm, '<span class="tap-not-ok">$1</span>');
  }

  function esc(s) {
    if (!s) return '';
    return s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  }

  function capitalize(s) {
    return s ? s.charAt(0).toUpperCase() + s.slice(1) : '';
  }

  function resetForm() {
    goBtn.disabled = false;
    goBtn.textContent = 'Go';
  }
})();
