(function () {
      'use strict';

      // =========================================================================
      // Configuration & Clinical Metadata
      // =========================================================================
      // HMS backend proxies to https://suleman87-drr-fastapi-backend.hf.space/predict
      const API_ENDPOINT = '/ai/retina/predict';
      const BASE64_PREFIX = 'data:image/png;base64,';

      // Semantic styling & clinical descriptions for all 6 possible ICDR diagnosis classes
      const DIAGNOSIS_CONFIG = {
        Healthy_No_DR: {
          label: 'Healthy — No Diabetic Retinopathy',
          note: 'Grade 0: No microaneurysms or retinal lesions detected.',
          badgeBg: 'bg-emerald-50 border-emerald-200 text-emerald-800',
          dotColor: 'bg-emerald-500',
          barColor: 'bg-emerald-600',
          stepRing: 'ring-2 ring-emerald-500 bg-emerald-50 border-emerald-300'
        },
        Mild: {
          label: 'Mild Non-Proliferative DR (NPDR)',
          note: 'Grade 1: Microaneurysms only present.',
          badgeBg: 'bg-sky-50 border-sky-200 text-sky-800',
          dotColor: 'bg-sky-500',
          barColor: 'bg-sky-600',
          stepRing: 'ring-2 ring-sky-500 bg-sky-50 border-sky-300'
        },
        Moderate: {
          label: 'Moderate Non-Proliferative DR (NPDR)',
          note: 'Grade 2: More than just microaneurysms, but less than Severe NPDR.',
          badgeBg: 'bg-amber-50 border-amber-200 text-amber-800',
          dotColor: 'bg-amber-500',
          barColor: 'bg-amber-500',
          stepRing: 'ring-2 ring-amber-500 bg-amber-50 border-amber-300'
        },
        Severe: {
          label: 'Severe Non-Proliferative DR (NPDR)',
          note: 'Grade 3: Extensive intraretinal hemorrhages, venous beading, or IRMA.',
          badgeBg: 'bg-orange-50 border-orange-200 text-orange-800',
          dotColor: 'bg-orange-500',
          barColor: 'bg-orange-600',
          stepRing: 'ring-2 ring-orange-500 bg-orange-50 border-orange-300'
        },
        Proliferative_DR: {
          label: 'Proliferative Diabetic Retinopathy (PDR)',
          note: 'Grade 4: Neovascularization and/or vitreous/preretinal hemorrhage.',
          badgeBg: 'bg-red-50 border-red-200 text-red-800',
          dotColor: 'bg-red-600',
          barColor: 'bg-red-600',
          stepRing: 'ring-2 ring-red-600 bg-red-50 border-red-300'
        },
        Ungradable: {
          label: 'Ungradable Retinal Scan',
          note: 'Insufficient image quality for reliable clinical DR grading.',
          badgeBg: 'bg-slate-100 border-slate-300 text-slate-800',
          dotColor: 'bg-slate-500',
          barColor: 'bg-slate-600',
          stepRing: ''
        }
      };

      // =========================================================================
      // Application State
      // =========================================================================
      const state = {
        selectedFile: null,
        localPreviewUrl: null,
        isAnalyzing: false,
        timerInterval: null,
        startTime: 0,
        lastLatencySec: null,
        activeTab: 'overlay',
        response: null, // Holds { diagnosis, confidence, original_b64, overlay_base64, mask_0..3 }
        truncatedJsonString: ''
      };

      // =========================================================================
      // DOM Element References
      // =========================================================================
      const dom = {
        fileInput: document.getElementById('fileInput'),
        dropZone: document.getElementById('dropZone'),
        previewContainer: document.getElementById('previewContainer'),
        localPreviewImg: document.getElementById('localPreviewImg'),
        fileNameLabel: document.getElementById('fileNameLabel'),
        fileSizeLabel: document.getElementById('fileSizeLabel'),
        clearBtn: document.getElementById('clearBtn'),
        analyzeBtn: document.getElementById('analyzeBtn'),
        analyzeBtnText: document.getElementById('analyzeBtnText'),
        scanOverlay: document.getElementById('scanOverlay'),
        overlayTimerText: document.getElementById('overlayTimerText'),
        
        // Telemetry & Error
        serverStatusDot: document.getElementById('serverStatusDot'),
        telemetryIconWrap: document.getElementById('telemetryIconWrap'),
        telemetryTitle: document.getElementById('telemetryTitle'),
        telemetryDescription: document.getElementById('telemetryDescription'),
        liveTimerBadge: document.getElementById('liveTimerBadge'),
        coldStartProgressWrap: document.getElementById('coldStartProgressWrap'),
        coldStartProgressBar: document.getElementById('coldStartProgressBar'),
        coldStartStageText: document.getElementById('coldStartStageText'),
        errorCard: document.getElementById('errorCard'),
        errorMessageText: document.getElementById('errorMessageText'),
        retryBtn: document.getElementById('retryBtn'),

        // Results Containers
        emptyResultsState: document.getElementById('emptyResultsState'),
        resultsWorkspace: document.getElementById('resultsWorkspace'),
        latencyPill: document.getElementById('latencyPill'),
        diagnosisBadge: document.getElementById('diagnosisBadge'),
        diagnosisDot: document.getElementById('diagnosisDot'),
        diagnosisHumanLabel: document.getElementById('diagnosisHumanLabel'),
        diagnosisRawCode: document.getElementById('diagnosisRawCode'),
        confidenceValueText: document.getElementById('confidenceValueText'),
        confidenceBar: document.getElementById('confidenceBar'),
        clinicalNoteText: document.getElementById('clinicalNoteText'),
        ungradableNotice: document.getElementById('ungradableNotice'),

        // Viewer Tabs & Images
        downloadActiveBtn: document.getElementById('downloadActiveBtn'),
        downloadActiveLabel: document.getElementById('downloadActiveLabel'),
        overlayAvailableWrap: document.getElementById('overlayAvailableWrap'),
        combinedOverlayImg: document.getElementById('combinedOverlayImg'),
        overlayEmptyFallback: document.getElementById('overlayEmptyFallback'),
        overlayFallbackMessage: document.getElementById('overlayFallbackMessage'),
        fallbackOriginalImg: document.getElementById('fallbackOriginalImg'),
        
        sbsOriginalImg: document.getElementById('sbsOriginalImg'),
        sbsOverlayImg: document.getElementById('sbsOverlayImg'),
        sbsRightTag: document.getElementById('sbsRightTag'),
        sbsEmptyBadge: document.getElementById('sbsEmptyBadge'),

        mixerBaseImg: document.getElementById('mixerBaseImg'),
        mixerLayer0: document.getElementById('mixerLayer0'),
        mixerLayer1: document.getElementById('mixerLayer1'),
        mixerLayer2: document.getElementById('mixerLayer2'),
        mixerLayer3: document.getElementById('mixerLayer3'),
        resetMixerBtn: document.getElementById('resetMixerBtn'),

        gridMask0: document.getElementById('gridMask0'),
        gridMask1: document.getElementById('gridMask1'),
        gridMask2: document.getElementById('gridMask2'),
        gridMask3: document.getElementById('gridMask3'),

        // JSON Inspector
        toggleJsonDrawerBtn: document.getElementById('toggleJsonDrawerBtn'),
        jsonChevron: document.getElementById('jsonChevron'),
        jsonDrawerContent: document.getElementById('jsonDrawerContent'),
        jsonCodeOutput: document.getElementById('jsonCodeOutput'),
        copyJsonBtn: document.getElementById('copyJsonBtn'),
        toastContainer: document.getElementById('toastContainer')
      };

      // =========================================================================
      // Utility Helpers
      // =========================================================================
      function formatBytes(bytes) {
        if (!bytes || bytes === 0) return '0 B';
        const k = 1024;
        const sizes = ['B', 'KB', 'MB', 'GB'];
        const i = Math.floor(Math.log(bytes) / Math.log(k));
        return parseFloat((bytes / Math.pow(k, i)).toFixed(1)) + ' ' + sizes[i];
      }

      function toDataUrl(rawBase64) {
        if (!rawBase64 || typeof rawBase64 !== 'string' || rawBase64.trim() === '') {
          return '';
        }
        return rawBase64.startsWith('data:image/') ? rawBase64 : `${BASE64_PREFIX}${rawBase64}`;
      }

      function showToast(message, type = 'info') {
        const toast = document.createElement('div');
        const colors = type === 'error'
          ? 'bg-red-900 text-white border-red-700'
          : type === 'success'
            ? 'bg-emerald-900 text-white border-emerald-700'
            : 'bg-slate-900 text-white border-slate-700';

        toast.className = `pointer-events-auto px-4 py-2.5 rounded-xl border text-xs font-medium shadow-lg transition-all duration-300 transform translate-y-2 opacity-0 ${colors}`;
        toast.textContent = message;
        dom.toastContainer.appendChild(toast);

        requestAnimationFrame(() => {
          toast.classList.remove('translate-y-2', 'opacity-0');
        });

        setTimeout(() => {
          toast.classList.add('opacity-0', 'translate-y-2');
          setTimeout(() => toast.remove(), 300);
        }, 3200);
      }

      function triggerPngDownload(dataUrl, filename) {
        if (!dataUrl) {
          showToast('No image data available to download.', 'error');
          return;
        }
        const link = document.createElement('a');
        link.href = dataUrl;
        link.download = filename;
        document.body.appendChild(link);
        link.click();
        document.body.removeChild(link);
        showToast(`Downloaded ${filename}`, 'success');
      }

      // =========================================================================
      // File Upload & Drag-and-Drop Handling
      // =========================================================================
      function handleFileSelection(file) {
        if (!file) return;

        const validTypes = ['image/png', 'image/jpeg', 'image/jpg', 'image/webp'];
        if (!validTypes.includes(file.type)) {
          showToast('Unsupported format. Please upload PNG, JPG, JPEG, or WEBP.', 'error');
          return;
        }

        if (state.localPreviewUrl) {
          URL.revokeObjectURL(state.localPreviewUrl);
        }

        state.selectedFile = file;
        state.localPreviewUrl = URL.createObjectURL(file);

        dom.localPreviewImg.src = state.localPreviewUrl;
        dom.fileNameLabel.textContent = file.name;
        dom.fileSizeLabel.textContent = formatBytes(file.size);

        dom.dropZone.classList.add('hidden');
        dom.previewContainer.classList.remove('hidden');
        dom.clearBtn.classList.remove('hidden');
        dom.analyzeBtn.disabled = false;
        dom.errorCard.classList.add('hidden');
      }

      function resetUploader() {
        if (state.isAnalyzing) return;
        if (state.localPreviewUrl) {
          URL.revokeObjectURL(state.localPreviewUrl);
        }
        state.selectedFile = null;
        state.localPreviewUrl = null;
        dom.fileInput.value = '';
        dom.localPreviewImg.src = '';

        dom.previewContainer.classList.add('hidden');
        dom.clearBtn.classList.add('hidden');
        dom.dropZone.classList.remove('hidden');
        dom.analyzeBtn.disabled = true;
        dom.errorCard.classList.add('hidden');
      }

      // Dropzone Events
      dom.dropZone.addEventListener('click', () => dom.fileInput.click());
      dom.dropZone.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          dom.fileInput.click();
        }
      });

      dom.fileInput.addEventListener('change', (e) => {
        if (e.target.files && e.target.files[0]) {
          handleFileSelection(e.target.files[0]);
        }
      });

      ['dragenter', 'dragover'].forEach((evtName) => {
        dom.dropZone.addEventListener(evtName, (e) => {
          e.preventDefault();
          e.stopPropagation();
          dom.dropZone.classList.add('border-cobalt-600', 'bg-cobalt-50/50');
        });
      });

      ['dragleave', 'drop'].forEach((evtName) => {
        dom.dropZone.addEventListener(evtName, (e) => {
          e.preventDefault();
          e.stopPropagation();
          dom.dropZone.classList.remove('border-cobalt-600', 'bg-cobalt-50/50');
        });
      });

      dom.dropZone.addEventListener('drop', (e) => {
        const files = e.dataTransfer?.files;
        if (files && files[0]) {
          handleFileSelection(files[0]);
        }
      });

      dom.clearBtn.addEventListener('click', resetUploader);

      // =========================================================================
      // Elapsed Timer & Cold-Start UX Telemetry
      // =========================================================================
      function startInferenceTelemetry() {
        state.isAnalyzing = true;
        state.startTime = performance.now();

        dom.analyzeBtn.disabled = true;
        dom.clearBtn.disabled = true;
        dom.analyzeBtnText.textContent = 'Running Inference...';
        dom.scanOverlay.classList.remove('hidden');
        dom.errorCard.classList.add('hidden');

        // Activate live telemetry indicators
        dom.liveTimerBadge.classList.remove('hidden');
        dom.coldStartProgressWrap.classList.remove('hidden');
        dom.telemetryIconWrap.className = 'w-8 h-8 rounded-lg bg-cobalt-50 border border-cobalt-200 text-cobalt-700 flex items-center justify-center shrink-0 mt-0.5';
        dom.telemetryTitle.textContent = 'Processing Retinal Scan on Hugging Face Space...';

        state.timerInterval = setInterval(() => {
          const elapsed = (performance.now() - state.startTime) / 1000;
          const formatted = `${elapsed.toFixed(1)}s`;
          dom.liveTimerBadge.textContent = formatted;
          dom.overlayTimerText.textContent = `Elapsed: ${formatted}`;

          // Adaptive progress bar & cold-start explanation
          if (elapsed < 4.5) {
            const pct = Math.min(35, (elapsed / 4.5) * 35);
            dom.coldStartProgressBar.style.width = `${pct}%`;
            dom.coldStartStageText.textContent = 'Uploading fundus scan & running neural inference...';
          } else if (elapsed < 50) {
            const pct = Math.min(92, 35 + ((elapsed - 4.5) / 45.5) * 57);
            dom.coldStartProgressBar.style.width = `${pct}%`;
            dom.coldStartStageText.textContent = 'Cold-start wake-up in progress (typically 30–50s on free tier)...';
          } else {
            dom.coldStartProgressBar.style.width = '95%';
            dom.coldStartStageText.textContent = 'Finalizing segmentation mask encoding...';
          }
        }, 100);
      }

      function stopInferenceTelemetry(success, elapsedSec) {
        state.isAnalyzing = false;
        clearInterval(state.timerInterval);
        state.timerInterval = null;

        dom.analyzeBtn.disabled = false;
        dom.clearBtn.disabled = false;
        dom.analyzeBtnText.textContent = 'Run DR Analysis';
        dom.scanOverlay.classList.add('hidden');
        dom.coldStartProgressWrap.classList.add('hidden');

        if (success) {
          state.lastLatencySec = elapsedSec;
          dom.serverStatusDot.className = 'w-2 h-2 rounded-full bg-emerald-500';
          dom.telemetryIconWrap.className = 'w-8 h-8 rounded-lg bg-emerald-50 border border-emerald-200 text-emerald-700 flex items-center justify-center shrink-0 mt-0.5';
          dom.telemetryTitle.textContent = 'Server Warm & Responsive';
          dom.telemetryDescription.innerHTML = `Last inference completed in <span class="font-mono font-semibold text-slate-800">${elapsedSec.toFixed(2)}s</span>. Subsequent scans will execute rapidly (2–4s).`;
        } else {
          dom.serverStatusDot.className = 'w-2 h-2 rounded-full bg-red-500';
          dom.telemetryIconWrap.className = 'w-8 h-8 rounded-lg bg-red-50 border border-red-200 text-red-700 flex items-center justify-center shrink-0 mt-0.5';
          dom.telemetryTitle.textContent = 'Endpoint Connection Interrupted';
        }
      }

      // =========================================================================
      // FastAPI POST /predict Request Execution
      // =========================================================================
      async function runDRAnalysis() {
        if (!state.selectedFile || state.isAnalyzing) return;

        startInferenceTelemetry();

        try {
          // Construct multipart/form-data with exact field name 'file'
          const formData = new FormData();
          formData.append('file', state.selectedFile, state.selectedFile.name);

          const response = await fetch(API_ENDPOINT, {
            method: 'POST',
            body: formData
          });

          const elapsedSec = (performance.now() - state.startTime) / 1000;

          if (!response.ok) {
            let detail = `HTTP ${response.status} (${response.statusText})`;
            try {
              const errJson = await response.json();
              if (errJson.detail) {
                detail += `: ${typeof errJson.detail === 'string' ? errJson.detail : JSON.stringify(errJson.detail)}`;
              }
            } catch (_) {
              // Fallback if response is not JSON
            }
            throw new Error(detail);
          }

          const data = await response.json();

          // Validate expected payload keys
          if (typeof data.diagnosis === 'undefined' || typeof data.original_b64 === 'undefined') {
            throw new Error('Malformed API response: missing required "diagnosis" or "original_b64" keys.');
          }

          stopInferenceTelemetry(true, elapsedSec);
          state.response = data;
          renderDiagnosticResults(data, elapsedSec);
          if (window.HMSBridge) {
            await window.HMSBridge.saveInferenceResult({
              ai_diagnosis: data.diagnosis || 'Ungradable',
              ai_confidence: Number(data.confidence) || 0,
              metrics: {
                icdr_grade: data.diagnosis,
                latency_sec: elapsedSec
              },
              original_b64: toDataUrl(data.original_b64),
              overlay_b64: toDataUrl(data.overlay_base64) || toDataUrl(data.original_b64),
              masks: {
                mask_0_hard_exudates: toDataUrl(data.mask_0),
                mask_1_hemorrhages: toDataUrl(data.mask_1),
                mask_2_microaneurysms: toDataUrl(data.mask_2),
                mask_3_soft_exudates: toDataUrl(data.mask_3)
              }
            });
          }
          showToast('Retinal analysis completed successfully.', 'success');

        } catch (err) {
          const elapsedSec = (performance.now() - state.startTime) / 1000;
          stopInferenceTelemetry(false, elapsedSec);

          let friendlyMsg = err.message || 'Unknown network error occurred.';
          if (err.name === 'TypeError' && friendlyMsg.includes('Failed to fetch')) {
            friendlyMsg = 'Network or CORS error while contacting Hugging Face Space. The container may still be initializing—please click Retry in a few seconds.';
          }

          dom.errorMessageText.textContent = friendlyMsg;
          dom.errorCard.classList.remove('hidden');
          showToast('DR analysis failed. See diagnostic details.', 'error');
        }
      }

      dom.analyzeBtn.addEventListener('click', runDRAnalysis);
      dom.retryBtn.addEventListener('click', runDRAnalysis);

      // =========================================================================
      // Render Classification & Multi-Layer Segmentation Results
      // =========================================================================
      function renderDiagnosticResults(data, elapsedSec) {
        dom.emptyResultsState.classList.add('hidden');
        dom.resultsWorkspace.classList.remove('hidden');

        // 1. Classification Verdict Card
        const diagKey = DIAGNOSIS_CONFIG[data.diagnosis] ? data.diagnosis : 'Ungradable';
        const cfg = DIAGNOSIS_CONFIG[diagKey];

        dom.latencyPill.textContent = `Inference: ${elapsedSec.toFixed(2)}s`;
        dom.diagnosisBadge.className = `inline-flex items-center gap-2 px-3.5 py-1.5 rounded-lg text-sm sm:text-base font-bold border ${cfg.badgeBg}`;
        dom.diagnosisDot.className = `w-2.5 h-2.5 rounded-full ${cfg.dotColor}`;
        dom.diagnosisHumanLabel.textContent = cfg.label;
        dom.diagnosisRawCode.textContent = data.diagnosis;
        dom.clinicalNoteText.textContent = cfg.note;

        // Confidence Bar & Percentage
        const confNum = Number(data.confidence) || 0;
        const clampedConf = Math.max(0, Math.min(100, confNum));
        dom.confidenceValueText.textContent = `${clampedConf.toFixed(1)}%`;
        dom.confidenceBar.className = `h-full rounded-full transition-all duration-500 ${cfg.barColor}`;
        dom.confidenceBar.style.width = `${clampedConf}%`;

        // Highlight active ICDR Grade Step (0–4)
        document.querySelectorAll('.icdr-step').forEach((stepEl) => {
          stepEl.className = 'icdr-step rounded-lg border border-slate-200 p-2 text-center transition-all bg-slate-50/60';
          if (stepEl.dataset.grade === data.diagnosis && cfg.stepRing) {
            stepEl.className = `icdr-step rounded-lg border p-2 text-center transition-all ${cfg.stepRing}`;
          }
        });

        // Show Ungradable alert if applicable
        if (data.diagnosis === 'Ungradable') {
          dom.ungradableNotice.classList.remove('hidden');
        } else {
          dom.ungradableNotice.classList.add('hidden');
        }

        // 2. Convert Raw Base64 PNGs to Data URLs
        const originalUrl = toDataUrl(data.original_b64);
        const overlayUrl = toDataUrl(data.overlay_base64);
        const mask0Url = toDataUrl(data.mask_0);
        const mask1Url = toDataUrl(data.mask_1);
        const mask2Url = toDataUrl(data.mask_2);
        const mask3Url = toDataUrl(data.mask_3);

        const hasOverlay = Boolean(overlayUrl);

        // Tab 1: Combined Overlay vs Fallback
        if (hasOverlay) {
          dom.overlayAvailableWrap.classList.remove('hidden');
          dom.overlayEmptyFallback.classList.add('hidden');
          dom.combinedOverlayImg.src = overlayUrl;
          dom.downloadActiveLabel.textContent = 'Download Overlay PNG';
        } else {
          dom.overlayAvailableWrap.classList.add('hidden');
          dom.overlayEmptyFallback.classList.remove('hidden');
          dom.fallbackOriginalImg.src = originalUrl;
          dom.downloadActiveLabel.textContent = 'Download 512×512 PNG';
          dom.overlayFallbackMessage.innerHTML = `
            <strong>No Pathological Lesion Overlay Generated:</strong> Because the scan was classified as 
            <span class="font-mono font-semibold">${data.diagnosis}</span>, the API returned an empty 
            <code class="font-mono">overlay_base64</code> string. Displaying the standardized 512×512 fundus image below.
          `;
        }

        // Tab 2: Side-by-Side Comparison
        dom.sbsOriginalImg.src = originalUrl;
        if (hasOverlay) {
          dom.sbsOverlayImg.src = overlayUrl;
          dom.sbsRightTag.textContent = 'overlay_base64';
          dom.sbsEmptyBadge.classList.add('hidden');
        } else {
          dom.sbsOverlayImg.src = originalUrl;
          dom.sbsRightTag.textContent = 'original_b64 (no lesions)';
          dom.sbsEmptyBadge.classList.remove('hidden');
        }

        // Tab 3: Interactive Layer Mixer
        dom.mixerBaseImg.src = originalUrl;
        dom.mixerLayer0.src = mask0Url;
        dom.mixerLayer1.src = mask1Url;
        dom.mixerLayer2.src = mask2Url;
        dom.mixerLayer3.src = mask3Url;
        resetMixerControls();

        // Tab 4: Individual Masks 2x2 Grid
        dom.gridMask0.src = mask0Url;
        dom.gridMask1.src = mask1Url;
        dom.gridMask2.src = mask2Url;
        dom.gridMask3.src = mask3Url;

        // 3. Populate Truncated Raw JSON Inspector
        const summarizeB64 = (str) => {
          if (!str) return '"" (empty)';
          return `"${str.slice(0, 32)}...[${str.length} chars]"`;
        };

        const sanitizedSummary = {
          diagnosis: data.diagnosis,
          confidence: data.confidence,
          inference_time_seconds: Number(elapsedSec.toFixed(2)),
          original_b64: summarizeB64(data.original_b64),
          overlay_base64: summarizeB64(data.overlay_base64),
          mask_0_hard_exudates: summarizeB64(data.mask_0),
          mask_1_hemorrhages: summarizeB64(data.mask_1),
          mask_2_microaneurysms: summarizeB64(data.mask_2),
          mask_3_soft_exudates: summarizeB64(data.mask_3)
        };

        state.truncatedJsonString = JSON.stringify(sanitizedSummary, null, 2);
        dom.jsonCodeOutput.textContent = state.truncatedJsonString;
      }

      // =========================================================================
      // Interactive Viewer Tabs, Layer Mixer & Downloads
      // =========================================================================
      document.querySelectorAll('.viewer-tab').forEach((tabBtn) => {
        tabBtn.addEventListener('click', () => {
          const targetTab = tabBtn.dataset.tab;
          state.activeTab = targetTab;

          // Update Tab Styles
          document.querySelectorAll('.viewer-tab').forEach((btn) => {
            btn.className = 'viewer-tab px-3.5 py-2.5 text-xs font-medium rounded-t-lg border-b-2 border-transparent text-slate-600 hover:text-slate-900 whitespace-nowrap transition-colors';
          });
          tabBtn.className = 'viewer-tab px-3.5 py-2.5 text-xs font-semibold rounded-t-lg border-b-2 border-cobalt-700 text-cobalt-800 bg-white whitespace-nowrap transition-colors';

          // Switch Panels
          document.querySelectorAll('.viewer-panel').forEach((panel) => panel.classList.add('hidden'));
          const activePanel = document.getElementById(`tabPanel-${targetTab}`);
          if (activePanel) activePanel.classList.remove('hidden');
        });
      });

      // Layer Mixer Toggles & Sliders
      function updateLayerVisibility(layerIdx) {
        const toggle = document.querySelector(`.mixer-toggle[data-layer="${layerIdx}"]`);
        const slider = document.querySelector(`.mixer-slider[data-layer="${layerIdx}"]`);
        const label = document.getElementById(`opacityLabel${layerIdx}`);
        const imgEl = document.getElementById(`mixerLayer${layerIdx}`);

        if (!toggle || !slider || !imgEl) return;

        const opacityPct = Number(slider.value);
        label.textContent = toggle.checked ? `${opacityPct}%` : 'OFF';
        imgEl.style.opacity = toggle.checked ? (opacityPct / 100).toString() : '0';
      }

      document.querySelectorAll('.mixer-toggle').forEach((chk) => {
        chk.addEventListener('change', () => updateLayerVisibility(chk.dataset.layer));
      });

      document.querySelectorAll('.mixer-slider').forEach((slider) => {
        slider.addEventListener('input', () => {
          const idx = slider.dataset.layer;
          const toggle = document.querySelector(`.mixer-toggle[data-layer="${idx}"]`);
          if (toggle && !toggle.checked && Number(slider.value) > 0) {
            toggle.checked = true;
          }
          updateLayerVisibility(idx);
        });
      });

      function resetMixerControls() {
        [0, 1, 2, 3].forEach((idx) => {
          const toggle = document.querySelector(`.mixer-toggle[data-layer="${idx}"]`);
          const slider = document.querySelector(`.mixer-slider[data-layer="${idx}"]`);
          if (toggle) toggle.checked = true;
          if (slider) slider.value = 85;
          updateLayerVisibility(idx);
        });
      }

      dom.resetMixerBtn.addEventListener('click', resetMixerControls);

      // Download Active View Image
      dom.downloadActiveBtn.addEventListener('click', () => {
        if (!state.response) return;
        const baseName = state.selectedFile
          ? state.selectedFile.name.replace(/\.[^/.]+$/, '')
          : 'retinal_scan';

        const overlayUrl = toDataUrl(state.response.overlay_base64);
        const originalUrl = toDataUrl(state.response.original_b64);

        if (overlayUrl) {
          triggerPngDownload(overlayUrl, `${baseName}_${state.response.diagnosis}_overlay.png`);
        } else {
          triggerPngDownload(originalUrl, `${baseName}_${state.response.diagnosis}_512x512.png`);
        }
      });

      // Download Individual Masks from 2x2 Grid
      document.querySelectorAll('.mask-dl-btn').forEach((btn) => {
        btn.addEventListener('click', () => {
          if (!state.response) return;
          const maskKey = btn.dataset.maskDownload; // mask_0, mask_1, mask_2, mask_3
          const maskUrl = toDataUrl(state.response[maskKey]);
          const baseName = state.selectedFile
            ? state.selectedFile.name.replace(/\.[^/.]+$/, '')
            : 'retinal_scan';
          triggerPngDownload(maskUrl, `${baseName}_${maskKey}.png`);
        });
      });

      // Raw JSON Inspector Drawer Toggle & Copy
      dom.toggleJsonDrawerBtn.addEventListener('click', () => {
        const isHidden = dom.jsonDrawerContent.classList.contains('hidden');
        dom.jsonDrawerContent.classList.toggle('hidden');
        dom.jsonChevron.style.transform = isHidden ? 'rotate(180deg)' : 'rotate(0deg)';
      });

      dom.copyJsonBtn.addEventListener('click', () => {
        if (!state.truncatedJsonString) return;
        const textarea = document.createElement('textarea');
        textarea.value = state.truncatedJsonString;
        textarea.style.position = 'fixed';
        textarea.style.opacity = '0';
        document.body.appendChild(textarea);
        textarea.select();
        try {
          document.execCommand('copy');
          showToast('JSON diagnostic summary copied to clipboard.', 'success');
        } catch (err) {
          showToast('Failed to copy JSON to clipboard.', 'error');
        }
        document.body.removeChild(textarea);
      });

      window.HMSWorkbench = {
        preloadFile: (file) => handleFileSelection(file)
      };
    })();
