import {language, localizePage, t} from "./i18n.js";

const byId = (id) => document.getElementById(id);
const locale = language + "-IN";
const isoAmount = new Intl.NumberFormat(locale, {style:"currency", currency:"INR"});
const money = (paise) => isoAmount.format(paise / 100);
const digits = new Intl.NumberFormat(locale, {maximumFractionDigits:3});
const monthName = new Intl.DateTimeFormat(locale, {month:"long", timeZone:"UTC"});
const dateText = new Intl.DateTimeFormat(locale, {dateStyle:"medium", timeZone:"UTC"});
const kindName = {purchase:"उधारी", repayment:"जमा", correction:"दुरुस्ती", customer:"नवीन ग्राहक"};
const state = {customer:null, month:"", draft:null, voice:null, read:0, change:0, listRead:0, busy:false};

function el(tag, text="", className="") {
  const node = document.createElement(tag);
  node.textContent = text;
  node.className = className;
  return node;
}

function button(text, handler) {
  const node = el("button", t(text));
  node.type = "button";
  node.addEventListener("click", handler);
  return node;
}

async function request(path, payload) {
  const options = payload === undefined ? {} : {
    method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(payload)
  };
  const response = await fetch(path, options);
  const result = await response.json().catch(() => null);
  if (!response.ok) {
    const error = new Error(t(typeof result?.detail === "string" ? result.detail : "सेवा उपलब्ध नाही. पुन्हा प्रयत्न करा."));
    error.status = response.status;
    throw error;
  }
  return result;
}

function notify(text, error=false) {
  const node = byId("status");
  node.textContent = t(text);
  node.classList.toggle("error", error);
  node.hidden = !text;
}

async function refreshCustomers() {
  const read = ++state.listRead;
  const list = await request("/api/customers?q=" + encodeURIComponent(byId("search").value));
  if (read !== state.listRead) return;
  const rows = list.map((customer) => {
    const row = button("", () => {
      selectCustomer(customer.id).then(() => {
        if (matchMedia("(max-width:690px)").matches) byId("account-title").scrollIntoView({block:"start"});
      }).catch(report);
    });
    row.className = "customer-row";
    row.setAttribute("aria-pressed", String(state.customer === customer.id));
    const name = el("span", customer.name);
    if (customer.alias) name.append(el("small", customer.alias));
    row.append(name, el("strong", money(customer.balance)));
    return row;
  });
  byId("customer-list").replaceChildren(...(rows.length ? rows : [el("p", t("ग्राहक सापडला नाही."), "empty")]));
}

function lineRow(line) {
  const basis = line.basis === "unit" ? t("प्रति") + " " + line.unit : t("एकूण किंमत");
  const explanation = digits.format(Number(line.quantity)) + " " + line.unit + " × " + money(line.price);
  const label = line.basis === "unit" ? explanation + " " + basis :
    digits.format(Number(line.quantity)) + " " + line.unit + " · " + basis;
  const row = el("div", "", "money-line");
  const item = el("span", line.name);
  item.append(el("small", label));
  row.append(item, el("strong", money(line.total)));
  return row;
}

function totalRow(label, total) {
  const row = el("div", "", "money-line draft-total");
  row.append(el("span", t(label)), el("strong", money(total)));
  return row;
}

function showDraft(draft) {
  if (state.draft?.id === draft?.id) return;
  state.draft = draft;
  byId("draft").hidden = !draft;
  if (!draft) return;
  const content = byId("draft-content");
  const customer = draft.customer || draft;
  const name = customer.alias ? customer.name + " (" + customer.alias + ")" : customer.name;
  content.replaceChildren(el("h3", t(kindName[draft.kind]) + " · " + name));
  if (draft.day) content.append(el("small", dateText.format(new Date(draft.day))));
  if (draft.previous) {
    const old = el("details");
    old.append(el("summary", t("आधीची नोंद") + " · " + money(draft.previous.total)));
    old.append(...draft.previous.lines.map(lineRow));
    content.append(old);
  }
  if (draft.lines) content.append(...draft.lines.map(lineRow));
  if (draft.total !== undefined) content.append(totalRow(draft.previous ? "सुधारित रक्कम" : "एकूण", draft.total));
}

async function refreshDraft() {
  const change = state.change;
  const draft = await request("/api/draft");
  if (state.change !== change || state.busy) return;
  const previous = state.draft;
  if (previous && previous.id !== draft?.id) {
    const receipt = await request("/api/draft/" + previous.id + "/receipt");
    if (state.change !== change || state.busy || state.draft?.id !== previous.id) return;
    showDraft(draft);
    if (receipt) {
      notify("नोंद जतन झाली.");
      byId("search").value = "";
      await selectCustomer(receipt.customer.id);
    }
  } else {
    showDraft(draft);
  }
}

