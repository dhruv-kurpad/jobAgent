// Service worker: the only piece of the extension that talks to the JobAgent
// API. Content scripts message this worker rather than calling fetch()
// themselves — host_permissions declared in manifest.json grant this worker
// cross-origin access without hitting page-level CORS restrictions, which a
// content script's own fetch would be subject to.

const DEFAULT_API_BASE_URL = "http://localhost:8000";

async function getConfig() {
  const { apiBaseUrl, apiKey } = await chrome.storage.local.get(["apiBaseUrl", "apiKey"]);
  return { apiBaseUrl: apiBaseUrl || DEFAULT_API_BASE_URL, apiKey: apiKey || "" };
}

async function apiFetch(path, method, body) {
  const { apiBaseUrl, apiKey } = await getConfig();
  const response = await fetch(`${apiBaseUrl}/api/v1${path}`, {
    method,
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${apiKey}`,
    },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.detail || `Request failed: ${response.status}`);
  }
  return data;
}

// chrome.tabs.captureVisibleTab is only available to extension pages (not
// content scripts), and only within a recent user-gesture window — which the
// autofill button click preserves through this message dispatch.
async function captureScreenshot(windowId) {
  try {
    const dataUrl = await chrome.tabs.captureVisibleTab(windowId, { format: "png" });
    return dataUrl.split(",")[1]; // strip the "data:image/png;base64," prefix
  } catch (err) {
    // Best-effort — a failed capture shouldn't block reporting the outcome.
    return null;
  }
}

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  (async () => {
    try {
      switch (message.type) {
        case "resolveJob": {
          const data = await apiFetch("/jobs/resolve", "POST", message.payload);
          sendResponse({ ok: true, data });
          break;
        }
        case "startApplication": {
          const { jobId, resumeVersionId } = message.payload;
          const data = await apiFetch(`/jobs/${jobId}/apply`, "POST", {
            resume_version_id: resumeVersionId || null,
          });
          sendResponse({ ok: true, data });
          break;
        }
        case "reportOutcome": {
          const { applicationId, status, reason } = message.payload;
          const screenshot = sender.tab ? await captureScreenshot(sender.tab.windowId) : null;
          const data = await apiFetch(`/applications/${applicationId}/report_outcome`, "POST", {
            status,
            reason: reason || null,
            screenshot,
          });
          sendResponse({ ok: true, data });
          break;
        }
        case "confirmSubmitted": {
          const { applicationId } = message.payload;
          const data = await apiFetch(
            `/applications/${applicationId}/confirm_submitted`,
            "POST"
          );
          sendResponse({ ok: true, data });
          break;
        }
        default:
          sendResponse({ ok: false, error: `Unknown message type: ${message.type}` });
      }
    } catch (err) {
      sendResponse({ ok: false, error: err.message });
    }
  })();
  return true; // keep the message channel open for the async sendResponse above
});
