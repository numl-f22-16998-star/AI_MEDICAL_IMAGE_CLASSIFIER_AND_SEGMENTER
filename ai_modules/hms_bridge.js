/**
 * HMS Workbench Integration Bridge (`ai_modules/hms_bridge.js`)
 *
 * Shared across all 3 Doctor diagnostic workbenches (`ovarian`, `retina`, `chest_xray`):
 * 1. Top clinical case bar: Back to Doctor Panel, quick module switch, and assigned case selector.
 * 2. Preloads the patient's uploaded appointment scan via `window.HMSWorkbench.preloadFile`.
 * 3. Auto-saves AI inference outputs (`POST /ai/{module}/runs`) while keeping AI probability bars,
 *    confidence scores, latency, and segmentation overlays visible in the workbench for the Doctor.
 * 4. Renders a spacious, structured "Clinical Report & Physician Sign-Off" card below the
 *    diagnostic workspace so the Doctor can record official medical fields before publishing.
 */
(function () {
  'use strict';

  const moduleName = window.HMS_MODULE_NAME || 'ovarian';
  const params = new URLSearchParams(window.location.search);
  let activeAppointmentId = params.get('appointment_id') ? Number(params.get('appointment_id')) : null;
  let currentUser = null;
  let appointmentsList = [];
  let lastSavedRun = null;

  const DEPT_LABELS = {
    ovarian: 'Ovarian Tumor',
    ovarian_tumor: 'Ovarian Tumor',
    retina: 'Diabetic Retinopathy',
    diabetic_retinopathy: 'Diabetic Retinopathy',
    chest_xray: 'Chest X-Ray'
  };

  function dataUrlToFile(dataUrl, filename) {
    const parts = dataUrl.split(',');
    const mimeMatch = parts[0].match(/:(.*?);/);
    const mime = mimeMatch ? mimeMatch[1] : 'image/png';
    const bstr = atob(parts[1]);
    let n = bstr.length;
    const u8 = new Uint8Array(n);
    while (n--) u8[n] = bstr.charCodeAt(n);
    return new File([u8], filename || 'patient_scan.png', { type: mime });
  }

  function injectHmsBanner() {
    const wrapper = document.createElement('div');
    wrapper.id = 'hmsBridgeBanner';
    wrapper.className = 'bg-slate-900 text-white border-b border-slate-800';
    wrapper.innerHTML = `
      <div class="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-2.5 flex flex-col lg:flex-row lg:items-center justify-between gap-3">
        <div class="flex items-center gap-2 flex-wrap">
          <a id="hmsBackBtn" href="/doctor/" class="px-2.5 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-xs font-semibold text-white">
            &larr; Doctor Panel
          </a>
          <span class="text-xs text-slate-400">|</span>
          <a href="/ai/ovarian${activeAppointmentId ? '?appointment_id=' + activeAppointmentId : ''}" class="px-2.5 py-1 rounded-lg text-xs font-semibold ${moduleName === 'ovarian' ? 'bg-tealmed-700 text-white' : 'bg-slate-800 text-slate-300 hover:bg-slate-700'}">Ovarian Tumor</a>
          <a href="/ai/retina${activeAppointmentId ? '?appointment_id=' + activeAppointmentId : ''}" class="px-2.5 py-1 rounded-lg text-xs font-semibold ${moduleName === 'retina' ? 'bg-cobalt-700 text-white' : 'bg-slate-800 text-slate-300 hover:bg-slate-700'}">Diabetic Retinopathy</a>
          <a href="/ai/chest_xray${activeAppointmentId ? '?appointment_id=' + activeAppointmentId : ''}" class="px-2.5 py-1 rounded-lg text-xs font-semibold ${moduleName === 'chest_xray' ? 'bg-indigoMed-700 text-white' : 'bg-slate-800 text-slate-300 hover:bg-slate-700'}">Chest X-Ray</a>
        </div>

        <div class="flex items-center gap-2 flex-wrap">
          <label for="hmsApptSelect" class="text-xs font-semibold text-slate-300">Assigned Case:</label>
          <select id="hmsApptSelect" class="px-2.5 py-1 rounded-lg bg-slate-800 border border-slate-700 text-xs text-white">
            <option value="">-- Ad-hoc Testing (Not Linked) --</option>
          </select>
          <span id="hmsSaveBadge" class="px-2.5 py-1 rounded-lg bg-slate-800 border border-slate-700 text-[11px] font-mono text-slate-300">
            Select case to auto-save runs
          </span>
          <a id="hmsJumpSignoffBtn" href="#hmsSignoffCard" class="hidden px-2.5 py-1 rounded-lg bg-emerald-700 hover:bg-emerald-800 text-white text-xs font-semibold">
            Clinical Sign-Off &darr;
          </a>
        </div>
      </div>

      <div class="bg-amber-50 border-t border-b border-amber-200 text-amber-800">
        <div class="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-2 text-xs">
          <strong>Clinical Decision-Support Notice:</strong> AI probability bars, confidence scores, and segmentation overlays shown in this workbench are assistive tools for the attending physician only. The patient report renders only the physician-authored diagnosis, clinical findings, remarks, and follow-up plan published below.
        </div>
      </div>
    `;
    document.body.insertBefore(wrapper, document.body.firstChild);

    // Structured Clinical Report & Physician Sign-Off Card placed cleanly inside main flow (above footer)
    const signoffSection = document.createElement('section');
    signoffSection.id = 'hmsSignoffCard';
    signoffSection.className = 'hidden max-w-7xl w-full mx-auto px-4 sm:px-6 lg:px-8 pb-6';
    signoffSection.innerHTML = `
      <div class="bg-white rounded-2xl border border-slate-200 shadow-xs overflow-hidden">
        <div class="px-6 py-4 bg-slate-50 border-b border-slate-200 flex flex-col sm:flex-row sm:items-center justify-between gap-2">
          <div>
            <div class="flex items-center gap-2">
              <span class="px-2 py-0.5 rounded-md bg-tealmed-50 text-tealmed-800 border border-tealmed-200 text-[11px] font-mono font-semibold">
                PHYSICIAN SIGN-OFF
              </span>
              <span class="text-xs font-mono text-slate-500">AI Run #<span id="hmsRunIdLabel">—</span> • Case #<span id="hmsCaseIdLabel">—</span></span>
            </div>
            <h2 class="text-base font-bold text-slate-900 mt-1">Clinical Report &amp; Physician Sign-Off</h2>
            <p class="text-xs text-slate-500 mt-0.5">
              Complete the official medical interpretation below. AI confidence, latency, and raw model probabilities remain visible only to clinicians and are excluded from the patient's published report.
            </p>
          </div>
          <div class="text-xs text-slate-600 sm:text-right">
            <div>Attending Doctor: <strong id="hmsSignoffDocName" class="text-slate-900">—</strong></div>
            <div>Department: <span id="hmsSignoffDept" class="font-mono">${DEPT_LABELS[moduleName] || moduleName}</span></div>
          </div>
        </div>

        <div class="p-6 space-y-5">
          <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div>
              <label for="hmsDiagCategorySelect" class="block text-xs font-bold text-slate-800 mb-1.5">
                1A. Clinical Impression Category *
              </label>
              <select id="hmsDiagCategorySelect" class="w-full px-3 py-2.5 rounded-xl border border-slate-300 bg-white text-sm text-slate-900">
                <option value="Normal">Normal / No Acute Findings</option>
                <option value="Abnormal — Specific Condition" selected>Abnormal — Specific Condition</option>
                <option value="Further Investigation Required">Further Investigation Required</option>
              </select>
            </div>

            <div>
              <label for="hmsFinalDiagInput" class="block text-xs font-bold text-slate-800 mb-1.5">
                1B. Final Clinical Diagnosis / Impression *
              </label>
              <input id="hmsFinalDiagInput" type="text" required
                     placeholder="e.g., Moderate Non-Proliferative Diabetic Retinopathy"
                     class="w-full px-3 py-2.5 rounded-xl border border-slate-300 bg-white text-sm text-slate-900" />
            </div>
          </div>

          <div>
            <label for="hmsClinicalFindingsInput" class="block text-xs font-bold text-slate-800 mb-1.5">
              2. Clinical Findings &amp; Observations *
            </label>
            <textarea id="hmsClinicalFindingsInput" rows="4"
                      placeholder="Document detailed radiological/ophthalmic/ultrasound observations, anatomical involvement, lesion characteristics, and scan quality..."
                      class="w-full px-3 py-2.5 rounded-xl border border-slate-300 bg-white text-sm text-slate-900 leading-relaxed"></textarea>
          </div>

          <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div>
              <label for="hmsDoctorRemarksInput" class="block text-xs font-bold text-slate-800 mb-1.5">
                3. Doctor's Remarks &amp; Clinical Advice
              </label>
              <textarea id="hmsDoctorRemarksInput" rows="3"
                        placeholder="Treatment recommendations, patient precautions, medication guidance, or warning signs..."
                        class="w-full px-3 py-2.5 rounded-xl border border-slate-300 bg-white text-sm text-slate-900 leading-relaxed"></textarea>
            </div>

            <div>
              <label for="hmsFollowupInput" class="block text-xs font-bold text-slate-800 mb-1.5">
                4. Recommended Follow-Up / Next Steps
              </label>
              <textarea id="hmsFollowupInput" rows="3"
                        placeholder="e.g., Follow-up visit in 4 weeks; refer to specialist; order HbA1c / biopsy / repeat CT..."
                        class="w-full px-3 py-2.5 rounded-xl border border-slate-300 bg-white text-sm text-slate-900 leading-relaxed"></textarea>
            </div>
          </div>

          <div id="hmsSignoffStatusBox" class="hidden p-3.5 rounded-xl border text-xs"></div>

          <div class="pt-3 border-t border-slate-100 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <p class="text-[11px] text-slate-500">
              Publishing saves your structured clinical fields, name, department, and timestamp to the patient's official medical report.
            </p>
            <div class="flex flex-wrap items-center gap-2.5">
              <button id="hmsConfirmBtn" type="button"
                      class="px-4 py-2.5 rounded-xl bg-emerald-700 hover:bg-emerald-800 text-white text-xs font-semibold shadow-xs">
                Confirm &amp; Publish Medical Report
              </button>
              <button id="hmsAmendBtn" type="button"
                      class="px-4 py-2.5 rounded-xl bg-cobalt-700 hover:bg-cobalt-800 text-white text-xs font-semibold shadow-xs">
                Amend &amp; Publish Medical Report
              </button>
            </div>
          </div>
        </div>
      </div>
    `;

    const footer = document.querySelector('footer');
    if (footer && footer.parentNode) {
      footer.parentNode.insertBefore(signoffSection, footer);
    } else {
      document.body.appendChild(signoffSection);
    }
  }

  async function preloadAppointmentScan(apptId) {
    if (!apptId) return;
    const badge = document.getElementById('hmsSaveBadge');
    badge.textContent = `Loading Case #${apptId}...`;
    const res = await fetch(`/api/appointments/${apptId}?include_image=true`);
    if (!res.ok) {
      badge.textContent = `Case #${apptId} unavailable`;
      return;
    }
    const { appointment } = await res.json();
    badge.textContent = `Linked: #${appointment.id} (${appointment.patient_name})`;

    if (appointment.image_data_b64 && window.HMSWorkbench && typeof window.HMSWorkbench.preloadFile === 'function') {
      const file = dataUrlToFile(appointment.image_data_b64, appointment.image_filename || `${moduleName}_${appointment.id}.png`);
      window.HMSWorkbench.preloadFile(file);
    }
  }

  async function initHmsContext() {
    injectHmsBanner();

    const meRes = await fetch('/api/auth/me');
    if (meRes.ok) {
      currentUser = (await meRes.json()).user;
      const docNameEl = document.getElementById('hmsSignoffDocName');
      if (docNameEl) docNameEl.textContent = currentUser.full_name || 'Attending Physician';
    }

    const apptsRes = await fetch('/api/appointments/');
    if (apptsRes.ok) {
      appointmentsList = (await apptsRes.json()).appointments || [];
      const selectEl = document.getElementById('hmsApptSelect');
      appointmentsList
        .filter((a) => !moduleName || a.module_type === moduleName || a.id === activeAppointmentId)
        .forEach((a) => {
          const opt = document.createElement('option');
          opt.value = String(a.id);
          opt.textContent = `#${a.id} — ${a.patient_name} (${DEPT_LABELS[a.department] || a.department || a.module_type}, ${a.status})`;
          if (activeAppointmentId && a.id === activeAppointmentId) opt.selected = true;
          selectEl.appendChild(opt);
        });

      selectEl.addEventListener('change', async () => {
        activeAppointmentId = selectEl.value ? Number(selectEl.value) : null;
        document.getElementById('hmsSignoffCard').classList.add('hidden');
        document.getElementById('hmsJumpSignoffBtn').classList.add('hidden');
        if (activeAppointmentId) {
          await preloadAppointmentScan(activeAppointmentId);
        } else {
          document.getElementById('hmsSaveBadge').textContent = 'Ad-hoc mode (not saved to case)';
        }
      });
    }

    if (activeAppointmentId) {
      await preloadAppointmentScan(activeAppointmentId);
    }

    const catSelect = document.getElementById('hmsDiagCategorySelect');
    const diagInput = document.getElementById('hmsFinalDiagInput');
    catSelect.addEventListener('change', () => {
      if (catSelect.value === 'Normal' && !diagInput.value.trim()) {
        diagInput.value = 'Normal — No Acute Pathological Findings';
      } else if (catSelect.value === 'Further Investigation Required' && !diagInput.value.trim()) {
        diagInput.value = 'Indeterminate — Further Clinical Investigation Required';
      }
    });

    async function submitSignoff(action) {
      if (!lastSavedRun) return;
      const statusBox = document.getElementById('hmsSignoffStatusBox');
      const diagCategory = catSelect.value;
      const finalDiag = diagInput.value.trim();
      const clinicalFindings = document.getElementById('hmsClinicalFindingsInput').value.trim();
      const doctorRemarks = document.getElementById('hmsDoctorRemarksInput').value.trim();
      const recommendedFollowup = document.getElementById('hmsFollowupInput').value.trim();

      if (!finalDiag) {
        statusBox.className = 'p-3.5 rounded-xl border text-xs bg-rose-50 border-rose-200 text-rose-800';
        statusBox.textContent = 'Please enter the Final Clinical Diagnosis / Impression before publishing.';
        return;
      }
      if (!clinicalFindings) {
        statusBox.className = 'p-3.5 rounded-xl border text-xs bg-rose-50 border-rose-200 text-rose-800';
        statusBox.textContent = 'Please document Clinical Findings & Observations before publishing.';
        return;
      }

      const res = await fetch(`/ai/runs/${lastSavedRun.id}/signoff`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          action,
          diagnosis_category: diagCategory,
          final_diagnosis: finalDiag,
          clinical_findings: clinicalFindings,
          doctor_notes: doctorRemarks,
          recommended_followup: recommendedFollowup
        })
      });
      const data = await res.json();
      const badge = document.getElementById('hmsSaveBadge');
      if (!res.ok) {
        statusBox.className = 'p-3.5 rounded-xl border text-xs bg-rose-50 border-rose-200 text-rose-800';
        statusBox.textContent = data.detail || 'Sign-off failed.';
        badge.textContent = 'Sign-off failed';
        return;
      }

      badge.textContent = `Published (${data.run.signoff_status.toUpperCase()}) • ${data.report_code}`;
      statusBox.className = 'p-3.5 rounded-xl border text-xs bg-emerald-50 border-emerald-200 text-emerald-900 flex flex-col sm:flex-row sm:items-center justify-between gap-2';
      statusBox.innerHTML = `
        <div>
          <strong>Medical Report Published (${data.report_code})</strong> — Signed by ${data.signing_doctor_name} (${DEPT_LABELS[data.department] || data.department}) at ${data.signed_off_at}.
        </div>
        <div class="flex items-center gap-2 shrink-0">
          <a href="/reports/appointment/${activeAppointmentId}" target="_blank" class="px-3 py-1.5 rounded-lg bg-cobalt-700 text-white font-semibold">View Patient Report</a>
          <a href="/reports/appointment/${activeAppointmentId}/download" class="px-3 py-1.5 rounded-lg bg-white border border-emerald-300 text-emerald-800 font-semibold">Download PDF</a>
        </div>
      `;
    }

    document.getElementById('hmsConfirmBtn').addEventListener('click', () => submitSignoff('confirm'));
    document.getElementById('hmsAmendBtn').addEventListener('click', () => submitSignoff('amend'));
  }

  // Called by each workbench JS right after rendering its inference output
  window.HMSBridge = {
    async saveInferenceResult(normalizedPayload) {
      if (!activeAppointmentId) {
        document.getElementById('hmsSaveBadge').textContent = 'Inference done (select a case to save)';
        return;
      }

      const badge = document.getElementById('hmsSaveBadge');
      badge.textContent = 'Saving run to patient case...';

      const res = await fetch(`/ai/${moduleName}/runs`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          appointment_id: activeAppointmentId,
          ...normalizedPayload
        })
      });

      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        badge.textContent = err.detail || 'Failed to save run';
        return;
      }

      const data = await res.json();
      lastSavedRun = data.run;
      badge.textContent = `Saved Run #${lastSavedRun.id} -> Case #${activeAppointmentId}`;

      if (currentUser && currentUser.role === 'doctor') {
        document.getElementById('hmsRunIdLabel').textContent = String(lastSavedRun.id);
        document.getElementById('hmsCaseIdLabel').textContent = String(activeAppointmentId);
        document.getElementById('hmsSignoffDept').textContent = DEPT_LABELS[lastSavedRun.department] || DEPT_LABELS[moduleName] || moduleName;
        document.getElementById('hmsFinalDiagInput').value = lastSavedRun.ai_diagnosis || '';
        const lowerDiag = (lastSavedRun.ai_diagnosis || '').toLowerCase();
        document.getElementById('hmsDiagCategorySelect').value =
          (lowerDiag.includes('normal') || lowerDiag.includes('healthy') || lowerDiag.includes('benign'))
            ? 'Normal'
            : (lowerDiag.includes('ungradable') ? 'Further Investigation Required' : 'Abnormal — Specific Condition');
        document.getElementById('hmsSignoffStatusBox').classList.add('hidden');
        document.getElementById('hmsSignoffCard').classList.remove('hidden');
        document.getElementById('hmsJumpSignoffBtn').classList.remove('hidden');
      }
    }
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initHmsContext);
  } else {
    initHmsContext();
  }
})();