function recordRow(row, customerId) {
  const card = el("article", "", "record");
  const head = el("div", "", "record-head");
  const title = el("h3", t(kindName[row.kind]));
  title.append(el("small", dateText.format(new Date(row.day))));
  head.append(title, el("strong", money(row.total)));
  card.append(head, ...row.lines.map(lineRow));
  const actions = el("div", "", "actions");
  actions.append(button("दुरुस्ती करा", () => openEditor("correction", row)));
  if (row.version > 1) {
    const history = el("details");
    const content = el("div");
    history.append(el("summary", t("दुरुस्तीचा इतिहास")), content);
    history.addEventListener("toggle", async () => {
      if (!history.open || content.childNodes.length) return;
      try {
        const versions = await request("/api/customers/" + customerId + "/entries/" + row.entry_id + "/history");
        for (const version of versions) {
          const title = t(version.version === row.version ? "सध्याची रक्कम" : "जुनी रक्कम") + " · " + money(version.total);
          content.append(el("p", title), el("small", version.created_at.slice(0, 16).replace("T", " ")),
                         ...version.lines.map(lineRow));
        }
      } catch (error) { report(error); }
    });
    actions.append(history);
  }
  card.append(actions);
  return card;
}

async function refreshAccount() {
  if (!state.customer) return;
  const read = ++state.read;
  const customerId = state.customer;
  const query = state.month ? "?month=" + encodeURIComponent(state.month) : "";
  const account = await request("/api/customers/" + customerId + query);
  if (read !== state.read) return;
  const label = account.customer.alias ? account.customer.name + " (" + account.customer.alias + ")" : account.customer.name;
  byId("account-title").textContent = label;
  byId("account-body").hidden = false;
  byId("entry-actions").hidden = false;
  byId("account-empty").hidden = true;
  byId("balance-label").textContent = t(account.balance < 0 ? "ग्राहकाकडे जमा" : "सध्याची बाकी");
  byId("balance").textContent = money(Math.abs(account.balance));
  const totals = byId("totals");
  totals.hidden = account.month === undefined;
  totals.replaceChildren();
  if (account.month) {
    for (const [label, value] of [["सुरुवातीची बाकी",account.opening],["उधारी",account.purchases],
                                ["जमा",account.repayments],["महिनाअखेरची बाकी",account.closing]]) {
      const item = el("div");
      item.append(el("small", t(label)), el("strong", money(value)));
      totals.append(item);
    }
  }
  byId("history").replaceChildren(...(account.entries.length ?
    account.entries.map((row) => recordRow(row, customerId)) : [el("p", t("या कालावधीत नोंदी नाहीत."), "empty")]));
}

async function selectCustomer(id) {
  state.customer = id;
  await Promise.all([refreshCustomers(), refreshAccount()]);
}

async function closeDraft(save) {
  if (state.busy || !state.draft) return;
  const draft = state.draft;
  state.change++;
  state.busy = true;
  byId("save").disabled = true;
  byId("cancel").disabled = true;
  try {
    const result = await request("/api/draft/" + draft.id + (save ? "/confirm" : "/cancel"), {});
    showDraft(null);
    notify(save ? "नोंद जतन झाली." : "मसुदा रद्द केला.");
    if (save) {
      state.voice?.announce(result.id).catch(() => {});
      byId("search").value = "";
      await selectCustomer(result.customer.id);
    }
  } catch (error) {
    report(error);
  } finally {
    state.busy = false;
    byId("save").disabled = false;
    byId("cancel").disabled = false;
    await refreshDraft().catch(report);
  }
}

function formField(label, name, value="", required=true, type="text") {
  const field = el("label", t(label));
  const input = el("input");
  input.name = name;
  input.type = type;
  input.required = required;
  input.value = value;
  if (["quantity","price","amount"].includes(name)) input.inputMode = "decimal";
  field.append(input);
  return field;
}

