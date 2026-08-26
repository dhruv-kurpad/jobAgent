const apiBaseUrlInput = document.getElementById("apiBaseUrl");
const apiKeyInput = document.getElementById("apiKey");
const statusEl = document.getElementById("status");

async function load() {
  const { apiBaseUrl, apiKey } = await chrome.storage.local.get(["apiBaseUrl", "apiKey"]);
  if (apiBaseUrl) apiBaseUrlInput.value = apiBaseUrl;
  if (apiKey) apiKeyInput.value = apiKey;
}

async function save() {
  await chrome.storage.local.set({
    apiBaseUrl: apiBaseUrlInput.value.trim() || "http://localhost:8000",
    apiKey: apiKeyInput.value.trim(),
  });
  statusEl.textContent = "Saved.";
  setTimeout(() => {
    statusEl.textContent = "";
  }, 2000);
}

document.getElementById("save").addEventListener("click", save);
load();
