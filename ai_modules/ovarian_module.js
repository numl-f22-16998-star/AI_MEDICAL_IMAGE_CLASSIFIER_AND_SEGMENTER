(function () {
      'use strict';

      // Offline inline SVG renderer replacing unpkg.com/lucide@latest CDN
      const OFFLINE_LUCIDE_ICONS = {
        'activity': '<polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/>',
        'file-code-2': '<path d="M4 22h14a2 2 0 0 0 2-2V7l-5-5H6a2 2 0 0 0-2 2v4"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/><path d="m5 12-3 3 3 3"/><path d="m9 18 3-3-3-3"/>',
        'external-link': '<path d="M15 3h6v6"/><path d="M10 14 21 3"/><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>',
        'rotate-ccw': '<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/>',
        'upload-cloud': '<path d="M4 14.899A7 7 0 1 1 15.71 8h1.79a4.5 4.5 0 0 1 2.5 8.242"/><path d="M12 12v9"/><path d="m16 16-4-4-4 4"/>',
        'loader-2': '<path d="M21 12a9 9 0 1 1-6.219-8.56"/>',
        'scan-search': '<path d="M3 7V5a2 2 0 0 1 2-2h2"/><path d="M17 3h2a2 2 0 0 1 2 2v2"/><path d="M21 17v2a2 2 0 0 1-2 2h-2"/><path d="M7 21H5a2 2 0 0 1-2-2v-2"/><circle cx="12" cy="12" r="3"/><path d="m16 16-1.9-1.9"/>',
        'clock': '<circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/>',
        'alert-triangle': '<path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z"/><path d="M12 9v4"/><path d="M12 17h.01"/>',
        'refresh-cw': '<path d="M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8"/><path d="M21 3v5h-5"/><path d="M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16"/><path d="M8 16H3v5"/>',
        'layers': '<polygon points="12 2 2 7 12 12 22 7 12 2"/><polyline points="2 17 12 22 22 17"/><polyline points="2 12 12 17 22 12"/>',
        'terminal': '<polyline points="4 17 10 11 4 5"/><line x1="12" x2="20" y1="19" y2="19"/>',
        'download': '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" x2="12" y1="15" y2="3"/>',
        'copy': '<rect width="14" height="14" x="8" y="8" rx="2" ry="2"/><path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"/>'
      };
      document.querySelectorAll('i[data-lucide]').forEach((el) => {
        const name = el.getAttribute('data-lucide');
        const inner = OFFLINE_LUCIDE_ICONS[name] || '';
        const cls = el.getAttribute('class') || 'w-4 h-4';
        const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
        svg.setAttribute('class', cls);
        svg.setAttribute('viewBox', '0 0 24 24');
        svg.setAttribute('fill', 'none');
        svg.setAttribute('stroke', 'currentColor');
        svg.setAttribute('stroke-width', '2');
        svg.setAttribute('stroke-linecap', 'round');
        svg.setAttribute('stroke-linejoin', 'round');
        svg.innerHTML = inner;
        el.replaceWith(svg);
      });

      // =======================================================================
      // Configuration & Heuristic Key Dictionaries
      // =======================================================================
      // HMS backend proxies to https://suleman87-ovarian-fastapi-backend.hf.space/predict
      const API_URL = '/ai/ovarian/predict';

      const DIAGNOSIS_KEYS = [
        'diagnosis', 'prediction', 'predicted_class', 'class', 'class_name',
        'label', 'tumor_type', 'result', 'category', 'malignancy', 'status'
      ];

      const CONFIDENCE_KEYS = [
        'confidence', 'score', 'probability', 'prob', 'accuracy', 'certainty', 'max_prob'
      ];

      const PROB_MAP_KEYS = [
        'probabilities', 'class_probabilities', 'probs', 'scores', 'predictions', 'all_probabilities'
      ];

      const ORIGINAL_IMG_KEYS = [
        'original_b64', 'original_image', 'input_image', 'original', 'image_b64', 'ultrasound_b64'
      ];

      const OVERLAY_IMG_KEYS = [
        'overlay_base64', 'overlay_b64', 'overlay', 'segmentation_overlay', 'blended', 'blended_image', 'result_image'
      ];

      // =======================================================================
      // Application State
      // =======================================================================
      const state = {
        file: null,
        localDataUrl: null,
        localWidth: 0,
        localHeight: 0,
        isLoading: false,
        startTime: 0,
        timerHandle: null,
        latencySec: 0,
        rawResponse: null,
        parsed: null, // Structured normalized model output
        activeTab: 'overlay',
        showFullBase64InJson: false,
        compositor: {
          selectedLayerIndex: 0,
          opacity: 0.65,
          tint: 'none', // 'none' or hex color
          baseImageObj: null,
          layerImageObj: null
        }
      };

      // =======================================================================
      // DOM Elements
      // =======================================================================
      const dom = {
        fileInput: document.getElementById('fileInput'),
        dropZone: document.getElementById('dropZone'),
        previewWrapper: document.getElementById('previewWrapper'),
        localPreviewImg: document.getElementById('localPreviewImg'),
        metaFileName: document.getElementById('metaFileName'),
        metaResolution: document.getElementById('metaResolution'),
        metaFileSize: document.getElementById('metaFileSize'),
        resetBtn: document.getElementById('resetBtn'),
        analyzeBtn: document.getElementById('analyzeBtn'),
        analyzeBtnText: document.getElementById('analyzeBtnText'),
        inferenceOverlay: document.getElementById('inferenceOverlay'),
        overlayStopwatch: document.getElementById('overlayStopwatch'),

        // Telemetry & Errors
        serverHealthDot: document.getElementById('serverHealthDot'),
        telemetryBadgeIcon: document.getElementById('telemetryBadgeIcon'),
        telemetryHeading: document.getElementById('telemetryHeading'),
        telemetrySubtext: document.getElementById('telemetrySubtext'),
        stopwatchPill: document.getElementById('stopwatchPill'),
        telemetryProgressContainer: document.getElementById('telemetryProgressContainer'),
        telemetryProgressBar: document.getElementById('telemetryProgressBar'),
        telemetryStageNote: document.getElementById('telemetryStageNote'),
        errorBanner: document.getElementById('errorBanner'),
        errorStatusBadge: document.getElementById('errorStatusBadge'),
        errorDetailText: document.getElementById('errorDetailText'),
        retryBtn: document.getElementById('retryBtn'),

        // Left Column Diagnostic Verdict
        diagnosticSummaryCard: document.getElementById('diagnosticSummaryCard'),
        latencyBadge: document.getElementById('latencyBadge'),
        diagnosisPill: document.getElementById('diagnosisPill'),
        diagnosisDot: document.getElementById('diagnosisDot'),
        diagnosisLabelText: document.getElementById('diagnosisLabelText'),
        confidenceHeadline: document.getElementById('confidenceHeadline'),
        confidenceSubLabel: document.getElementById('confidenceSubLabel'),
        confidenceProgressBar: document.getElementById('confidenceProgressBar'),
        probabilitiesSection: document.getElementById('probabilitiesSection'),
        probabilitiesList: document.getElementById('probabilitiesList'),
        metadataMetricsSection: document.getElementById('metadataMetricsSection'),
        metadataMetricsGrid: document.getElementById('metadataMetricsGrid'),

        // Right Column Views
        emptyRightState: document.getElementById('emptyRightState'),
        activeRightWorkspace: document.getElementById('activeRightWorkspace'),
        detectedAssetsSummary: document.getElementById('detectedAssetsSummary'),
        copyCurlBtn: document.getElementById('copyCurlBtn'),
        exportPrimaryPngBtn: document.getElementById('exportPrimaryPngBtn'),
        maskCountPill: document.getElementById('maskCountPill'),

        // Tab 1: Canvas Compositor
        overlayModeBadge: document.getElementById('overlayModeBadge'),
        overlaySourceNote: document.getElementById('overlaySourceNote'),
        maskSelectorWrap: document.getElementById('maskSelectorWrap'),
        activeMaskSelect: document.getElementById('activeMaskSelect'),
        compositeCanvas: document.getElementById('compositeCanvas'),
        canvasOverlayTag: document.getElementById('canvasOverlayTag'),
        overlayOpacitySlider: document.getElementById('overlayOpacitySlider'),
        opacityPercentLabel: document.getElementById('opacityPercentLabel'),

        // Tab 2: Comparison
        compareLeftKey: document.getElementById('compareLeftKey'),
        compareRightKey: document.getElementById('compareRightKey'),
        compareLeftImg: document.getElementById('compareLeftImg'),
        compareRightImg: document.getElementById('compareRightImg'),
        downloadLeftCompareBtn: document.getElementById('downloadLeftCompareBtn'),
        downloadRightCompareBtn: document.getElementById('downloadRightCompareBtn'),

        // Tab 3: Raw Masks Grid
        rawMasksGrid: document.getElementById('rawMasksGrid'),

        // Tab 4: JSON Viewer
        toggleFullJsonBtn: document.getElementById('toggleFullJsonBtn'),
        copyJsonPayloadBtn: document.getElementById('copyJsonPayloadBtn'),
        jsonViewerPre: document.getElementById('jsonViewerPre'),
        toastContainer: document.getElementById('toastContainer')
      };

      // =======================================================================
      // Utility Functions
      // =======================================================================
      function formatBytes(bytes) {
        if (!bytes) return '0 B';
        const units = ['B', 'KB', 'MB', 'GB'];
        const i = Math.floor(Math.log(bytes) / Math.log(1024));
        return `${(bytes / Math.pow(1024, i)).toFixed(1)} ${units[i]}`;
      }

      function showToast(message, variant = 'info') {
        const el = document.createElement('div');
        const styleMap = {
          info: 'bg-slate-900 text-white border-slate-700',
          success: 'bg-tealmed-900 text-white border-tealmed-700',
          error: 'bg-rose-900 text-white border-rose-700'
        };
        el.className = `pointer-events-auto px-4 py-2.5 rounded-xl border text-xs font-medium shadow-lg transition-all duration-300 transform translate-y-2 opacity-0 ${styleMap[variant] || styleMap.info}`;
        el.textContent = message;
        dom.toastContainer.appendChild(el);
        requestAnimationFrame(() => el.classList.remove('translate-y-2', 'opacity-0'));
        setTimeout(() => {
          el.classList.add('opacity-0', 'translate-y-2');
          setTimeout(() => el.remove(), 300);
        }, 3200);
      }

      function copyToClipboard(text, successMsg) {
        const ta = document.createElement('textarea');
        ta.value = text;
        ta.style.position = 'fixed';
        ta.style.opacity = '0';
        document.body.appendChild(ta);
        ta.select();
        try {
          document.execCommand('copy');
          showToast(successMsg, 'success');
        } catch (err) {
          showToast('Clipboard copy failed.', 'error');
        }
        document.body.removeChild(ta);
      }

      function downloadDataUrl(dataUrl, filename) {
        if (!dataUrl) {
          showToast('No image available to export.', 'error');
          return;
        }
        const a = document.createElement('a');
        a.href = dataUrl;
        a.download = filename;
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        showToast(`Exported ${filename}`, 'success');
      }

      function normalizeBase64Image(val) {
        if (typeof val !== 'string') return null;
        const trimmed = val.trim();
        if (trimmed.length < 64) return null;
        if (trimmed.startsWith('data:image/')) return trimmed;
        // Heuristic check for valid base64 image payload (PNG starts with iVBOR, JPEG with /9j/, WEBP with UklGR)
        const base64Regex = /^[A-Za-z0-9+/=\r\n]+$/;
        if (base64Regex.test(trimmed)) {
          let mime = 'image/png';
          if (trimmed.startsWith('/9j/')) mime = 'image/jpeg';
          else if (trimmed.startsWith('UklGR')) mime = 'image/webp';
          return `data:${mime};base64,${trimmed}`;
        }
        return null;
      }

      function loadHtmlImage(src) {
        return new Promise((resolve, reject) => {
          const img = new Image();
          img.onload = () => resolve(img);
          img.onerror = (e) => reject(e);
          img.src = src;
        });
      }

      // =======================================================================
      // File Selection & Drag-and-Drop
      // =======================================================================
      function handleFileSelected(file) {
        if (!file) return;
        const allowed = ['image/png', 'image/jpeg', 'image/jpg', 'image/webp', 'image/bmp'];
        if (!allowed.includes(file.type)) {
          showToast('Unsupported image type. Use PNG, JPG, JPEG, WEBP, or BMP.', 'error');
          return;
        }

        const reader = new FileReader();
        reader.onload = (ev) => {
          const dataUrl = ev.target.result;
          const probe = new Image();
          probe.onload = () => {
            state.file = file;
            state.localDataUrl = dataUrl;
            state.localWidth = probe.naturalWidth;
            state.localHeight = probe.naturalHeight;

            dom.localPreviewImg.src = dataUrl;
            dom.metaFileName.textContent = file.name;
            dom.metaResolution.textContent = `${probe.naturalWidth} × ${probe.naturalHeight}`;
            dom.metaFileSize.textContent = formatBytes(file.size);

            dom.dropZone.classList.add('hidden');
            dom.previewWrapper.classList.remove('hidden');
            dom.resetBtn.classList.remove('hidden');
            dom.analyzeBtn.disabled = false;
            dom.errorBanner.classList.add('hidden');
          };
          probe.src = dataUrl;
        };
        reader.readAsDataURL(file);
      }

      function resetWorkbench() {
        if (state.isLoading) return;
        state.file = null;
        state.localDataUrl = null;
        state.rawResponse = null;
        state.parsed = null;

        dom.fileInput.value = '';
        dom.localPreviewImg.src = '';
        dom.previewWrapper.classList.add('hidden');
        dom.resetBtn.classList.add('hidden');
        dom.dropZone.classList.remove('hidden');
        dom.analyzeBtn.disabled = true;
        dom.errorBanner.classList.add('hidden');
        dom.diagnosticSummaryCard.classList.add('hidden');
        dom.activeRightWorkspace.classList.add('hidden');
        dom.emptyRightState.classList.remove('hidden');
      }

      dom.dropZone.addEventListener('click', () => dom.fileInput.click());
      dom.dropZone.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          dom.fileInput.click();
        }
      });

      dom.fileInput.addEventListener('change', (e) => {
        if (e.target.files?.[0]) handleFileSelected(e.target.files[0]);
      });

      ['dragenter', 'dragover'].forEach((evt) => {
        dom.dropZone.addEventListener(evt, (e) => {
          e.preventDefault();
          e.stopPropagation();
          dom.dropZone.classList.add('border-tealmed-600', 'bg-tealmed-50/40');
        });
      });

      ['dragleave', 'drop'].forEach((evt) => {
        dom.dropZone.addEventListener(evt, (e) => {
          e.preventDefault();
          e.stopPropagation();
          dom.dropZone.classList.remove('border-tealmed-600', 'bg-tealmed-50/40');
        });
      });

      dom.dropZone.addEventListener('drop', (e) => {
        const f = e.dataTransfer?.files?.[0];
        if (f) handleFileSelected(f);
      });

      dom.resetBtn.addEventListener('click', resetWorkbench);

      // =======================================================================
      // Cold-Start Stopwatch & Telemetry
      // =======================================================================
      function startStopwatch() {
        state.isLoading = true;
        state.startTime = performance.now();

        dom.analyzeBtn.disabled = true;
        dom.resetBtn.disabled = true;
        dom.analyzeBtnText.textContent = 'Analyzing Ultrasound...';
        dom.inferenceOverlay.classList.remove('hidden');
        dom.errorBanner.classList.add('hidden');
        dom.telemetryProgressContainer.classList.remove('hidden');

        dom.telemetryBadgeIcon.className = 'w-8 h-8 rounded-xl bg-tealmed-50 border border-tealmed-200 text-tealmed-700 flex items-center justify-center shrink-0 mt-0.5';
        dom.telemetryHeading.textContent = 'Executing POST /predict on Hugging Face...';

        state.timerHandle = setInterval(() => {
          const sec = (performance.now() - state.startTime) / 1000;
          const label = `${sec.toFixed(1)}s`;
          dom.stopwatchPill.textContent = label;
          dom.overlayStopwatch.textContent = `Elapsed: ${label}`;

          if (sec < 4.5) {
            const pct = Math.min(35, (sec / 4.5) * 35);
            dom.telemetryProgressBar.style.width = `${pct}%`;
            dom.telemetryStageNote.textContent = 'Uploading ultrasound image & invoking model...';
          } else if (sec < 50) {
            const pct = Math.min(92, 35 + ((sec - 4.5) / 45.5) * 57);
            dom.telemetryProgressBar.style.width = `${pct}%`;
            dom.telemetryStageNote.textContent = 'Container waking up from sleep (cold-start takes ~30–50s)...';
          } else {
            dom.telemetryProgressBar.style.width = '96%';
            dom.telemetryStageNote.textContent = 'Encoding segmentation masks & JSON response...';
          }
        }, 100);
      }

      function stopStopwatch(ok, sec) {
        state.isLoading = false;
        clearInterval(state.timerHandle);
        state.timerHandle = null;
        state.latencySec = sec;

        dom.analyzeBtn.disabled = false;
        dom.resetBtn.disabled = false;
        dom.analyzeBtnText.textContent = 'Run Ultrasound Analysis';
        dom.inferenceOverlay.classList.add('hidden');
        dom.telemetryProgressContainer.classList.add('hidden');

        if (ok) {
          dom.serverHealthDot.className = 'w-2 h-2 rounded-full bg-emerald-500';
          dom.telemetryBadgeIcon.className = 'w-8 h-8 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-700 flex items-center justify-center shrink-0 mt-0.5';
          dom.telemetryHeading.textContent = 'Inference Container Warm & Active';
          dom.telemetrySubtext.innerHTML = `Completed in <span class="font-mono font-semibold text-slate-900">${sec.toFixed(2)}s</span>. Subsequent scans will execute rapidly (2–4s).`;
        } else {
          dom.serverHealthDot.className = 'w-2 h-2 rounded-full bg-rose-500';
          dom.telemetryBadgeIcon.className = 'w-8 h-8 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 flex items-center justify-center shrink-0 mt-0.5';
          dom.telemetryHeading.textContent = 'Inference Connection Interrupted';
        }
      }

      // =======================================================================
      // Adaptive Schema Parser for Any Ovarian FastAPI Response Shape
      // =======================================================================
      function parseAdaptiveApiResponse(payload) {
        const result = {
          diagnosis: null,
          confidencePct: null,
          confidenceRaw: null,
          probabilities: [], // Array of { label, pct }
          originalImage: null, // { key, dataUrl }
          overlayImage: null,  // { key, dataUrl }
          masks: [],           // Array of { key, label, dataUrl }
          allImages: [],       // All detected base64 images
          scalars: []          // Extra numeric/text metadata
        };

        const consumedKeys = new Set();

        // Flatten 1 level if wrapped inside { data: {...} } or { result: {...} }
        let root = payload;
        if (payload && typeof payload === 'object' && !Array.isArray(payload)) {
          if (payload.data && typeof payload.data === 'object' && !Array.isArray(payload.data)) {
            root = { ...payload, ...payload.data };
          }
        }

        const entries = Object.entries(root || {});

        // 1. Extract Diagnosis / Predicted Class
        for (const key of DIAGNOSIS_KEYS) {
          const found = entries.find(([k]) => k.toLowerCase() === key);
          if (found && (typeof found[1] === 'string' || typeof found[1] === 'number')) {
            result.diagnosis = String(found[1]);
            consumedKeys.add(found[0]);
            break;
          }
        }

        // 2. Extract Confidence Score
        for (const key of CONFIDENCE_KEYS) {
          const found = entries.find(([k]) => k.toLowerCase() === key);
          if (found && typeof found[1] === 'number' && !Number.isNaN(found[1])) {
            result.confidenceRaw = found[1];
            result.confidencePct = found[1] <= 1 ? found[1] * 100 : found[1];
            consumedKeys.add(found[0]);
            break;
          }
        }

        // 3. Extract Probability Distribution Map or Array
        for (const key of PROB_MAP_KEYS) {
          const found = entries.find(([k]) => k.toLowerCase() === key);
          if (found && found[1] && typeof found[1] === 'object') {
            consumedKeys.add(found[0]);
            if (Array.isArray(found[1])) {
              found[1].forEach((item, idx) => {
                if (typeof item === 'number') {
                  result.probabilities.push({ label: `Class ${idx}`, pct: item <= 1 ? item * 100 : item });
                } else if (item && typeof item === 'object') {
                  const lbl = item.label || item.class || item.name || `Class ${idx}`;
                  const val = Number(item.probability ?? item.prob ?? item.score ?? item.confidence ?? 0);
                  result.probabilities.push({ label: String(lbl), pct: val <= 1 ? val * 100 : val });
                }
              });
            } else {
              Object.entries(found[1]).forEach(([clsName, val]) => {
                const num = Number(val);
                if (!Number.isNaN(num)) {
                  result.probabilities.push({ label: clsName, pct: num <= 1 ? num * 100 : num });
                }
              });
            }
            break;
          }
        }

        // Sort probabilities descending & infer diagnosis/confidence if missing
        if (result.probabilities.length > 0) {
          result.probabilities.sort((a, b) => b.pct - a.pct);
          if (!result.diagnosis) result.diagnosis = result.probabilities[0].label;
          if (result.confidencePct === null) {
            result.confidencePct = result.probabilities[0].pct;
            result.confidenceRaw = result.probabilities[0].pct / 100;
          }
        }

        // 4. Scan All Keys for Base64 Images & Classify into Original, Overlay, or Masks
        for (const [k, v] of entries) {
          const dataUrl = normalizeBase64Image(v);
          if (dataUrl) {
            consumedKeys.add(k);
            const lk = k.toLowerCase();
            const imgObj = { key: k, label: humanizeKey(k), dataUrl };
            result.allImages.push(imgObj);

            if (ORIGINAL_IMG_KEYS.includes(lk) || lk.includes('orig') || lk.includes('input')) {
              if (!result.originalImage) result.originalImage = imgObj;
            } else if (OVERLAY_IMG_KEYS.includes(lk) || lk.includes('overlay') || lk.includes('blend')) {
              if (!result.overlayImage) result.overlayImage = imgObj;
            } else {
              result.masks.push(imgObj);
            }
          }
        }

        // Fallback original image to user's uploaded image if API didn't echo original_b64
        if (!result.originalImage && state.localDataUrl) {
          result.originalImage = {
            key: 'client_uploaded_scan',
            label: 'Uploaded Ultrasound Scan',
            dataUrl: state.localDataUrl
          };
        }

        // 5. Collect Remaining Scalar Telemetry & Clinical Metrics
        for (const [k, v] of entries) {
          if (consumedKeys.has(k)) continue;
          if (v === null || v === undefined || v === '') continue;
          if (typeof v === 'string' && v.length > 120) continue; // skip long strings/empty base64
          if (typeof v === 'string' || typeof v === 'number' || typeof v === 'boolean') {
            result.scalars.push({
              key: k,
              label: humanizeKey(k),
              value: typeof v === 'number' ? (Number.isInteger(v) ? v : Number(v.toFixed(4))) : String(v)
            });
          }
        }

        return result;
      }

      function humanizeKey(key) {
        return key
          .replace(/_/g, ' ')
          .replace(/([a-z])([A-Z])/g, '$1 $2')
          .replace(/\b\w/g, (c) => c.toUpperCase());
      }

      function getDiagnosisVisualStyle(diagnosisText) {
        const d = (diagnosisText || '').toLowerCase();
        if (d.includes('malignant') || d.includes('cancer') || d.includes('carcinoma') || d.includes('high')) {
          return {
            pill: 'bg-rose-50 border-rose-200 text-rose-800',
            dot: 'bg-rose-600',
            bar: 'bg-rose-600'
          };
        }
        if (d.includes('borderline') || d.includes('indeterminate') || d.includes('suspicious') || d.includes('moderate')) {
          return {
            pill: 'bg-amber-50 border-amber-200 text-amber-800',
            dot: 'bg-amber-500',
            bar: 'bg-amber-500'
          };
        }
        if (d.includes('benign') || d.includes('normal') || d.includes('healthy') || d.includes('cyst')) {
          return {
            pill: 'bg-emerald-50 border-emerald-200 text-emerald-800',
            dot: 'bg-emerald-500',
            bar: 'bg-emerald-600'
          };
        }
        return {
          pill: 'bg-indigomed-50 border-indigomed-200 text-indigomed-800',
          dot: 'bg-indigomed-600',
          bar: 'bg-indigomed-600'
        };
      }

      // =======================================================================
      // Execute POST /predict API Request
      // =======================================================================
      async function runUltrasoundAnalysis() {
        if (!state.file || state.isLoading) return;
        startStopwatch();

        try {
          const formData = new FormData();
          formData.append('file', state.file, state.file.name);

          const response = await fetch(API_URL, {
            method: 'POST',
            body: formData
          });

          const elapsed = (performance.now() - state.startTime) / 1000;

          if (!response.ok) {
            let errDetail = `HTTP ${response.status} ${response.statusText}`;
            try {
              const errBody = await response.json();
              if (errBody.detail) {
                errDetail += ` — ${typeof errBody.detail === 'string' ? errBody.detail : JSON.stringify(errBody.detail)}`;
              }
            } catch (_) {}
            const err = new Error(errDetail);
            err.status = response.status;
            throw err;
          }

          const json = await response.json();
          stopStopwatch(true, elapsed);

          state.rawResponse = json;
          state.parsed = parseAdaptiveApiResponse(json);

          await renderDiagnosticWorkspace();
          if (window.HMSBridge) {
            const p = state.parsed;
            const maskMap = {};
            (p.masks || []).forEach((m) => { maskMap[m.key] = m.dataUrl; });
            await window.HMSBridge.saveInferenceResult({
              ai_diagnosis: p.diagnosis || 'Unknown',
              ai_confidence: p.confidencePct,
              metrics: { probabilities: p.probabilities, scalars: p.scalars, latency_sec: elapsed },
              original_b64: p.originalImage ? p.originalImage.dataUrl : state.localDataUrl,
              overlay_b64: p.overlayImage ? p.overlayImage.dataUrl : dom.compositeCanvas.toDataURL('image/png'),
              masks: maskMap
            });
          }
          showToast('Ultrasound analysis completed successfully.', 'success');

        } catch (error) {
          const elapsed = (performance.now() - state.startTime) / 1000;
          stopStopwatch(false, elapsed);

          dom.errorStatusBadge.textContent = error.status ? `HTTP ${error.status}` : 'NETWORK / CORS';
          let msg = error.message || 'Unexpected error contacting FastAPI server.';
          if (error.name === 'TypeError' && msg.includes('Failed to fetch')) {
            msg = 'Network or CORS error reaching Hugging Face Space. If the Space is still booting from cold-start, wait 10–15 seconds and click Retry Request.';
          }
          dom.errorDetailText.textContent = msg;
          dom.errorBanner.classList.remove('hidden');
          showToast('Ultrasound analysis failed. Check diagnostics.', 'error');
        }
      }

      dom.analyzeBtn.addEventListener('click', runUltrasoundAnalysis);
      dom.retryBtn.addEventListener('click', runUltrasoundAnalysis);

      // =======================================================================
      // Render Parsed Classification, Probabilities, Canvas & Masks
      // =======================================================================
      async function renderDiagnosticWorkspace() {
        const p = state.parsed;
        if (!p) return;

        // 1. Left Column: Diagnostic Summary Card
        dom.diagnosticSummaryCard.classList.remove('hidden');
        dom.latencyBadge.textContent = `Latency: ${state.latencySec.toFixed(2)}s`;

        const diagText = p.diagnosis || 'Response Parsed (See JSON)';
        const style = getDiagnosisVisualStyle(diagText);

        dom.diagnosisPill.className = `inline-flex items-center gap-2 px-3 py-1.5 rounded-lg text-sm font-bold border ${style.pill}`;
        dom.diagnosisDot.className = `w-2.5 h-2.5 rounded-full ${style.dot}`;
        dom.diagnosisLabelText.textContent = diagText;

        if (p.confidencePct !== null) {
          const clamped = Math.max(0, Math.min(100, p.confidencePct));
          dom.confidenceHeadline.textContent = `${clamped.toFixed(1)}%`;
          dom.confidenceSubLabel.textContent = p.confidenceRaw !== null ? `Raw: ${Number(p.confidenceRaw).toFixed(4)}` : '';
          dom.confidenceProgressBar.className = `h-full rounded-full transition-all duration-500 ${style.bar}`;
          dom.confidenceProgressBar.style.width = `${clamped}%`;
        } else {
          dom.confidenceHeadline.textContent = 'N/A';
          dom.confidenceSubLabel.textContent = 'No scalar confidence field';
          dom.confidenceProgressBar.style.width = '0%';
        }

        // Ranked Probabilities List
        if (p.probabilities.length > 0) {
          dom.probabilitiesSection.classList.remove('hidden');
          dom.probabilitiesList.innerHTML = p.probabilities.map((item) => {
            const pct = Math.max(0, Math.min(100, item.pct));
            const itemStyle = getDiagnosisVisualStyle(item.label);
            return `
              <div class="space-y-1">
                <div class="flex justify-between text-xs">
                  <span class="font-medium text-slate-700">${escapeHtml(item.label)}</span>
                  <span class="font-mono font-semibold text-slate-800">${pct.toFixed(1)}%</span>
                </div>
                <div class="w-full h-1.5 bg-slate-100 rounded-full overflow-hidden">
                  <div class="h-full rounded-full ${itemStyle.bar}" style="width: ${pct}%"></div>
                </div>
              </div>
            `;
          }).join('');
        } else {
          dom.probabilitiesSection.classList.add('hidden');
        }

        // Scalar Telemetry & Morphometrics Grid
        if (p.scalars.length > 0) {
          dom.metadataMetricsSection.classList.remove('hidden');
          dom.metadataMetricsGrid.innerHTML = p.scalars.map((m) => `
            <div class="p-2.5 rounded-xl bg-slate-50 border border-slate-200/80">
              <span class="text-[10px] uppercase tracking-wider text-slate-400 block truncate">${escapeHtml(m.label)}</span>
              <span class="font-mono text-xs font-semibold text-slate-800 block truncate mt-0.5">${escapeHtml(String(m.value))}</span>
            </div>
          `).join('');
        } else {
          dom.metadataMetricsSection.classList.add('hidden');
        }

        // 2. Right Column: Reveal Workspace
        dom.emptyRightState.classList.add('hidden');
        dom.activeRightWorkspace.classList.remove('hidden');

        const totalVisuals = p.allImages.length;
        dom.detectedAssetsSummary.textContent = totalVisuals > 0
          ? `Detected ${totalVisuals} base64 visual output${totalVisuals > 1 ? 's' : ''} in response`
          : 'No base64 image outputs returned — displaying uploaded scan & JSON schema';

        // Build selectable layers for Canvas Compositor (prioritize overlayImage, then masks)
        const compositeLayers = [];
        if (p.overlayImage) compositeLayers.push({ ...p.overlayImage, isPreblended: true });
        p.masks.forEach((m) => compositeLayers.push({ ...m, isPreblended: false }));

        dom.maskCountPill.textContent = String(p.allImages.length);

        if (compositeLayers.length > 1) {
          dom.maskSelectorWrap.classList.remove('hidden');
          dom.activeMaskSelect.innerHTML = compositeLayers
            .map((l, idx) => `<option value="${idx}">${escapeHtml(l.label)} (${escapeHtml(l.key)})</option>`)
            .join('');
        } else {
          dom.maskSelectorWrap.classList.add('hidden');
        }

        state.compositor.selectedLayerIndex = 0;
        state.compositor.layers = compositeLayers;

        await setupAndDrawCanvas();
        setupSideBySideComparison();
        renderRawMasksGrid();
        renderJsonInspector();
      }

      // =======================================================================
      // Tab 1: HTML5 Canvas Compositor (Blends Mask over Original Ultrasound)
      // =======================================================================
      async function setupAndDrawCanvas() {
        const p = state.parsed;
        if (!p || !p.originalImage) return;

        try {
          state.compositor.baseImageObj = await loadHtmlImage(p.originalImage.dataUrl);
        } catch (_) {
          return;
        }

        const layers = state.compositor.layers || [];
        const activeLayer = layers[state.compositor.selectedLayerIndex] || null;

        if (activeLayer) {
          try {
            state.compositor.layerImageObj = await loadHtmlImage(activeLayer.dataUrl);
            dom.overlayModeBadge.textContent = activeLayer.isPreblended ? 'OVERLAY + BLEND' : 'MASK COMPOSITOR';
            dom.overlaySourceNote.textContent = `Active layer: ${activeLayer.key}`;
          } catch (_) {
            state.compositor.layerImageObj = null;
          }
        } else {
          state.compositor.layerImageObj = null;
          dom.overlayModeBadge.textContent = 'INPUT ONLY';
          dom.overlaySourceNote.textContent = 'API did not return a segmentation mask for this scan';
        }

        redrawCompositeCanvas();
      }

      function redrawCompositeCanvas() {
        const baseImg = state.compositor.baseImageObj;
        if (!baseImg) return;

        const canvas = dom.compositeCanvas;
        const ctx = canvas.getContext('2d');
        const w = baseImg.naturalWidth || 512;
        const h = baseImg.naturalHeight || 512;

        canvas.width = w;
        canvas.height = h;
        dom.canvasOverlayTag.textContent = `${w} × ${h} px`;

        ctx.clearRect(0, 0, w, h);
        ctx.globalAlpha = 1.0;
        ctx.globalCompositeOperation = 'source-over';
        ctx.drawImage(baseImg, 0, 0, w, h);

        const layerImg = state.compositor.layerImageObj;
        const layers = state.compositor.layers || [];
        const activeLayer = layers[state.compositor.selectedLayerIndex];

        if (layerImg && activeLayer) {
          const opacity = state.compositor.opacity;
          const tint = state.compositor.tint;

          if (tint === 'none') {
            ctx.save();
            ctx.globalAlpha = opacity;
            // Use screen blending for binary/black-background masks so ultrasound shows underneath
            if (!activeLayer.isPreblended) {
              ctx.globalCompositeOperation = 'screen';
            }
            ctx.drawImage(layerImg, 0, 0, w, h);
            ctx.restore();
          } else {
            // Offscreen tinting: converts bright mask pixels into chosen diagnostic highlight color
            const off = document.createElement('canvas');
            off.width = w;
            off.height = h;
            const octx = off.getContext('2d');
            octx.drawImage(layerImg, 0, 0, w, h);

            const imgData = octx.getImageData(0, 0, w, h);
            const d = imgData.data;
            const rgb = hexToRgb(tint);

            for (let i = 0; i < d.length; i += 4) {
              const lum = (d[i] + d[i + 1] + d[i + 2]) / 3;
              const alphaFactor = (lum / 255) * (d[i + 3] / 255);
              if (alphaFactor > 0.08) {
                d[i] = rgb.r;
                d[i + 1] = rgb.g;
                d[i + 2] = rgb.b;
                d[i + 3] = Math.round(alphaFactor * 255);
              } else {
                d[i + 3] = 0;
              }
            }
            octx.putImageData(imgData, 0, 0);

            ctx.save();
            ctx.globalAlpha = opacity;
            ctx.drawImage(off, 0, 0, w, h);
            ctx.restore();
          }
        }
      }

      function hexToRgb(hex) {
        const clean = hex.replace('#', '');
        const num = parseInt(clean, 16);
        return { r: (num >> 16) & 255, g: (num >> 8) & 255, b: num & 255 };
      }

      dom.activeMaskSelect.addEventListener('change', async (e) => {
        state.compositor.selectedLayerIndex = Number(e.target.value);
        await setupAndDrawCanvas();
      });

      dom.overlayOpacitySlider.addEventListener('input', (e) => {
        const val = Number(e.target.value);
        state.compositor.opacity = val / 100;
        dom.opacityPercentLabel.textContent = `${val}%`;
        redrawCompositeCanvas();
      });

      document.querySelectorAll('.tint-btn').forEach((btn) => {
        btn.addEventListener('click', () => {
          state.compositor.tint = btn.dataset.tint;
          document.querySelectorAll('.tint-btn').forEach((b) => {
            b.classList.remove('ring-2', 'ring-tealmed-600', 'ring-offset-1');
          });
          btn.classList.add('ring-2', 'ring-tealmed-600', 'ring-offset-1');
          redrawCompositeCanvas();
        });
      });

      dom.exportPrimaryPngBtn.addEventListener('click', () => {
        if (!state.parsed) return;
        const baseName = state.file ? state.file.name.replace(/\.[^/.]+$/, '') : 'ovarian_scan';
        const dataUrl = dom.compositeCanvas.toDataURL('image/png');
        downloadDataUrl(dataUrl, `${baseName}_segmented_composite.png`);
      });

      // =======================================================================
      // Tab 2: Side-by-Side Comparison
      // =======================================================================
      function setupSideBySideComparison() {
        const p = state.parsed;
        if (!p) return;

        const leftImg = p.originalImage;
        const rightImg = p.overlayImage || p.masks[0] || p.originalImage;

        if (leftImg) {
          dom.compareLeftImg.src = leftImg.dataUrl;
          dom.compareLeftKey.textContent = leftImg.key;
        }
        if (rightImg) {
          dom.compareRightImg.src = rightImg.dataUrl;
          dom.compareRightKey.textContent = rightImg.key;
        }
      }

      dom.downloadLeftCompareBtn.addEventListener('click', () => {
        const baseName = state.file ? state.file.name.replace(/\.[^/.]+$/, '') : 'ovarian_scan';
        downloadDataUrl(dom.compareLeftImg.src, `${baseName}_original.png`);
      });

      dom.downloadRightCompareBtn.addEventListener('click', () => {
        const baseName = state.file ? state.file.name.replace(/\.[^/.]+$/, '') : 'ovarian_scan';
        downloadDataUrl(dom.compareRightImg.src, `${baseName}_segmented.png`);
      });

      // =======================================================================
      // Tab 3: Raw Masks & Layers Grid
      // =======================================================================
      function renderRawMasksGrid() {
        const p = state.parsed;
        if (!p) return;

        if (p.allImages.length === 0) {
          dom.rawMasksGrid.innerHTML = `
            <div class="col-span-full p-8 text-center rounded-xl bg-slate-50 border border-slate-200 text-xs text-slate-500">
              No base64 image or mask fields were returned in the JSON payload.
            </div>
          `;
          return;
        }

        dom.rawMasksGrid.innerHTML = p.allImages.map((imgObj, idx) => `
          <div class="rounded-xl border border-slate-200 overflow-hidden bg-slate-50 flex flex-col">
            <div class="px-3.5 py-2.5 bg-white border-b border-slate-200 flex items-center justify-between gap-2">
              <div class="min-w-0">
                <span class="text-xs font-bold text-slate-800 block truncate">${escapeHtml(imgObj.label)}</span>
                <span class="font-mono text-[11px] text-slate-400 block truncate">${escapeHtml(imgObj.key)}</span>
              </div>
              <button type="button"
                      data-raw-idx="${idx}"
                      class="raw-mask-dl-btn shrink-0 inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-xs font-semibold text-tealmed-700 bg-tealmed-50 hover:bg-tealmed-100 border border-tealmed-200 transition-colors">
                <span>Export PNG</span>
              </button>
            </div>
            <div class="aspect-square mask-checkerboard flex items-center justify-center p-2">
              <img src="${imgObj.dataUrl}" alt="${escapeHtml(imgObj.label)}" class="w-full h-full object-contain" />
            </div>
          </div>
        `).join('');

        document.querySelectorAll('.raw-mask-dl-btn').forEach((btn) => {
          btn.addEventListener('click', () => {
            const idx = Number(btn.dataset.rawIdx);
            const target = p.allImages[idx];
            if (target) {
              const baseName = state.file ? state.file.name.replace(/\.[^/.]+$/, '') : 'ovarian_scan';
              downloadDataUrl(target.dataUrl, `${baseName}_${target.key}.png`);
            }
          });
        });
      }

      // =======================================================================
      // Tab 4: Syntax-Highlighted Live JSON Schema & cURL Generator
      // =======================================================================
      function buildDisplayJsonObject(obj, showFullB64) {
        if (obj === null || typeof obj !== 'object') {
          if (typeof obj === 'string' && !showFullB64 && obj.length > 100) {
            return `${obj.slice(0, 44)}...[truncated ${obj.length} chars]`;
          }
          return obj;
        }
        if (Array.isArray(obj)) {
          return obj.map((item) => buildDisplayJsonObject(item, showFullB64));
        }
        const out = {};
        for (const [k, v] of Object.entries(obj)) {
          out[k] = buildDisplayJsonObject(v, showFullB64);
        }
        return out;
      }

      function syntaxHighlightJson(jsonStr) {
        const escaped = jsonStr
          .replace(/&/g, '&amp;')
          .replace(/</g, '&lt;')
          .replace(/>/g, '&gt;');

        return escaped.replace(
          /("(\\u[a-zA-Z0-9]{4}|\\[^u]|[^\\"])*"(\s*:)?|\b(true|false|null)\b|-?\d+(?:\.\d*)?(?:[eE][+\-]?\d+)?)/g,
          (match) => {
            let cls = 'text-amber-300'; // number
            if (/^"/.test(match)) {
              if (/:$/.test(match)) {
                cls = 'text-teal-300 font-semibold'; // key
              } else {
                cls = 'text-emerald-300'; // string
              }
            } else if (/true|false/.test(match)) {
              cls = 'text-indigo-300 font-semibold';
            } else if (/null/.test(match)) {
              cls = 'text-rose-400';
            }
            return `<span class="${cls}">${match}</span>`;
          }
        );
      }

      function renderJsonInspector() {
        if (!state.rawResponse) return;
        const prepared = buildDisplayJsonObject(state.rawResponse, state.showFullBase64InJson);
        const pretty = JSON.stringify(prepared, null, 2);
        dom.jsonViewerPre.innerHTML = syntaxHighlightJson(pretty);
      }

      dom.toggleFullJsonBtn.addEventListener('click', () => {
        state.showFullBase64InJson = !state.showFullBase64InJson;
        dom.toggleFullJsonBtn.textContent = state.showFullBase64InJson
          ? 'Truncate Base64 Strings'
          : 'Show Full Base64 Strings';
        renderJsonInspector();
      });

      dom.copyJsonPayloadBtn.addEventListener('click', () => {
        if (!state.rawResponse) return;
        const prepared = buildDisplayJsonObject(state.rawResponse, state.showFullBase64InJson);
        copyToClipboard(JSON.stringify(prepared, null, 2), 'JSON payload copied to clipboard.');
      });

      dom.copyCurlBtn.addEventListener('click', () => {
        const fname = state.file ? state.file.name : 'ovarian_ultrasound.png';
        const curlCmd = `curl -X POST "${API_URL}" \\\n  -H "accept: application/json" \\\n  -H "Content-Type: multipart/form-data" \\\n  -F "file=@${fname}"`;
        copyToClipboard(curlCmd, 'cURL command copied to clipboard.');
      });

      // =======================================================================
      // Tab Navigation Switching
      // =======================================================================
      document.querySelectorAll('.viewer-tab').forEach((btn) => {
        btn.addEventListener('click', () => {
          const tab = btn.dataset.tab;
          state.activeTab = tab;

          document.querySelectorAll('.viewer-tab').forEach((b) => {
            b.className = 'viewer-tab px-3.5 py-2.5 text-xs font-medium rounded-t-xl border-b-2 border-transparent text-slate-600 hover:text-slate-900 whitespace-nowrap transition-colors';
          });
          btn.className = 'viewer-tab px-3.5 py-2.5 text-xs font-semibold rounded-t-xl border-b-2 border-tealmed-700 text-tealmed-800 bg-white whitespace-nowrap transition-colors';

          document.querySelectorAll('.viewer-panel').forEach((panel) => panel.classList.add('hidden'));
          const activePanel = document.getElementById(`tabPanel-${tab}`);
          if (activePanel) activePanel.classList.remove('hidden');
        });
      });

      function escapeHtml(str) {
        return String(str)
          .replace(/&/g, '&amp;')
          .replace(/</g, '&lt;')
          .replace(/>/g, '&gt;')
          .replace(/"/g, '&quot;');
      }

      window.HMSWorkbench = {
        preloadFile: (file) => handleFileSelected(file)
      };
    })();