function itemFields(container, item={}) {
  const block = el("fieldset", "", "line-fields");
  const price = item.price === undefined ? "" : String(item.price / 100);
  block.append(el("legend",t("वस्तू")), formField("वस्तूचे नाव","name",item.name),
               formField("प्रमाण","quantity",item.quantity), formField("एकक","unit",item.unit),
               formField("किंमत (₹)","price",price));
  const basis = el("label",t("किंमतीचा प्रकार"));
  const select = el("select");
  select.name = "basis";
  select.required = true;
  for (const [text,value] of [["निवडा",""],["प्रति एकक","unit"],["पूर्ण ओळ","line"]]) {
    const option = el("option",t(text));
    option.value = value;
    select.append(option);
  }
  select.value = item.basis || "";
  basis.append(select);
  block.append(basis, button("वस्तू काढा", () => {
    if (container.childElementCount > 1) block.remove();
  }));
  container.append(block);
}

function openEditor(kind, previous=null) {
  const editor = byId("editor");
  const form = byId("entry-form");
  const fields = byId("fields");
  const error = byId("form-error");
  const action = previous?.kind || kind;
  const customerId = state.customer;
  byId("editor-title").textContent = t(kindName[kind]);
  fields.replaceChildren();
  error.hidden = true;
  if (kind === "customer") {
    fields.append(formField("ग्राहकाचे नाव","name"),formField("वेगळी ओळख (ऐच्छिक)","alias","",false));
  } else if (!previous) {
    fields.append(formField("तारीख","day",state.today,true,"date"));
  }
  const items = el("div");
  if (action === "purchase") {
    if (previous) previous.lines.forEach((line) => itemFields(items,line));
    else itemFields(items);
    fields.append(items,button("आणखी वस्तू जोडा",() => itemFields(items)));
  } else if (action === "repayment") {
    fields.append(formField("जमा रक्कम (₹)","amount",previous ? String(previous.total/100) : ""));
  }
  form.onsubmit = async (event) => {
    event.preventDefault();
    const submit = form.querySelector("[type=submit]");
    submit.disabled = true;
    const data = new FormData(form);
    const payload = {kind};
    if (kind === "customer") Object.assign(payload,{name:data.get("name"),alias:data.get("alias")});
    else {
      Object.assign(payload,{customer_id:customerId,day:data.get("day")});
      if (previous) Object.assign(payload,{entry_id:previous.entry_id,version:previous.version});
      if (action === "purchase") {
        payload.items = [...items.children].map((row) =>
          Object.fromEntries([...row.querySelectorAll("[name]")].map((input) => [input.name,input.value])));
      } else payload.amount = data.get("amount");
    }
    state.change++;
    try {
      showDraft(await request("/api/draft",payload));
      editor.close();
      byId("draft").scrollIntoView({block:"nearest"});
    } catch (failure) {
      error.textContent = failure.message;
      error.hidden = false;
    } finally { submit.disabled = false; }
  };
  editor.showModal();
}

function report(error) { notify(error.message,true); }

byId("search").addEventListener("input",() => refreshCustomers().catch(report));
byId("add").onclick = () => openEditor("customer");
byId("purchase").onclick = () => openEditor("purchase");
byId("repayment").onclick = () => openEditor("repayment");
byId("close-editor").onclick = () => byId("editor").close();
byId("save").onclick = () => closeDraft(true);
byId("cancel").onclick = () => closeDraft(false);
function chooseMonth() {
  const month = byId("month").value;
  const year = byId("year");
  if (month && (!year.value || !year.reportValidity())) return;
  state.month = month ? year.value.padStart(4,"0") + "-" + month : "";
  refreshAccount().catch(report);
}
byId("month").onchange = chooseMonth;
byId("year").onchange = chooseMonth;
byId("all").onclick = () => {
  state.month = "";
  byId("month").value = "";
  refreshAccount().catch(report);
};

async function start() {
  const config = await request("/api/config");
  state.today = config.today;
  byId("year").value = config.today.slice(0,4);
  for (let month = 1; month <= 12; month++) {
    const key = String(month).padStart(2,"0");
    const option = el("option",monthName.format(new Date(Date.UTC(2000, month - 1, 1))));
    option.value = key;
    byId("month").append(option);
  }
  await Promise.all([refreshCustomers(), refreshDraft()]);
  if (!config.voice) {
    byId("voice-status").textContent = t("आवाज सेवा जोडलेली नाही. खाली हाताने नोंद करता येईल.");
    return;
  }
  const {createVoice} = await import("/static/voice.bundle.js");
  state.voice = createVoice({request, language, t, status:byId("voice-status"), audio:byId("audio"),
                            button:byId("voice"), label:byId("voice-label"), mute:byId("mute"),
                            idleSeconds:config.voiceIdleSeconds});
  setInterval(() => refreshDraft().catch(() => {}),1000);
}

localizePage();
start().catch(report);
