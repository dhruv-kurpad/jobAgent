// Fills a Greenhouse apply form's text fields from the user's JobAgent
// profile. Never touches anything submit-shaped — per specs/apply.md's
// never-auto-submit invariant, the human always clicks the ATS's own submit
// button; this script only fills fields and, once done, offers a separate
// "Mark as submitted" control that reports back to the API after the human
// has actually submitted.

const FIELD_SELECTORS = {
  firstName: ["#first_name", "input[name='job_application[first_name]']"],
  lastName: ["#last_name", "input[name='job_application[last_name]']"],
  email: ["#email", "input[name='job_application[email]']"],
};

function findField(selectors) {
  for (const selector of selectors) {
    const el = document.querySelector(selector);
    if (el) return el;
  }
  return null;
}

// Real input/change events, not a direct .value assignment — Greenhouse (like
// many ATS forms) uses JS-controlled fields that only register a value from
// an actual event, not a raw DOM property set.
function fillField(el, value) {
  const setter = Object.getOwnPropertyDescriptor(
    window.HTMLInputElement.prototype,
    "value"
  ).set;
  setter.call(el, value);
  el.dispatchEvent(new Event("input", { bubbles: true }));
  el.dispatchEvent(new Event("change", { bubbles: true }));
}

function sendMessage(type, payload) {
  return new Promise((resolve, reject) => {
    chrome.runtime.sendMessage({ type, payload }, (response) => {
      if (chrome.runtime.lastError) {
        reject(new Error(chrome.runtime.lastError.message));
        return;
      }
      if (!response || !response.ok) {
        reject(new Error((response && response.error) || "Unknown extension error"));
        return;
      }
      resolve(response.data);
    });
  });
}

function scrapeJobInfo() {
  const title = document.querySelector("h1")?.textContent?.trim() || document.title;
  const company =
    document.querySelector("[class*='company-name']")?.textContent?.trim() || document.title;
  return {
    url: location.href,
    title,
    company,
    description: document.body.innerText.slice(0, 5000),
  };
}

function createButton(label) {
  const button = document.createElement("button");
  button.textContent = label;
  button.style.cssText =
    "position:fixed;top:16px;right:16px;z-index:2147483647;padding:10px 16px;" +
    "background:#2d6cdf;color:#fff;border:none;border-radius:6px;" +
    "font-size:14px;cursor:pointer;box-shadow:0 2px 8px rgba(0,0,0,0.2);";
  document.body.appendChild(button);
  return button;
}

function injectMarkSubmittedButton(applicationId) {
  const button = createButton("Mark as submitted");
  button.addEventListener("click", async () => {
    button.disabled = true;
    button.textContent = "Marking…";
    try {
      await sendMessage("confirmSubmitted", { applicationId });
      button.textContent = "Marked as submitted ✓";
    } catch (err) {
      button.textContent = `Error: ${err.message}`;
      button.disabled = false;
    }
  });
}

async function handleAutofill(autofillButton) {
  autofillButton.disabled = true;
  autofillButton.textContent = "Filling…";

  try {
    const jobInfo = scrapeJobInfo();
    const { job } = await sendMessage("resolveJob", jobInfo);
    const { application, profile } = await sendMessage("startApplication", {
      jobId: job.id,
      resumeVersionId: null,
    });

    const [firstName, ...rest] = profile.full_name.split(" ");
    const values = {
      firstName: firstName || "",
      lastName: rest.join(" "),
      email: profile.email,
    };

    const missingFields = [];
    for (const [key, value] of Object.entries(values)) {
      const el = findField(FIELD_SELECTORS[key]);
      if (el) {
        fillField(el, value);
      } else {
        missingFields.push(key);
      }
    }

    if (missingFields.length > 0) {
      await sendMessage("reportOutcome", {
        applicationId: application.id,
        status: "needs_review",
        reason: `Could not find fields: ${missingFields.join(", ")}`,
      });
      autofillButton.textContent = "Needs review — see JobAgent";
      return;
    }

    await sendMessage("reportOutcome", {
      applicationId: application.id,
      status: "ready_for_submit",
    });

    autofillButton.remove();
    injectMarkSubmittedButton(application.id);
  } catch (err) {
    autofillButton.textContent = `JobAgent error: ${err.message}`;
    autofillButton.disabled = false;
  }
}

const autofillButton = createButton("Autofill with JobAgent");
autofillButton.addEventListener("click", () => handleAutofill(autofillButton));
