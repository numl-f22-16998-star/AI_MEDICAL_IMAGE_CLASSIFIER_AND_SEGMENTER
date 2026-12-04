/**
 * HMS Workbench Integration Bridge (`ai_modules/hms_bridge.js`)
 *
 * Connects each converted standalone HTML workbench (`ovarian`, `retina`, `chest_xray`)
 * to the Hospital Management System without altering the workbench's model parsing,
 * Canvas compositing, or visualization behavior:
 * 1. Renders an HMS Context Bar (back to Admin/Doctor panel, quick module switcher,
 *    and appointment selector).
 * 2. Preloads the patient's uploaded appointment image into the workbench's existing
 *    file input handler when `?appointment_id=<id>` (or dropdown selection) is active.
 * 3. Automatically saves completed AI runs to `/ai/{module}/runs` linked to
 *    `patient_id` and `appointment_id`.
 * 4. Displays the mandatory medical disclaimer on AI-generated results and provides
 *    an inline Doctor Confirm / Amend sign-off card for assigned physicians.
 */
(function () {
  'use strict';

  const moduleName = window.HMS_MODULE_NAME || 'ovarian';
  const params = new URLSearchParams(window.location.search);
  let activeAppointmentId = params.get('appointment_id') ? Number(params.get('appointment_id')) : null;
  let currentUser = null;
  let appointmentsList = [];
  let lastSavedRun = null;

  function escapeHtml(str) {
    return String(str || '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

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
          <a id="hmsBackBtn" href="/" class="px-2.5 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-xs font-semibold text-white">
            &larr; Back to Panel
          </a>
          <span class="text-xs text-slate-400">|</span>
          <a href="/ai/ovarian${activeAppointmentId ? '?appointment_id=' + activeAppointmentId : ''}" class="px-2.5 py-1 rounded-lg text-xs font-semibold ${moduleName === 'ovarian' ? 'bg-tealmed-700 text-white' : 'bg-slate-800 text-slate-300 hover:bg-slate-700'}">Ovarian</a>
          <a href="/ai/retina${activeAppointmentId ? '?appointment_id=' + activeAppointmentId : ''}" class="px-2.5 py-1 rounded-lg text-xs font-semibold ${moduleName === 'retina' ? 'bg-cobalt-700 text-white' : 'bg-slate-800 text-slate-300 hover:bg-slate-700'}">RetinaAI</a>
          <a href="/ai/chest_xray${activeAppointmentId ? '?appointment_id=' + activeAppointmentId : ''}" class="px-2.5 py-1 rounded-lg text-xs font-semibold ${moduleName === 'chest_xray' ? 'bg-indigoMed-700 text-white' : 'bg-slate-800 text-slate-300 hover:bg-slate-700'}">Chest X-Ray</a>
        </div>

        <div class="flex items-center gap-2 flex-wrap">
          <label for="hmsApptSelect" class="text-xs font-semibold text-slate-300">Linked Case:</label>
          <select id="hmsApptSelect" class="px-2.5 py-1 rounded-lg bg-slate-800 border border-slate-700 text-xs text-white">
            <option value="">-- Ad-hoc Testing (Not Linked) --</option>
          </select>
          <span id="hmsSaveBadge" class="px-2.5 py-1 rounded-lg bg-slate-800 border border-slate-700 text-[11px] font-mono text-slate-300">
            Select case to auto-save runs
          </span>
        </div>
      </div>

      <div class="bg-amber-50 border-t border-b border-amber-200 text-amber-800">
        <div class="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-2 text-xs">
          <strong>Medical Disclaimer:</strong> AI-generated classification and segmentation results are assistive clinical decision-support outputs only and do not constitute a standalone diagnosis. All findings require licensed physician verification and sign-off before entering a patient report.
        </div>
      </div>

      <div id="hmsSignoffBar" class="hidden bg-white border-b border-slate-200 text-slate-900">
        <div class="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-3 flex flex-col md:flex-row md:items-center justify-between gap-3">
          <div>
            <div class="text-xs font-bold text-tealmed-800 uppercase tracking-wider">Doctor Clinical Sign-Off (Run #<span id="hmsRunIdLabel">—</span>)</div>
            <p class="text-xs text-slate-600">Confirm or amend the AI diagnosis before publishing to the patient report.</p>
          </div>
          <div class="flex flex-wrap items-center gap-2">
            <input id="hmsFinalDiagInput" type="text" placeholder="Final diagnosis"
                   class="px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs text-slate-900 bg-white" />
            <input id="hmsDoctorNotesInput" type="text" placeholder="Clinical notes (optional)"
                   class="px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs text-slate-900 bg-white" />
            <button id="hmsConfirmBtn" type="button" class="px-3 py-1.5 rounded-lg bg-emerald-700 hover:bg-emerald-800 text-white text-xs font-semibold">
              Confirm AI Finding
            </button>
            <button id="hmsAmendBtn" type="button" class="px-3 py-1.5 rounded-lg bg-cobalt-700 hover:bg-cobalt-800 text-white text-xs font-semibold">
              Amend &amp; Sign Off
            </button>
          </div>
        </div>
      </div>
    `;
    document.body.insertBefore(wrapper, document.body.firstChild);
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
      const backBtn = document.getElementById('hmsBackBtn');
      if (currentUser.role === 'admin') {
        backBtn.href = '/admin/';
        backBtn.innerHTML = '&larr; Admin Panel';
      } else if (currentUser.role === 'doctor') {
        backBtn.href = '/doctor/';
        backBtn.innerHTML = '&larr; Doctor Panel';
      }
    }

    const apptsRes = await fetch('/api/appointments/');
    if (apptsRes.ok) {
      appointmentsList = (await apptsRes.json()).appointments || [];
      const selectEl = document.getElementById('hmsApptSelect');
      appointmentsList.forEach((a) => {
        const opt = document.createElement('option');
        opt.value = String(a.id);
        opt.textContent = `#${a.id} — ${a.patient_name} (${a.module_type}, ${a.status})`;
        if (activeAppointmentId && a.id === activeAppointmentId) opt.selected = true;
        selectEl.appendChild(opt);
      });

      selectEl.addEventListener('change', async () => {
        activeAppointmentId = selectEl.value ? Number(selectEl.value) : null;
        document.getElementById('hmsSignoffBar').classList.add('hidden');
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

    // Wire doctor sign-off buttons
    async function submitSignoff(action) {
      if (!lastSavedRun) return;
      const diag = document.getElementById('hmsFinalDiagInput').value.trim();
      const notes = document.getElementById('hmsDoctorNotesInput').value.trim();
      const res = await fetch(`/ai/runs/${lastSavedRun.id}/signoff`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          action,
          final_diagnosis: diag || lastSavedRun.ai_diagnosis,
          doctor_notes: notes
        })
      });
      const data = await res.json();
      const badge = document.getElementById('hmsSaveBadge');
      if (!res.ok) {
        badge.textContent = data.detail || 'Sign-off failed';
        return;
      }
      badge.textContent = `Signed off (${data.run.signoff_status.toUpperCase()}) • Run #${data.run.id}`;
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

      // Show inline sign-off controls if current user is the assigned Doctor
      if (currentUser && currentUser.role === 'doctor') {
        document.getElementById('hmsRunIdLabel').textContent = String(lastSavedRun.id);
        document.getElementById('hmsFinalDiagInput').value = lastSavedRun.ai_diagnosis || '';
        document.getElementById('hmsSignoffBar').classList.remove('hidden');
      }
    }
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initHmsContext);
  } else {
    initHmsContext();
  }
})();
