const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { test } = require("node:test");
const vm = require("node:vm");
const MoviuDownload = require("../../site/download-modal-core.js");

const html = fs.readFileSync(path.join(__dirname, "../../site/index.html"), "utf8");
const script = fs.readFileSync(path.join(__dirname, "../../site/script.js"), "utf8");

function text(markup) {
  return markup.replace(/<[^>]+>/g, "").replaceAll("&lt;", "<").replaceAll("&gt;", ">").replaceAll("&amp;", "&");
}

// Supply only the DOM operations the real selector and copy button use.
function boot(writeText) {
  const source = html.match(/<code data-code>(.*?)<\/code>/s)[1];
  const initialMode = text(source.match(/<span data-example-mode>(.*?)<\/span>/s)[1]);
  const initialContent = text(source.match(/<span data-example-content>(.*?)<\/span>/s)[1]);
  const fragment = (textContent) => ({ cloneNode: () => ({ textContent }) });
  const mode = { textContent: initialMode };
  const content = {
    textContent: initialContent,
    firstElementChild: fragment(initialContent),
    replaceChildren(node) { this.textContent = node.textContent; },
  };
  const code = {
    querySelector: (selector) => ({ "[data-example-mode]": mode, "[data-example-content]": content })[selector],
    get textContent() {
      return text(source).replace(initialMode, () => mode.textContent).replace(initialContent, () => content.textContent);
    },
  };

  const templates = [...html.matchAll(/<template data-example="([^"]+)" data-label="([^"]+)">(.*?)<\/template>/gs)]
    .map(([, example, label, markup]) => ({ dataset: { example, label }, content: fragment(text(markup)) }));
  const [, first, label] = html.match(/<select [^>]*data-example-select[^>]*>\s*<option value="([^"]+)">([^<]+)/);
  const options = [{ value: first, label }];
  const events = {};
  const addEventListener = (type, handler) => { events[type] = handler; };
  const select = { value: first, hidden: true, add: (option) => options.push(option), addEventListener };
  const copyLabel = {};
  const elements = {
    "[data-code]": code,
    "[data-example-select]": select,
    "[data-copy-code]": { addEventListener },
    "[data-copy-label]": copyLabel,
  };
  const document = {
    documentElement: { classList: { add() {} } },
    addEventListener() {},
    querySelector: (selector) => elements[selector],
    querySelectorAll: (selector) => selector === "template[data-example]" ? templates : [],
  };
  const selection = { selectAllChildren(node) { this.value = node.textContent; } };
  const window = {
    MoviuDownload, addEventListener() {}, setTimeout() {}, clearTimeout() {},
    matchMedia: () => ({ matches: true }), getSelection: () => selection,
  };
  function Option(label, value) { return { label, value }; }
  vm.runInNewContext(script, { document, window, Option, navigator: { clipboard: { writeText } } });
  return {
    code, select, options, copyLabel, selection, copy: events.click,
    choose(value) { select.value = value; events.change(); },
  };
}

test("every copied example sends the selected content in one simulated API request", async () => {
  let copied;
  const page = boot((value) => { copied = value; });
  const modes = ["html", "ticket", "qr", "barcode", "zpl", "tspl", "epl", "cpcl"];
  assert.equal(page.select.hidden, false);
  assert.equal(page.select.value, "html");
  assert.deepEqual(page.options.map((option) => option.value).sort(), [...modes].sort());
  const initial = page.code.textContent;
  for (const mode of [...modes, "html"]) {
    if (mode !== page.select.value) page.choose(mode);
    await page.copy();
    assert.equal(page.copyLabel.textContent, "Copiado");
    assert.equal(copied, page.code.textContent.trim());
    const calls = [];
    const fetch = (url, request) => calls.push({ url, ...request });
    await vm.runInNewContext("(async () => {\n" + copied + "\n})()", { fetch });
    assert.equal(calls.length, 1);
    const [request] = calls;
    assert.equal(request.url, "https://127.0.0.1:9000/api/print");
    assert.equal(request.method, "POST");
    assert.equal(request.headers["X-API-Key"], "TU_API_KEY");
    assert.equal(request.headers["Content-Type"], "application/json");
    const body = JSON.parse(request.body);
    assert.equal(body.simulate, true);
    assert.equal(body.mode, mode);
    const { content } = body;
    switch (mode) {
      case "html": assert.match(content, /<h1>.+<\/h1>/); break;
      case "ticket": assert.ok(content.items[0].qty > 0 && content.total && content.qr); break;
      case "qr": assert.match(content, /^https:\/\//); break;
      case "barcode": assert.deepEqual(content, { type: "ean13", value: "7791234567898" }); break;
      case "zpl": assert.match(content, /^\^XA.+\^XZ$/); break;
      case "tspl": assert.match(content, /\nCLS\n.+\nPRINT 1$/); break;
      case "epl": assert.match(content, /^N\n.+\nP1$/s); break;
      case "cpcl": assert.match(content, /^! .+\nPRINT$/s); break;
    }
  }
  assert.equal(page.code.textContent, initial);
});

test("denied clipboard access selects only the current example for manual copying", async () => {
  const page = boot(() => Promise.reject(new Error("Denied")));
  page.choose("ticket");
  await page.copy();
  assert.equal(page.selection.value, page.code.textContent);
  assert.equal(page.copyLabel.textContent, "Seleccionado");
  page.choose("barcode");
  assert.equal(page.copyLabel.textContent, "Copiar");
});

test("changing the example while copying prevents stale feedback", async () => {
  let resolve;
  const page = boot(() => new Promise((done) => { resolve = done; }));
  const pending = page.copy();
  page.choose("qr");
  resolve();
  await pending;
  assert.equal(page.copyLabel.textContent, "Copiar");
});
