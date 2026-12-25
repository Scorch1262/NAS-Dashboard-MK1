"use strict";
const $ = id => document.getElementById(id);
let daten = null, sitzung = null, tab = "uebersicht", laeuft = false;

/* Alle Inhalte werden als Text gesetzt, nie als HTML. */
function el(tag, attr, ...kinder) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attr || {})) {
    if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (v !== false && v != null) e.setAttribute(k, v === true ? "" : v);
  }
  e.append(...kinder.filter(k => k != null && k !== false));
  return e;
}
const groesse = b => b >= 1e12 ? (b / 1e12).toFixed(2).replace(".", ",") + " TB" : Math.round(b / 1e9) + " GB";

function melden(text, art) {
  $("meldung").textContent = text;
  $("meldung").className = "msg " + (art || "");
}

async function api(pfad, inhalt) {
  const opt = inhalt === undefined ? {} : {method: "POST", body: JSON.stringify(inhalt),
    headers: {"X-NAS-Dashboard": "1", "Content-Type": "application/json"}};
  const r = await fetch(pfad, opt);
  const d = await r.json();
  if (!r.ok) {
    if (r.status === 401) start();
    throw new Error(d.fehler || "Fehler " + r.status);
  }
  return d;
}

async function tun(pfad, inhalt, erfolg) {
  if (laeuft) return false;
  laeuft = true;
  melden("Wird ausgeführt …");
  try {
    await api(pfad, inhalt);
    await laden(true);
    melden(erfolg, "ok");
    return true;
  } catch (e) {
    melden(e.message, "err");
    return false;
  } finally {
    laeuft = false;
  }
}

function zeigen() {
  const drin = sitzung && sitzung.angemeldet;
  $("anmeldung").hidden = drin;
  $("nav").hidden = !drin;
  for (const n of ["uebersicht", "freigaben", "benutzer", "einstellungen"]) $(n).hidden = !drin || n !== tab;
  document.querySelectorAll("nav button").forEach(b => b.classList.toggle("on", b.dataset.tab === tab));
}

async function start() {
  sitzung = await api("api/sitzung");
  $("version").textContent = "MK1 · v" + sitzung.version + (sitzung.demo ? " · DEMO" : "");
  const neu = !sitzung.eingerichtet;
  $("a-titel").textContent = neu ? "Erste Einrichtung" : "Anmelden";
  $("a-text").textContent = !neu ? "" : sitzung.lokal
    ? "Lege das Kennwort für diese Verwaltungsseite fest (mindestens 8 Zeichen)."
    : sitzung.windows
    ? "Die erste Einrichtung geht nur direkt am NAS-Rechner: dort http://127.0.0.1 mit dem angezeigten Port öffnen."
    : "Noch kein Verwaltungskennwort: auf dem NAS  sudo nas-dashboard --kennwort  ausführen.";
  $("a-zwei").hidden = !neu;
  $("a-knopf").textContent = neu ? "Kennwort festlegen" : "Anmelden";
  $("a-knopf").disabled = neu && !sitzung.lokal;
  zeigen();
  if (sitzung.angemeldet) await laden(true);
}

function rechteTabelle(tabelle, rechte) {
  const zeilen = daten.benutzer.map(b => el("tr", {},
    el("td", {}, b.name + (b.aktiv ? "" : " (gesperrt)")),
    el("td", {}, auswahl(b.name, rechte[b.name] || ""))));
  tabelle.replaceChildren(...(zeilen.length ? zeilen
    : [el("tr", {}, el("td", {class: "leer"}, "Noch keine Benutzer. Lege zuerst unter „Benutzer“ welche an."))]));
}
function auswahl(name, wert) {
  const s = el("select", {"data-name": name, "aria-label": "Recht für " + name},
    el("option", {value: ""}, "Kein Zugriff"), el("option", {value: "lesen"}, "Nur lesen"),
    el("option", {value: "schreiben"}, "Lesen und schreiben"));
  s.value = wert;
  return s;
}
const rechteLesen = tabelle => Object.fromEntries(
  [...tabelle.querySelectorAll("select")].filter(s => s.value).map(s => [s.dataset.name, s.value]));

