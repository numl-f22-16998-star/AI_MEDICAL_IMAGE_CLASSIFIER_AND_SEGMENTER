(function () {
      'use strict';

      // =======================================================================
      // Configuration & Clinical Badge Styling
      // =======================================================================
      // HMS backend proxies to https://suleman87-ovarian-fastapi-backend.hf.space/predict_xray
      const API_ENDPOINT = '/ai/chest_xray/predict';
      const PNG_DATA_PREFIX = 'data:image/png;base64,';

      const DIAGNOSIS_STYLES = {
        Normal: {
          label: 'Normal',
          note: 'No COVID-19 pneumonia or pneumothorax opacities detected.',
          badge: 'bg-emerald-50 border-emerald-200 text-emerald-800',
          dot: 'bg-emerald-500'
        },
        'COVID-19': {
          label: 'COVID-19',
          note: 'Ground-glass / consolidative pulmonary opacities localized (Red overlay).',
          badge: 'bg-rose-50 border-rose-200 text-rose-800',
          dot: 'bg-rose-600'
        },
        Pneumothorax: {
          label: 'Pneumothorax',
          note: 'Pleural air space / collapsed lung margin localized (Cyan overlay).',
          badge: 'bg-cyan-50 border-cyan-200 text-cyan-800',
          dot: 'bg-cyan-500'
        }
      };

      // =======================================================================
      // Application State
      // =======================================================================
      const state = {
        file: null,
        localPreviewUrl: null,
        isAnalyzing: false,
        startTime: 0,
        timerInterval: null,
        latencySec: 0,
        rawJson: null,
        showFullBase64: false,
        mixer: {
          baseImg: null,
          covidMaskImg: null,
          ptxMaskImg: null,
          showCovid: true,
          showPtx: true,
          covidOpacity: 0.75,
          ptxOpacity: 0.75
        }
      };

      // =======================================================================
      // DOM References
      // =======================================================================
      const dom = {
        fileInput: document.getElementById('fileInput'),
        dropZone: document.getElementById('dropZone'),
        previewContainer: document.getElementById('previewContainer'),
        localPreviewImg: document.getElementById('localPreviewImg'),
        metaFileName: document.getElementById('metaFileName'),
        metaDimensions: document.getElementById('metaDimensions'),
        metaFileSize: document.getElementById('metaFileSize'),
        clearBtn: document.getElementById('clearBtn'),
        analyzeBtn: document.getElementById('analyzeBtn'),
        analyzeBtnText: document.getElementById('analyzeBtnText'),
        scanOverlay: document.getElementById('scanOverlay'),
        overlayTimerText: document.getElementById('overlayTimerText'),

        // Telemetry & Errors
        serverStatusDot: document.getElementById('serverStatusDot'),
        telemetryIconWrap: document.getElementById('telemetryIconWrap'),
        telemetryTitle: document.getElementById('telemetryTitle'),
        telemetryDescription: document.getElementById('telemetryDescription'),
        liveTimerBadge: document.getElementById('liveTimerBadge'),
        coldStartProgressWrap: document.getElementById('coldStartProgressWrap'),
        coldStartProgressBar: document.getElementById('coldStartProgressBar'),
        coldStartStageText: document.getElementById('coldStartStageText'),
        errorCard: document.getElementById('errorCard'),
        errorCodeBadge: document.getElementById('errorCodeBadge'),
        errorMessageText: document.getElementById('errorMessageText'),
        retryBtn: document.getElementById('retryBtn'),

        // Results Containers
        emptyResultsState: document.getElementById('emptyResultsState'),
        resultsWorkspace: document.getElementById('resultsWorkspace'),
        latencyBadge: document.getElementById('latencyBadge'),
        diagnosisBadge: document.getElementById('diagnosisBadge'),
        diagnosisDot: document.getElementById('diagnosisDot'),
        diagnosisLabel: document.getElementById('diagnosisLabel'),
        diagnosisSubNote: document.getElementById('diagnosisSubNote'),
        confidenceText: document.getElementById('confidenceText'),

        // 3-Class Probability Bars
        probNormalText: document.getElementById('probNormalText'),
        probNormalBar: document.getElementById('probNormalBar'),
        probCovidText: document.getElementById('probCovidText'),
        probCovidBar: document.getElementById('probCovidBar'),
        probPtxText: document.getElementById('probPtxText'),
        probPtxBar: document.getElementById('probPtxBar'),

        // Viewer Tabs & Images
        downloadPrimaryOverlayBtn: document.getElementById('downloadPrimaryOverlayBtn'),
        downloadPrimaryLabel: document.getElementById('downloadPrimaryLabel'),
        overlayFallbackBanner: document.getElementById('overlayFallbackBanner'),
        tab1OverlayImg: document.getElementById('tab1OverlayImg'),
        tab1Tag: document.getElementById('tab1Tag'),

        compareClaheImg: document.getElementById('compareClaheImg'),
        compareOverlayImg: document.getElementById('compareOverlayImg'),
        compareRightTitle: document.getElementById('compareRightTitle'),
        compareRightKey: document.getElementById('compareRightKey'),
        downloadClaheBtn: document.getElementById('downloadClaheBtn'),
        downloadCompareRightBtn: document.getElementById('downloadCompareRightBtn'),

        // Interactive Layer Mixer
        mixerCanvas: document.getElementById('mixerCanvas'),
        toggleCovidMask: document.getElementById('toggleCovidMask'),
        sliderCovidMask: document.getElementById('sliderCovidMask'),
        opacityCovidLabel: document.getElementById('opacityCovidLabel'),
        togglePtxMask: document.getElementById('togglePtxMask'),
        sliderPtxMask: document.getElementById('sliderPtxMask'),
        opacityPtxLabel: document.getElementById('opacityPtxLabel'),
        resetMixerBtn: document.getElementById('resetMixerBtn'),
        exportMixerCanvasBtn: document.getElementById('exportMixerCanvasBtn'),

        // All Masks Grid & JSON/cURL
        gridOriginalImg: document.getElementById('gridOriginalImg'),
        gridCombinedMaskImg: document.getElementById('gridCombinedMaskImg'),
        gridCovidMaskImg: document.getElementById('gridCovidMaskImg'),
        gridPtxMaskImg: document.getElementById('gridPtxMaskImg'),
        toggleFullBase64Btn: document.getElementById('toggleFullBase64Btn'),
        copyJsonBtn: document.getElementById('copyJsonBtn'),
        copyCurlBtn: document.getElementById('copyCurlBtn'),
        jsonCodePre: document.getElementById('jsonCodePre'),
        toastContainer: document.getElementById('toastContainer')
      };

      // =======================================================================
      // Helper Utilities
      // =======================================================================
      function formatBytes(bytes) {
        if (!bytes) return '0 B';
        const units = ['B', 'KB', 'MB', 'GB'];
        const i = Math.floor(Math.log(bytes) / Math.log(1024));
        return `${(bytes / Math.pow(1024, i)).toFixed(1)} ${units[i]}`;
      }

      /**
       * Safely converts raw base64 PNG strings into valid Data URLs.
       * Handles empty strings, whitespace, or already-prefixed strings gracefully.
       */
      function toPngDataUrl(rawBase64) {
        if (!rawBase64 || typeof rawBase64 !== 'string') return '';
        const trimmed = rawBase64.trim();
        if (trimmed === '') return '';
        return trimmed.startsWith('data:image/') ? trimmed : `${PNG_DATA_PREFIX}${trimmed}`;
      }

      function loadImageElement(src) {
        return new Promise((resolve, reject) => {
          if (!src) return resolve(null);
          const img = new Image();
          img.onload = () => resolve(img);
          img.onerror = () => resolve(null);
          img.src = src;
        });
      }

      function showToast(message, variant = 'info') {
        const toast = document.createElement('div');
        const styles = {
          info: 'bg-slate-900 text-white border-slate-700',
          success: 'bg-emerald-900 text-white border-emerald-700',
          error: 'bg-rose-900 text-white border-rose-700'
        };
        toast.className = `pointer-events-auto px-4 py-2.5 rounded-xl border text-xs font-medium shadow-lg transition-all duration-300 transform translate-y-2 opacity-0 ${styles[variant] || styles.info}`;
        toast.textContent = message;
        dom.toastContainer.appendChild(toast);

        requestAnimationFrame(() => toast.classList.remove('translate-y-2', 'opacity-0'));
        setTimeout(() => {
          toast.classList.add('opacity-0', 'translate-y-2');
          setTimeout(() => toast.remove(), 300);
        }, 3200);
      }

      function copyToClipboard(text, successMessage) {
        const textarea = document.createElement('textarea');
        textarea.value = text;
        textarea.style.position = 'fixed';
        textarea.style.opacity = '0';
        document.body.appendChild(textarea);
        textarea.select();
        try {
          document.execCommand('copy');
          showToast(successMessage, 'success');
        } catch (_) {
          showToast('Unable to copy to clipboard.', 'error');
        }
        document.body.removeChild(textarea);
      }

      function triggerDownload(dataUrl, filename) {
        if (!dataUrl) {
          showToast('No image data available to export.', 'error');
          return;
        }
        const link = document.createElement('a');
        link.href = dataUrl;
        link.download = filename;
        document.body.appendChild(link);
        link.click();
        document.body.removeChild(link);
        showToast(`Exported ${filename}`, 'success');
      }

      // =======================================================================
      // File Upload & Drag-and-Drop Handling
      // =======================================================================
      function handleFileSelected(file) {
        if (!file) return;
        const allowed = ['image/png', 'image/jpeg', 'image/jpg', 'image/webp', 'image/bmp'];
        if (!allowed.includes(file.type)) {
          showToast('Unsupported format. Please upload PNG, JPG, JPEG, WEBP, or BMP.', 'error');
          return;
        }

        if (state.localPreviewUrl) {
          URL.revokeObjectURL(state.localPreviewUrl);
        }

        const objectUrl = URL.createObjectURL(file);
        const probe = new Image();
        probe.onload = () => {
          state.file = file;
          state.localPreviewUrl = objectUrl;

          dom.localPreviewImg.src = objectUrl;
          dom.metaFileName.textContent = file.name;
          dom.metaDimensions.textContent = `${probe.naturalWidth} × ${probe.naturalHeight}`;
          dom.metaFileSize.textContent = formatBytes(file.size);

          dom.dropZone.classList.add('hidden');
          dom.previewContainer.classList.remove('hidden');
          dom.clearBtn.classList.remove('hidden');
          dom.analyzeBtn.disabled = false;
          dom.errorCard.classList.add('hidden');
        };
        probe.src = objectUrl;
      }

      function resetUploader() {
        if (state.isAnalyzing) return;
        if (state.localPreviewUrl) {
          URL.revokeObjectURL(state.localPreviewUrl);
        }
        state.file = null;
        state.localPreviewUrl = null;
        state.rawJson = null;

        dom.fileInput.value = '';
        dom.localPreviewImg.src = '';
        dom.previewContainer.classList.add('hidden');
        dom.clearBtn.classList.add('hidden');
        dom.dropZone.classList.remove('hidden');
        dom.analyzeBtn.disabled = true;
        dom.errorCard.classList.add('hidden');
        dom.resultsWorkspace.classList.add('hidden');
        dom.emptyResultsState.classList.remove('hidden');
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
          dom.dropZone.classList.add('border-indigoMed-600', 'bg-indigoMed-50/40');
        });
      });

      ['dragleave', 'drop'].forEach((evt) => {
        dom.dropZone.addEventListener(evt, (e) => {
          e.preventDefault();
          e.stopPropagation();
          dom.dropZone.classList.remove('border-indigoMed-600', 'bg-indigoMed-50/40');
        });
      });

      dom.dropZone.addEventListener('drop', (e) => {
        const f = e.dataTransfer?.files?.[0];
        if (f) handleFileSelected(f);
      });

      dom.clearBtn.addEventListener('click', resetUploader);

      // =======================================================================
      // Live Stopwatch & Cold-Start Telemetry
      // =======================================================================
      function startInferenceTelemetry() {
        state.isAnalyzing = true;
        state.startTime = performance.now();

        dom.analyzeBtn.disabled = true;
        dom.clearBtn.disabled = true;
        dom.analyzeBtnText.textContent = 'Analyzing Chest X-Ray...';
        dom.scanOverlay.classList.remove('hidden');
        dom.errorCard.classList.add('hidden');
        dom.coldStartProgressWrap.classList.remove('hidden');

        dom.telemetryIconWrap.className = 'w-8 h-8 rounded-xl bg-indigoMed-50 border border-indigoMed-200 text-indigoMed-700 flex items-center justify-center shrink-0 mt-0.5';
        dom.telemetryTitle.textContent = 'Executing POST /predict_xray...';

        state.timerInterval = setInterval(() => {
          const elapsed = (performance.now() - state.startTime) / 1000;
          const formatted = `${elapsed.toFixed(1)}s`;
          dom.liveTimerBadge.textContent = formatted;
          dom.overlayTimerText.textContent = `Elapsed: ${formatted}`;

          if (elapsed < 4.5) {
            const pct = Math.min(35, (elapsed / 4.5) * 35);
            dom.coldStartProgressBar.style.width = `${pct}%`;
            dom.coldStartStageText.textContent = 'Uploading radiograph & applying 256×256 CLAHE...';
          } else if (elapsed < 50) {
            const pct = Math.min(92, 35 + ((elapsed - 4.5) / 45.5) * 57);
            dom.coldStartProgressBar.style.width = `${pct}%`;
            dom.coldStartStageText.textContent = 'Hugging Face container waking up (typically 30–50s)...';
          } else {
            dom.coldStartProgressBar.style.width = '96%';
            dom.coldStartStageText.textContent = 'Encoding segmentation masks & JSON payload...';
          }
        }, 100);
      }

      function stopInferenceTelemetry(success, elapsedSec) {
        state.isAnalyzing = false;
        clearInterval(state.timerInterval);
        state.timerInterval = null;
        state.latencySec = elapsedSec;

        dom.analyzeBtn.disabled = false;
        dom.clearBtn.disabled = false;
        dom.analyzeBtnText.textContent = 'Run X-Ray Analysis';
        dom.scanOverlay.classList.add('hidden');
        dom.coldStartProgressWrap.classList.add('hidden');

        if (success) {
          dom.serverStatusDot.className = 'w-2 h-2 rounded-full bg-emerald-500';
          dom.telemetryIconWrap.className = 'w-8 h-8 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-700 flex items-center justify-center shrink-0 mt-0.5';
          dom.telemetryTitle.textContent = 'Inference Container Warm & Active';
          dom.telemetryDescription.innerHTML = `Completed in <span class="font-mono font-semibold text-slate-900">${elapsedSec.toFixed(2)}s</span>. Subsequent scans on this shared container will run in 2–4s.`;
        } else {
          dom.serverStatusDot.className = 'w-2 h-2 rounded-full bg-rose-500';
          dom.telemetryIconWrap.className = 'w-8 h-8 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 flex items-center justify-center shrink-0 mt-0.5';
          dom.telemetryTitle.textContent = 'Endpoint Connection Interrupted';
        }
      }

      // =======================================================================
      // Execute POST /predict_xray Request
      // =======================================================================
      async function runXrayAnalysis() {
        if (!state.file || state.isAnalyzing) return;
        startInferenceTelemetry();

        try {
          const formData = new FormData();
          formData.append('file', state.file, state.file.name);

          const response = await fetch(API_ENDPOINT, {
            method: 'POST',
            body: formData
          });

          const elapsedSec = (performance.now() - state.startTime) / 1000;

          if (!response.ok) {
            let detail = `HTTP ${response.status} ${response.statusText}`;
            try {
              const errJson = await response.json();
              if (errJson.detail) {
                detail += ` — ${typeof errJson.detail === 'string' ? errJson.detail : JSON.stringify(errJson.detail)}`;
              }
            } catch (_) {}
            const err = new Error(detail);
            err.status = response.status;
            throw err;
          }

          const data = await response.json();

          if (typeof data.diagnosis === 'undefined' || typeof data.original_b64 === 'undefined') {
            throw new Error('Unexpected response payload: missing required "diagnosis" or "original_b64" fields.');
          }

          stopInferenceTelemetry(true, elapsedSec);
          state.rawJson = data;

          await renderDiagnosticResults(data, elapsedSec);
          if (window.HMSBridge) {
            await window.HMSBridge.saveInferenceResult({
              ai_diagnosis: data.diagnosis || 'Unknown',
              ai_confidence: Number(data.confidence) || 0,
              metrics: {
                normal_probability: Number(data.normal_probability) || 0,
                covid19_probability: Number(data.covid19_probability) || 0,
                pneumothorax_probability: Number(data.pneumothorax_probability) || 0,
                latency_sec: elapsedSec
              },
              original_b64: toPngDataUrl(data.original_b64),
              overlay_b64: toPngDataUrl(data.overlay_base64) || toPngDataUrl(data.original_b64),
              masks: {
                mask_b64: toPngDataUrl(data.mask_b64),
                covid19_mask_b64: toPngDataUrl(data.covid19_mask_b64),
                pneumothorax_mask_b64: toPngDataUrl(data.pneumothorax_mask_b64)
              }
            });
          }
          showToast('Chest X-ray analysis completed successfully.', 'success');

        } catch (err) {
          const elapsedSec = (performance.now() - state.startTime) / 1000;
          stopInferenceTelemetry(false, elapsedSec);

          dom.errorCodeBadge.textContent = err.status ? `HTTP ${err.status}` : 'NETWORK / CORS';
          let msg = err.message || 'Network error while communicating with FastAPI server.';
          if (err.name === 'TypeError' && msg.includes('Failed to fetch')) {
            msg = 'Network or CORS error reaching Hugging Face Space. If the container is still booting from cold-start, wait 10–15 seconds and click Retry Request.';
          }
          dom.errorMessageText.textContent = msg;
          dom.errorCard.classList.remove('hidden');
          showToast('X-ray analysis failed. See error details.', 'error');
        }
      }

      dom.analyzeBtn.addEventListener('click', runXrayAnalysis);
      dom.retryBtn.addEventListener('click', runXrayAnalysis);

      // =======================================================================
      // Render Classification Verdict, Probabilities & 4-Tab Viewer
      // =======================================================================
      async function renderDiagnosticResults(data, elapsedSec) {
        dom.emptyResultsState.classList.add('hidden');
        dom.resultsWorkspace.classList.remove('hidden');

        // 1. Diagnosis Badge & Confidence
        const style = DIAGNOSIS_STYLES[data.diagnosis] || {
          label: data.diagnosis,
          note: 'Thoracic classification complete.',
          badge: 'bg-indigoMed-50 border-indigoMed-200 text-indigoMed-800',
          dot: 'bg-indigoMed-600'
        };

        dom.latencyBadge.textContent = `Latency: ${elapsedSec.toFixed(2)}s`;
        dom.diagnosisBadge.className = `inline-flex items-center gap-2 px-3.5 py-1.5 rounded-xl text-sm sm:text-base font-bold border ${style.badge}`;
        dom.diagnosisDot.className = `w-2.5 h-2.5 rounded-full ${style.dot}`;
        dom.diagnosisLabel.textContent = style.label;
        dom.diagnosisSubNote.textContent = style.note;

        const confVal = Number(data.confidence) || 0;
        dom.confidenceText.textContent = `${confVal.toFixed(2)}%`;

        // 2. 3-Class Horizontal Probability Breakdown Bars
        const normProb = Math.max(0, Math.min(100, Number(data.normal_probability) || 0));
        const covidProb = Math.max(0, Math.min(100, Number(data.covid19_probability) || 0));
        const ptxProb = Math.max(0, Math.min(100, Number(data.pneumothorax_probability) || 0));

        dom.probNormalText.textContent = `${normProb.toFixed(2)}%`;
        dom.probNormalBar.style.width = `${normProb}%`;

        dom.probCovidText.textContent = `${covidProb.toFixed(2)}%`;
        dom.probCovidBar.style.width = `${covidProb}%`;

        dom.probPtxText.textContent = `${ptxProb.toFixed(2)}%`;
        dom.probPtxBar.style.width = `${ptxProb}%`;

        // 3. Convert Raw Base64 PNGs to Data URLs
        const originalUrl = toPngDataUrl(data.original_b64);
        const overlayUrl = toPngDataUrl(data.overlay_base64);
        const combinedMaskUrl = toPngDataUrl(data.mask_b64);
        const covidMaskUrl = toPngDataUrl(data.covid19_mask_b64);
        const ptxMaskUrl = toPngDataUrl(data.pneumothorax_mask_b64);

        const hasOverlay = Boolean(overlayUrl);

        // Tab 1: Combined Overlay with graceful fallback to original_b64
        if (hasOverlay) {
          dom.overlayFallbackBanner.classList.add('hidden');
          dom.tab1OverlayImg.src = overlayUrl;
          dom.tab1Tag.textContent = 'overlay_base64 (256×256)';
          dom.downloadPrimaryLabel.textContent = 'Download Overlay PNG';
        } else {
          dom.overlayFallbackBanner.classList.remove('hidden');
          dom.tab1OverlayImg.src = originalUrl;
          dom.tab1Tag.textContent = 'original_b64 CLAHE (256×256)';
          dom.downloadPrimaryLabel.textContent = 'Download CLAHE PNG';
        }

        // Tab 2: CLAHE vs. Overlay Comparison
        dom.compareClaheImg.src = originalUrl;
        if (hasOverlay) {
          dom.compareOverlayImg.src = overlayUrl;
          dom.compareRightTitle.textContent = 'Color-Coded Lesion Overlay';
          dom.compareRightKey.textContent = 'overlay_base64';
        } else if (combinedMaskUrl) {
          dom.compareOverlayImg.src = combinedMaskUrl;
          dom.compareRightTitle.textContent = 'Combined Segmentation Mask';
          dom.compareRightKey.textContent = 'mask_b64';
        } else {
          dom.compareOverlayImg.src = originalUrl;
          dom.compareRightTitle.textContent = 'No Lesion Overlay (Normal)';
          dom.compareRightKey.textContent = 'original_b64';
        }

        // Tab 3: Preload images for HTML5 Canvas Interactive Layer Mixer
        const [baseImgObj, covidImgObj, ptxImgObj] = await Promise.all([
          loadImageElement(originalUrl),
          loadImageElement(covidMaskUrl),
          loadImageElement(ptxMaskUrl)
        ]);

        state.mixer.baseImg = baseImgObj;
        state.mixer.covidMaskImg = covidImgObj;
        state.mixer.ptxMaskImg = ptxImgObj;
        resetMixerControls();

        // Tab 4: All Masks 4-Card Grid
        dom.gridOriginalImg.src = originalUrl;
        dom.gridCombinedMaskImg.src = combinedMaskUrl || originalUrl;
        dom.gridCovidMaskImg.src = covidMaskUrl || originalUrl;
        dom.gridPtxMaskImg.src = ptxMaskUrl || originalUrl;

        // Render JSON Inspector
        renderJsonCode();
      }

      // =======================================================================
      // Tab 3: HTML5 Canvas Interactive Layer Mixer (Red = COVID-19, Cyan = PTX)
      // =======================================================================
      function createTintedMaskCanvas(maskImg, r, g, b, width, height) {
        const off = document.createElement('canvas');
        off.width = width;
        off.height = height;
        const ctx = off.getContext('2d');
        ctx.drawImage(maskImg, 0, 0, width, height);

        const imgData = ctx.getImageData(0, 0, width, height);
        const px = imgData.data;

        for (let i = 0; i < px.length; i += 4) {
          // Luminance determines mask activation intensity
          const lum = (px[i] + px[i + 1] + px[i + 2]) / 3;
          const alphaNorm = (lum / 255) * (px[i + 3] / 255);
          if (alphaNorm > 0.08) {
            px[i] = r;
            px[i + 1] = g;
            px[i + 2] = b;
            px[i + 3] = Math.round(alphaNorm * 255);
          } else {
            px[i + 3] = 0;
          }
        }

        ctx.putImageData(imgData, 0, 0);
        return off;
      }

      function redrawMixerCanvas() {
        const base = state.mixer.baseImg;
        if (!base) return;

        const canvas = dom.mixerCanvas;
        const ctx = canvas.getContext('2d');
        const w = base.naturalWidth || 256;
        const h = base.naturalHeight || 256;

        canvas.width = w;
        canvas.height = h;

        ctx.clearRect(0, 0, w, h);
        ctx.globalAlpha = 1.0;
        ctx.drawImage(base, 0, 0, w, h);

        // Layer 1: COVID-19 Mask in Crimson Red (#EF4444 -> 239, 68, 68)
        if (state.mixer.showCovid && state.mixer.covidMaskImg && state.mixer.covidOpacity > 0) {
          const redLayer = createTintedMaskCanvas(state.mixer.covidMaskImg, 239, 68, 68, w, h);
          ctx.save();
          ctx.globalAlpha = state.mixer.covidOpacity;
          ctx.drawImage(redLayer, 0, 0, w, h);
          ctx.restore();
        }

        // Layer 2: Pneumothorax Mask in Cyan (#06B6D4 -> 6, 182, 212)
        if (state.mixer.showPtx && state.mixer.ptxMaskImg && state.mixer.ptxOpacity > 0) {
          const cyanLayer = createTintedMaskCanvas(state.mixer.ptxMaskImg, 6, 182, 212, w, h);
          ctx.save();
          ctx.globalAlpha = state.mixer.ptxOpacity;
          ctx.drawImage(cyanLayer, 0, 0, w, h);
          ctx.restore();
        }
      }

      function resetMixerControls() {
        state.mixer.showCovid = true;
        state.mixer.showPtx = true;
        state.mixer.covidOpacity = 0.75;
        state.mixer.ptxOpacity = 0.75;

        dom.toggleCovidMask.checked = true;
        dom.sliderCovidMask.value = 75;
        dom.opacityCovidLabel.textContent = '75%';

        dom.togglePtxMask.checked = true;
        dom.sliderPtxMask.value = 75;
        dom.opacityPtxLabel.textContent = '75%';

        redrawMixerCanvas();
      }

      dom.toggleCovidMask.addEventListener('change', () => {
        state.mixer.showCovid = dom.toggleCovidMask.checked;
        dom.opacityCovidLabel.textContent = state.mixer.showCovid
          ? `${Math.round(state.mixer.covidOpacity * 100)}%`
          : 'OFF';
        redrawMixerCanvas();
      });

      dom.sliderCovidMask.addEventListener('input', () => {
        const val = Number(dom.sliderCovidMask.value);
        state.mixer.covidOpacity = val / 100;
        if (!dom.toggleCovidMask.checked && val > 0) {
          dom.toggleCovidMask.checked = true;
          state.mixer.showCovid = true;
        }
        dom.opacityCovidLabel.textContent = dom.toggleCovidMask.checked ? `${val}%` : 'OFF';
        redrawMixerCanvas();
      });

      dom.togglePtxMask.addEventListener('change', () => {
        state.mixer.showPtx = dom.togglePtxMask.checked;
        dom.opacityPtxLabel.textContent = state.mixer.showPtx
          ? `${Math.round(state.mixer.ptxOpacity * 100)}%`
          : 'OFF';
        redrawMixerCanvas();
      });

      dom.sliderPtxMask.addEventListener('input', () => {
        const val = Number(dom.sliderPtxMask.value);
        state.mixer.ptxOpacity = val / 100;
        if (!dom.togglePtxMask.checked && val > 0) {
          dom.togglePtxMask.checked = true;
          state.mixer.showPtx = true;
        }
        dom.opacityPtxLabel.textContent = dom.togglePtxMask.checked ? `${val}%` : 'OFF';
        redrawMixerCanvas();
      });

      dom.resetMixerBtn.addEventListener('click', resetMixerControls);

      dom.exportMixerCanvasBtn.addEventListener('click', () => {
        if (!state.rawJson) return;
        const baseName = state.file ? state.file.name.replace(/\.[^/.]+$/, '') : 'chest_xray';
        const dataUrl = dom.mixerCanvas.toDataURL('image/png');
        triggerDownload(dataUrl, `${baseName}_custom_composite.png`);
      });

      // =======================================================================
      // Tab 4: Syntax-Highlighted JSON & cURL Inspector
      // =======================================================================
      function formatJsonForDisplay(data, includeFullB64) {
        const out = {};
        for (const [k, v] of Object.entries(data)) {
          if (typeof v === 'string' && !includeFullB64 && v.length > 80) {
            out[k] = `${v.slice(0, 36)}...[truncated ${v.length} chars]`;
          } else {
            out[k] = v;
          }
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
            let cls = 'text-amber-300';
            if (/^"/.test(match)) {
              cls = /:$/.test(match) ? 'text-cyan-300 font-semibold' : 'text-emerald-300';
            } else if (/true|false/.test(match)) {
              cls = 'text-indigo-300 font-semibold';
            } else if (/null/.test(match)) {
              cls = 'text-rose-400';
            }
            return `<span class="${cls}">${match}</span>`;
          }
        );
      }

      function renderJsonCode() {
        if (!state.rawJson) return;
        const obj = formatJsonForDisplay(state.rawJson, state.showFullBase64);
        const pretty = JSON.stringify(obj, null, 2);
        dom.jsonCodePre.innerHTML = syntaxHighlightJson(pretty);
      }

      dom.toggleFullBase64Btn.addEventListener('click', () => {
        state.showFullBase64 = !state.showFullBase64;
        dom.toggleFullBase64Btn.textContent = state.showFullBase64
          ? 'Truncate Base64 Strings'
          : 'Show Full Base64 Strings';
        renderJsonCode();
      });

      dom.copyJsonBtn.addEventListener('click', () => {
        if (!state.rawJson) return;
        const obj = formatJsonForDisplay(state.rawJson, state.showFullBase64);
        copyToClipboard(JSON.stringify(obj, null, 2), 'JSON payload copied to clipboard.');
      });

      dom.copyCurlBtn.addEventListener('click', () => {
        const fname = state.file ? state.file.name : 'chest_xray.png';
        const curl = `curl -X POST "${API_ENDPOINT}" \\\n  -H "accept: application/json" \\\n  -H "Content-Type: multipart/form-data" \\\n  -F "file=@${fname}"`;
        copyToClipboard(curl, 'cURL command copied to clipboard.');
      });

      // =======================================================================
      // Download Buttons & Tab Navigation
      // =======================================================================
      dom.downloadPrimaryOverlayBtn.addEventListener('click', () => {
        if (!state.rawJson) return;
        const baseName = state.file ? state.file.name.replace(/\.[^/.]+$/, '') : 'chest_xray';
        const overlayUrl = toPngDataUrl(state.rawJson.overlay_base64);
        const originalUrl = toPngDataUrl(state.rawJson.original_b64);
        if (overlayUrl) {
          triggerDownload(overlayUrl, `${baseName}_${state.rawJson.diagnosis}_overlay.png`);
        } else {
          triggerDownload(originalUrl, `${baseName}_${state.rawJson.diagnosis}_clahe256.png`);
        }
      });

      dom.downloadClaheBtn.addEventListener('click', () => {
        if (!state.rawJson) return;
        const baseName = state.file ? state.file.name.replace(/\.[^/.]+$/, '') : 'chest_xray';
        triggerDownload(toPngDataUrl(state.rawJson.original_b64), `${baseName}_clahe_256x256.png`);
      });

      dom.downloadCompareRightBtn.addEventListener('click', () => {
        if (!state.rawJson) return;
        const baseName = state.file ? state.file.name.replace(/\.[^/.]+$/, '') : 'chest_xray';
        triggerDownload(dom.compareOverlayImg.src, `${baseName}_${state.rawJson.diagnosis}_overlay.png`);
      });

      document.querySelectorAll('.grid-export-btn').forEach((btn) => {
        btn.addEventListener('click', () => {
          if (!state.rawJson) return;
          const key = btn.dataset.exportKey;
          const dataUrl = toPngDataUrl(state.rawJson[key]);
          const baseName = state.file ? state.file.name.replace(/\.[^/.]+$/, '') : 'chest_xray';
          triggerDownload(dataUrl, `${baseName}_${key}.png`);
        });
      });

      document.querySelectorAll('.viewer-tab').forEach((tabBtn) => {
        tabBtn.addEventListener('click', () => {
          const target = tabBtn.dataset.tab;

          document.querySelectorAll('.viewer-tab').forEach((btn) => {
            btn.className = 'viewer-tab px-3.5 py-2.5 text-xs font-medium rounded-t-xl border-b-2 border-transparent text-slate-600 hover:text-slate-900 whitespace-nowrap transition-colors';
          });
          tabBtn.className = 'viewer-tab px-3.5 py-2.5 text-xs font-semibold rounded-t-xl border-b-2 border-indigoMed-800 text-indigoMed-900 bg-white whitespace-nowrap transition-colors';

          document.querySelectorAll('.viewer-panel').forEach((panel) => panel.classList.add('hidden'));
          const activePanel = document.getElementById(`tabPanel-${target}`);
          if (activePanel) activePanel.classList.remove('hidden');
        });
      });

      window.HMSWorkbench = {
        preloadFile: (file) => handleFileSelected(file)
      };
    })();
