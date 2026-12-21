"use strict";

const byId = (id) => document.getElementById(id);
const prompts = [
  "Schedule a meeting with Ahmed tomorrow at 2 PM",
  "What is our policy for external meetings?",
];
let state = null;
let busy = false;

async function api(path, body) {
  const options = body ? {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  } : {};
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok) {
    const error = new Error(data.error);
    error.status = response.status;
    throw error;
  }
  return data;
}

function element(tag, content, className) {
  const node = document.createElement(tag);
  node.textContent = content;
  if (className) node.className = className;
  return node;
}

function formatDate(iso) {
  if (!iso || !state) return "";
  return new Intl.DateTimeFormat("en-GB", {
    timeZone: state.timezone, day: "numeric", month: "short", weekday: "short",
    hour: "2-digit", minute: "2-digit",
  }).format(new Date(iso));
}

function records(id, items, describe) {
  const list = byId(id);
  list.replaceChildren();
  if (!items.length) list.append(element("p", "None saved.", "empty"));
  for (const item of items) {
    const [title, body] = describe(item);
    const card = element("div", "", "record");
    card.append(element("strong", title), element("p", body));
    list.append(card);
  }
}

function render() {
  byId("login-view").hidden = Boolean(state);
  byId("workspace").hidden = !state;
  byId("account").hidden = !state;
  const thread = byId("thread");
  thread.replaceChildren();
  if (!state) {
    for (const id of ["meetings", "reminders", "drafts", "contacts", "preferences"]) byId(id).replaceChildren();
    byId("message").value = "";
    byId("account-name").textContent = "";
    byId("proposal-detail").textContent = "";
    return;
  }
  byId("account-name").textContent = state.user.name;
  byId("demo-clock").textContent = `Demo time · ${formatDate(state.reference_now)} · ${state.timezone}`;
  for (const message of state.messages) thread.append(element("p", message.text, `bubble ${message.role}`));
  if (!state.messages.length) {
    thread.append(element("p", "Ask me to schedule a meeting or check a company policy.", "bubble assistant"));
    const starters = element("div", "", "starts");
    for (const prompt of prompts) {
      const button = element("button", prompt, "quiet");
      button.type = "button";
      button.addEventListener("click", () => {
        byId("message").value = prompt;
        byId("message").focus();
      });
      starters.append(button);
    }
    thread.append(starters);
  }
  thread.scrollTop = thread.scrollHeight;
  const plan = state.plan;
  const needsApproval = plan?.status === "approval";
  const needsRetry = plan?.status === "failed";
  byId("proposal").hidden = !needsApproval && !needsRetry;
  if (needsApproval || needsRetry) {
    byId("proposal-title").textContent = needsApproval ? "Booking approval required" : "Reminder failed";
    byId("proposal-detail").textContent = `${plan.names} · ${formatDate(plan.start)}`;
    byId("proposal-action").textContent = needsApproval ? "Approve booking" : "Retry reminder";
  }
  for (const [singular, plural] of [["meeting", "meetings"], ["reminder", "reminders"], ["draft", "drafts"], ["contact", "contacts"]]) {
    byId(`${singular}-count`).textContent = state[plural].length;
  }
  records("meetings", state.meetings, (row) => [row.title, formatDate(row.start)]);
  records("reminders", state.reminders, (row) => [row.title, formatDate(row.due)]);
  records("drafts", state.drafts, (row) => [row.subject, `To: ${row.recipients}\n\n${row.body}`]);
  records("contacts", state.contacts, (row) => [row.name, row.email]);
  const prefs = Object.entries(state.preferences);
  records("preferences", prefs, ([key, value]) => key === "earliest"
    ? ["Earliest internal meeting", value] : ["Default internal duration", `${value} minutes`]);
  byId("simulation-status").textContent = state.failure_armed
    ? "Armed. The next reminder will fail once." : "Make the next reminder fail once so you can test the retry.";
}

async function load() {
  try {
    state = await api("/api/state");
  } catch (error) {
    state = null;
    if (error.status !== 401) byId("login-error").textContent = error.message;
  }
  render();
}

async function act(operation, message = "", token = "") {
  if (busy) return false;
  busy = true;
  const buttons = ["send", "proposal-action", "simulate", "logout"].map(byId);
  buttons.forEach((button) => button.disabled = true);
  byId("action-error").textContent = "";
  try {
    await api("/api/action", { operation, message, token });
    await load();
    return true;
  } catch (error) {
    if (error.status === 401) await load();
    else byId("action-error").textContent = error.message;
    return false;
  } finally {
    busy = false;
    buttons.forEach((button) => button.disabled = false);
  }
}

byId("login-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const submit = form.querySelector("button");
  submit.disabled = true;
  byId("login-error").textContent = "";
  try {
    await api("/api/login", Object.fromEntries(new FormData(form)));
    byId("code").value = "";
    await load();
    byId("message").focus();
  } catch (error) {
    byId("login-error").textContent = error.message;
  } finally {
    submit.disabled = false;
  }
});

byId("logout").addEventListener("click", async () => {
  try {
    await api("/api/logout", {});
    await load();
    byId("code").focus();
  } catch (error) {
    byId("action-error").textContent = error.message;
  }
});
byId("chat-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const input = byId("message");
  const text = input.value.trim();
  if (text && await act("chat", text) && input.value.trim() === text) input.value = "";
  if (state) input.focus();
});
byId("message").addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    byId("chat-form").requestSubmit();
  }
});
byId("proposal-action").addEventListener("click", () => {
  const plan = state?.plan;
  if (plan) act(plan.status === "failed" ? "retry" : "approve", "", plan.token);
});
byId("simulate").addEventListener("click", () => act("simulate"));
load();