function zeichneLaufwerke() {
  $("laufwerke").replaceChildren(...daten.laufwerke.map(p => {
    const anteil = p.gesamt ? Math.round((1 - p.frei / p.gesamt) * 100) : 0;
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg"), r = document.createElementNS(ns, "rect");
    r.setAttribute("width", anteil + "%");
    r.setAttribute("height", "100%");
    svg.append(r);
    const meine = daten.freigaben.filter(f => f.laufwerk === p.id).map(f => f.name);
    return el("div", {class: "panel"},
      el("div", {class: "kopf"}, el("h2", {}, daten.system === "windows" ? p.kurz + " " + p.name : p.name),
        el("span", {class: "badge " + (meine.length ? "ok" : "")}, meine.length + (meine.length === 1 ? " Freigabe" : " Freigaben"))),
      el("div", {class: "gross"}, groesse(p.frei) + " frei"),
      el("div", {class: "balken"}, svg),
      el("div", {class: "klein"}, anteil + " % von " + groesse(p.gesamt) + " belegt"),
      el("div", {class: "klein"}, [p.art, p.dateisystem, p.system ? (daten.system === "windows" ? "Windows-Laufwerk" : "Systemlaufwerk") : null].filter(Boolean).join(" · ")),
      daten.system === "linux" ? el("div", {class: "klein"}, p.kurz) : null,
      meine.length ? el("div", {class: "pfad"}, meine.join(", ")) : null);
  }));
  $("neu-panel").hidden = !daten.unbenutzt.length;
  $("neue").replaceChildren(...daten.unbenutzt.map(g => el("div", {class: "acts"},
    el("span", {}, g.name + " · " + groesse(g.gesamt) + " · " + g.dateisystem),
    el("button", {class: "btn pri", onclick: () => tun("api/laufwerk/einbinden", {id: g.id}, "Laufwerk eingebunden.")}, "Einbinden"))));
  $("sitzungen").replaceChildren(...(daten.sitzungen.length
    ? [el("table", {class: "tbl"}, ...daten.sitzungen.map(s => el("tr", {},
        el("td", {}, s.benutzer), el("td", {}, s.rechner), el("td", {class: "w"}, s.dateien + " offen"))))]
    : [el("div", {class: "leer"}, "Gerade ist niemand verbunden.")]));
}

function zeichneFreigaben() {
  $("freigabeliste").replaceChildren(...daten.freigaben.map(f => {
    const tabelle = el("table", {class: "rechte"});
    rechteTabelle(tabelle, f.rechte);
    return el("div", {class: "panel"},
      el("div", {class: "kopf"}, el("h2", {}, f.name), el("span", {class: "badge " + (f.aktiv ? "ok" : "warn")}, f.aktiv ? "Aktiv" : f.meldung || "Nicht aktiv")),
      el("div", {class: "klein"}, "Ordner: " + f.anzeige),
      el("div", {class: "klein"}, "Windows"),
      el("div", {class: "pfad"}, "\\\\" + daten.rechner + "\\" + f.name),
      el("div", {class: "klein"}, "Mac, iPad, iPhone"),
      el("div", {class: "pfad"}, "smb://" + daten.ip + "/" + encodeURIComponent(f.name)),
      tabelle,
      el("div", {class: "acts"},
        el("button", {class: "btn pri", onclick: () => tun("api/freigabe/rechte",
          {name: f.name, laufwerk: f.laufwerk, ordner: f.ordner, rechte: rechteLesen(tabelle)}, "Rechte gespeichert.")}, "Rechte speichern"),
        el("button", {class: "btn dng", onclick: () => confirm("Freigabe „" + f.name + "“ entfernen? Die Dateien bleiben erhalten.")
          && tun("api/freigabe/weg", {name: f.name}, "Freigabe entfernt.")}, "Entfernen")));
  }));
}

function zeichneBenutzer() {
  $("benutzerliste").replaceChildren(...daten.benutzer.map(b => {
    const pw = el("input", {type: "password", class: "breit", placeholder: "Neues Kennwort", autocomplete: "new-password", "aria-label": "Neues Kennwort für " + b.name});
    const zugriff = daten.freigaben.filter(f => f.rechte[b.name]).map(f => el("tr", {},
      el("td", {}, f.name), el("td", {}, f.rechte[b.name] === "lesen" ? "Nur lesen" : "Lesen und schreiben")));
    return el("div", {class: "panel"},
      el("div", {class: "kopf"}, el("h2", {}, b.name), el("span", {class: "badge " + (b.aktiv && b.konto ? "ok" : "warn")}, !b.konto ? "Kennwort neu setzen" : b.aktiv ? "Aktiv" : "Gesperrt")),
      zugriff.length ? el("table", {class: "rechte"}, ...zugriff) : el("div", {class: "leer"}, "Keine Freigaben"),
      el("div", {class: "acts"}, pw, el("button", {class: "btn", onclick: () => tun("api/benutzer/kennwort", {name: b.name, kennwort: pw.value}, "Kennwort geändert.")}, "Kennwort setzen")),
      el("div", {class: "acts"},
        el("button", {class: "btn", onclick: () => tun("api/benutzer/aktiv", {name: b.name, aktiv: !b.aktiv}, b.aktiv ? "Benutzer gesperrt." : "Benutzer freigeschaltet.")}, b.aktiv ? "Sperren" : "Freischalten"),
        el("button", {class: "btn dng", onclick: () => confirm("Benutzer „" + b.name + "“ löschen?") && tun("api/benutzer/weg", {name: b.name}, "Benutzer gelöscht.")}, "Löschen")));
  }));
}

