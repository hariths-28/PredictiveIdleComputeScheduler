/** What the buttons do. Each returns an optional message for the user. */

import { download, post } from "./api.js";
import { setFilter } from "./pages/jobs.js";

async function submit(form) {
  const job = await post("/jobs", form);
  location.hash = `#/jobs/${job.job_id}`;
}

function formOf(name, value) {
  const form = new FormData();
  form.append(name, value);
  return form;
}

export const actions = {
  runPreset: ({ id }) => submit(formOf("preset", id)),
  uploadJob: (_, input, event) => {
    const file = event.dataTransfer?.files[0] ?? input.files[0];
    return file && submit(formOf("bundle", file));
  },
  cancelJob: ({ id }) => post(`/jobs/${id}/cancel`).then(() => null),
  pauseJob: ({ id }) => post(`/jobs/${id}/pause`).then(() => "Pause sent to the laptop"),
  resumeJob: ({ id }) => post(`/jobs/${id}/resume`).then(() => "Resume sent to the laptop"),
  downloadResult: ({ id }) => download(`/jobs/${id}/result`, `result_${id}.zip`),
  drainNode: ({ id }) => post(`/nodes/${id}/drain`).then(() => null),
  undrainNode: ({ id }) => post(`/nodes/${id}/undrain`).then(() => null),
  ownerReturns: ({ id }) => post(`/dev/nodes/${id}/simulate-activity`, { active: true }).then(() => null),
  ownerLeaves: ({ id }) => post(`/dev/nodes/${id}/simulate-activity`, { active: false }).then(() => null),
  cancelStudy: ({ id }) => post(`/hpo/studies/${id}/cancel`).then(() => null),
  filterJobs: ({ id }, select) => setFilter(id, select.value),
  setPolicy: async (_, select) => `Policy is now ${(await post("/admin/policy", { policy: select.value })).policy}`,
  setRuntime: async (_, form) => {
    const values = Object.fromEntries(new FormData(form));
    await post("/admin/runtime", {
      migrate_after_sec: Number(values.migrate_after_sec),
      resume_after_idle_sec: Number(values.resume_after_idle_sec),
    });
    return "Waiting times saved. They last until the coordinator restarts.";
  },
};
