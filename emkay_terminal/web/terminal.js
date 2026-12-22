// Emkay Terminal's window (emkay_terminal.web): xterm.js, in the look it has in an Emkay, and the keys over a
// websocket to the terminal over OVOS' bus. The host lets someone in with a one-time token (?t=), and says where
// back is (?back=) and the language (?lang=).
import { Terminal } from "./xterm/xterm.mjs";
import { FitAddon } from "./xterm/addon-fit.mjs";
import { WebLinksAddon } from "./xterm/addon-web-links.mjs";

const q = new URLSearchParams(location.search);
const token = q.get("t") || "";
history.replaceState(null, "", location.pathname + (q.get("back") ? `?back=${encodeURIComponent(q.get("back"))}` : ""));
const lang = (q.get("lang") || navigator.language || "en").toLowerCase();
const WORDS = {
  en: { again: "Open again", back: "Back", starting: "Starting Emkay Terminal …", closed: "The terminal is closed.",
        off: "Emkay Dev is off: turn it on to use the terminal.", failed: "The terminal could not be opened.",
        token: "Open the terminal again from the device's page." },
  da: { again: "Åbn igen", back: "Tilbage", starting: "Starter Emkay Terminal …", closed: "Terminalen er lukket.",
        off: "Emkay Dev er slået fra: slå det til for at bruge terminalen.", failed: "Terminalen kunne ikke åbnes.",
        token: "Åbn terminalen igen fra enhedens side." },
};
const t = (k) => (WORDS[lang.slice(0, 2)] || WORDS.en)[k] || WORDS.en[k];

const again = document.querySelector(".terminal-again");
again.textContent = t("again");
const back = document.querySelector(".terminal-back");
if (/^https?:\/\//.test(q.get("back") || "")) {
  back.href = q.get("back");
  back.textContent = t("back");
  back.hidden = false;
}

const xterm = new Terminal({
  cursorBlink: true, fontSize: 14, scrollback: 5000, allowProposedApi: false,
  fontFamily: "ui-monospace, 'DejaVu Sans Mono', Menlo, Consolas, monospace",
  theme: { background: "#000000", foreground: "#e6e6e6", cursor: "#22a7f0" },
});
const fit = new FitAddon();
xterm.loadAddon(fit);
xterm.loadAddon(new WebLinksAddon((e, uri) => window.open(uri, "_blank", "noopener")));
xterm.open(document.querySelector(".terminal-screen"));
new ResizeObserver(() => fit.fit()).observe(document.querySelector(".terminal-screen"));

// `clip` in the terminal: OSC 52, the clipboard of the device you sit at (written, never read)
xterm.parser.registerOscHandler(52, (data) => {
  const b64 = data.slice(data.indexOf(";") + 1);
  if (b64 && b64 !== "?") {
    try {
      const text = new TextDecoder().decode(Uint8Array.from(atob(b64), (c) => c.charCodeAt(0)));
      navigator.clipboard?.writeText(text).catch(() => {});
    } catch { /* not base64: nothing to copy */ }
  }
  return true;
});

let ws = null;
const send = (m) => { if (ws?.readyState === WebSocket.OPEN) ws.send(JSON.stringify(m)); };
xterm.onData((data) => send({ data }));
xterm.onResize(({ cols, rows }) => send({ size: [cols, rows] }));
const note = (text, colour = 33) => xterm.write(`\r\n\x1b[${colour}m${text}\x1b[0m\r\n`);
const WHY = { 4001: "off", 4003: "failed", 4004: "token" };
let used = false;

function open() {
  again.hidden = true;
  xterm.reset();
  fit.fit();
  if (used) { note(t("token")); return; }    // a token works once
  used = true;
  xterm.write(`\x1b[2m${t("starting")}\x1b[0m`);
  let first = true;
  const scheme = location.protocol === "https:" ? "wss" : "ws";
  ws = new WebSocket(`${scheme}://${location.host}/ws?t=${encodeURIComponent(token)}`);
  ws.onopen = () => send({ open: { cols: xterm.cols, rows: xterm.rows, lang } });
  ws.onmessage = (e) => {
    if (first) xterm.reset();
    first = false;
    xterm.write(JSON.parse(e.data).data);
  };
  ws.onclose = (e) => {
    note(t(WHY[e.code] || "closed"));
    again.hidden = e.code === 4004;
    again.focus();
  };
  xterm.focus();
}

again.addEventListener("click", () => open());
open();