/* auchFormulare=false (Zeitgeber): offene Eingaben nicht überschreiben */
async function laden(auchFormulare) {
  daten = await api("api/daten");
  const offen = daten.netze.filter(n => n.art === "Public").map(n => n.name);
  $("banner").hidden = !offen.length;
  $("banner").textContent = "Das Netzwerk „" + offen.join(", ") + "“ ist als öffentlich eingestuft. Damit andere Geräte zugreifen können, in den Windows-Netzwerkeinstellungen auf „Privat“ stellen (nur im eigenen Netz).";
  $("uhr").textContent = daten.rechner + " · " + daten.ip;
  zeichneLaufwerke();
  if (!auchFormulare) return;
  zeichneFreigaben();
  zeichneBenutzer();
  document.querySelectorAll(".nur-windows").forEach(e => e.hidden = daten.system !== "windows");
  $("autostart").checked = daten.autostart;
  const wahl = $("n-laufwerk").value;
  $("n-laufwerk").replaceChildren(...daten.laufwerke.map(p =>
    el("option", {value: p.id}, daten.system === "windows" ? p.kurz + " " + p.name : p.name + " (" + p.kurz + ")")));
  const vorgabe = daten.laufwerke.find(p => p.id === wahl) || daten.laufwerke.find(p => !p.system) || daten.laufwerke[0];
  if (vorgabe) $("n-laufwerk").value = vorgabe.id;
  rechteTabelle($("n-rechte"), rechteLesen($("n-rechte")));
}

$("f-anmelden").addEventListener("submit", async e => {
  e.preventDefault();
  const neu = !sitzung.eingerichtet, kennwort = $("a-kennwort").value;
  if (neu && kennwort !== $("a-kennwort2").value) return melden("Die Kennwörter sind verschieden.", "err");
  try {
    await api(neu ? "api/einrichten" : "api/anmelden", {kennwort});
    e.target.reset();
    melden("");
    await start();
  } catch (f) { melden(f.message, "err"); }
});
async function baum(pfad) {
  try {
    const d = await api("api/ordner?laufwerk=" + encodeURIComponent($("n-laufwerk").value) + "&pfad=" + encodeURIComponent(pfad));
    $("n-ordner").value = d.pfad;
    const zurueck = d.pfad ? el("button", {type: "button", class: "btn", onclick: () => baum(d.pfad.split("/").slice(0, -1).join("/"))}, "↑ Zurück") : null;
    $("n-baum").replaceChildren(...[zurueck, ...d.ordner.map(n => el("button", {type: "button", class: "btn",
      onclick: () => baum((d.pfad ? d.pfad + "/" : "") + n)}, "📁 " + n))].filter(Boolean));
    if (!d.ordner.length) $("n-baum").append(el("span", {class: "leer"}, "Keine Unterordner"));
    $("n-baum").hidden = false;
  } catch (f) { melden(f.message, "err"); }
}
$("n-suchen").addEventListener("click", () => baum(""));
$("n-laufwerk").addEventListener("change", () => { $("n-ordner").value = ""; $("n-baum").hidden = true; });
$("f-freigabe").addEventListener("submit", async e => {
  e.preventDefault();
  const ok = await tun("api/freigabe/neu", {name: $("n-name").value, laufwerk: $("n-laufwerk").value,
    ordner: $("n-ordner").value, rechte: rechteLesen($("n-rechte"))}, "Freigabe angelegt.");
  if (ok) { e.target.reset(); $("n-laufwerk").value = ""; $("n-baum").hidden = true; await laden(true); }
});
$("f-benutzer").addEventListener("submit", async e => {
  e.preventDefault();
  if (await tun("api/benutzer/neu", {name: $("b-name").value, kennwort: $("b-kennwort").value}, "Benutzer angelegt.")) e.target.reset();
});
$("f-admin").addEventListener("submit", async e => {
  e.preventDefault();
  if (await tun("api/admin", {alt: $("p-alt").value, neu: $("p-neu").value}, "Kennwort geändert.")) e.target.reset();
});
$("abmelden").addEventListener("click", async () => { await api("api/abmelden", {}); melden(""); start(); });
$("netz").addEventListener("click", () => tun("api/netzwerk", {}, "Netzwerkzugriff eingerichtet."));
$("autostart").addEventListener("change", e => tun("api/autostart", {an: e.target.checked}, "Autostart gespeichert.")
  .then(ok => { if (!ok) e.target.checked = !e.target.checked; }));
document.querySelectorAll("nav button").forEach(b => b.addEventListener("click", () => {
  tab = b.dataset.tab;
  melden("");
  zeigen();
  if (!laeuft) laden(true).catch(f => melden(f.message, "err"));
}));
setInterval(() => {
  if (sitzung && sitzung.angemeldet && tab === "uebersicht" && !laeuft && !document.hidden) laden(false).catch(() => {});
}, 15000);
start().catch(e => melden(e.message, "err"));
