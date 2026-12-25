/* Touchlink (ZLL) sidebar panel for Home Assistant. No build step, vanilla web component. */

const STYLE = `
  :host {
    --surface: var(--card-background-color, #fff);
    --ink: var(--primary-text-color, #142d46);
    --muted: var(--secondary-text-color, #52687d);
    --line: var(--divider-color, #dce5ec);
    --teal: color-mix(in srgb, #00b89e 56%, var(--ink));
    --blue: color-mix(in srgb, #308bff 60%, var(--ink));
    --red: color-mix(in srgb, #ff5146 64%, var(--ink));
    --gold: color-mix(in srgb, #ffa815 52%, var(--ink));
    display: block; height: 100%; overflow: auto; color: var(--ink);
    background: var(--primary-background-color, #f3f6fa);
    font: 15px/1.5 var(--ha-font-family-body, 'Segoe UI', system-ui, sans-serif);
    container-type: inline-size;
  }
  * { box-sizing: border-box; }
  main { max-width: 1136px; margin: auto; padding: 28px; display: grid; gap: 18px; grid-template-columns: 100%; }
  h1, h2, h3, p, ol { margin: 0; }
  h1, h2, .bar, .actions, .heading, label, .status, .warning, .signal { display: flex; align-items: center; gap: 10px; }
  header {
    position: relative; isolation: isolate; overflow: hidden; color: #f5fbff;
    background: radial-gradient(ellipse at 80% 50%, #124867 0%, transparent 58%), linear-gradient(115deg,#102e50,#081b34 76%);
    border-radius: 22px; padding: 30px 36px;
  }
  h1 { font-size: 34px; line-height: 1.2; letter-spacing: -.7px; gap: 14px; }
  h1 small { font-size: 12px; letter-spacing: 1.5px; padding: 5px 9px; border-radius: 7px; color: #7bf7df; background: #45f3d21a; }
  header p { max-width: 46ch; margin: 10px 0 22px; color: #c7def1; font-size: 16px; }
  .art { position: absolute; z-index: -1; width: 46%; right: 0; top: 50%; transform: translateY(-50%); }
  .bar, .heading, .actions { flex-wrap: wrap; }
  .icon { flex: none; width: 20px; height: 20px; }
  button {
    display: inline-flex; justify-content: center; align-items: center; gap: 8px;
    font: inherit; font-weight: 600; font-size: 14px; border-radius: 10px;
    min-height: 38px; padding: 7px 13px; cursor: pointer; color: var(--blue);
    border: 1px solid transparent; background: color-mix(in srgb, var(--blue) 10%, var(--surface));
    transition: box-shadow .15s, background .15s;
  }
  header button { min-height: 46px; padding: 10px 18px; font-size: 15px; background: #ffffff09; border-color: #ffffff55; color: white; }
  #scan { background: #54ebcf; color: #062f3d; border-color: transparent; }
  #zha[aria-expanded=true] { background: #ffffff24; border-color: #89cfed; }
  .danger { color: var(--red); border-color: currentColor; background: transparent; }
  button:disabled { opacity: .65; cursor: default; }
  .danger:disabled { color: var(--muted); border-color: var(--line); }
  button:hover:enabled { box-shadow: inset 0 0 0 1px currentColor; }
  :focus-visible { outline: 3px solid #369cff; outline-offset: 2px; }
  section, details { border: 1px solid var(--line); border-radius: 18px; background: var(--surface); box-shadow: 0 4px 14px #071b3506; }
  .heading { justify-content: space-between; padding: 19px 24px; }
  h2 { font-size: 19px; line-height: 1.4; }
  h2 .icon, .status .icon { color: var(--blue); width: 23px; height: 23px; }
  h2 span { color: var(--muted); font-size: 14px; font-weight: 500; }
  .steps { list-style: none; display: grid; grid-template-columns: repeat(3, 1fr); gap: 28px; padding: 4px 24px 26px; }
  .steps li { display: grid; grid-template-columns: auto 1fr; align-content: start; gap: 4px 14px; }
  .steps .icon { grid-row: span 2; width: 44px; height: 44px; padding: 10px; border-radius: 14px; color: var(--blue); background: color-mix(in srgb, currentColor 12%, transparent); }
  .steps li:nth-child(2) .icon { color: var(--gold); }
  .steps li:nth-child(3) .icon { color: var(--teal); }
  h3 { font-size: 16px; }
  label, .steps p, .note, .empty, .warning, summary, .status { font-size: 14px; color: var(--muted); }
  .note { padding: 0 24px 18px; }
  .empty { padding: 20px 24px 30px; text-align: center; }
  .warning, .status { padding: 14px 20px; border-radius: 12px; color: var(--ink); overflow-wrap: anywhere; }
  .warning { background: color-mix(in srgb, #ffba36 12%, var(--surface)); }
  .warning .icon { color: var(--gold); }
  .status { background: color-mix(in srgb, var(--blue) 9%, var(--surface)); }
  .status.error { background: color-mix(in srgb, var(--red) 10%, var(--surface)); }
  .error .icon { color: var(--red); }
  @media (prefers-reduced-motion: no-preference) { .busy .icon { animation: spin 1.2s linear infinite; } }
  @keyframes spin { to { transform: rotate(360deg); } }
  label, input, summary { cursor: pointer; }
  input { margin: 0; width: 18px; height: 18px; accent-color: var(--blue); }
  table { width: 100%; border-spacing: 0; text-align: left; font-size: 14px; }
  th, td { padding: 14px 12px; border-top: 1px solid var(--line); }
  :is(th,td):first-child { padding-left: 24px; }
  :is(th,td):last-child { padding-right: 24px; text-align: right; }
  th { font-weight: 500; color: var(--muted); background: color-mix(in srgb, var(--ink) 3%, transparent); font-size: 13px; padding-block: 10px; }
  tbody tr:last-child td:first-child { border-bottom-left-radius: 18px; }
  tbody tr:last-child td:last-child { border-bottom-right-radius: 18px; }
  tr.selected { background: color-mix(in srgb, var(--gold) 10%, transparent); }
  td.name { overflow-wrap: anywhere; }
  code { font: 600 14px ui-monospace, Consolas, monospace; }
  .signal { gap: 6px; white-space: nowrap; font-variant-numeric: tabular-nums; }
  .signal svg { color: var(--teal); }
  .actions { justify-content: end; gap: 8px; }
  .badge { display: inline-block; font-size: 12px; font-weight: 600; color: var(--muted); padding: 4px 10px; border-radius: 20px; background: color-mix(in srgb, currentColor 10%, transparent); white-space: nowrap; }
  .badge.new { color: var(--teal); }
  .badge.known { color: var(--blue); }
  summary { padding: 14px 22px; font-weight: 600; }
  pre { margin: 0 12px 12px; border-radius: 10px; padding: 16px; background: #0b1e32; color: #d3e8fa; font: 13px/1.6 ui-monospace, Consolas, monospace; white-space: pre-wrap; overflow-wrap: anywhere; }
  @container (max-width: 930px) {
    main { padding: 18px; gap: 14px; }
    .steps { grid-template-columns: 1fr; gap: 18px; }
    header { padding: 26px; }
    header p { max-width: 60%; }
    .art { width: 40%; }
    td, th { padding-inline: 6px; }
    .actions button { padding-inline: 10px; }
  }
  @container (max-width: 800px) {
    main { padding: 12px; gap: 12px; }
    .heading, .warning, .status { padding: 16px; }
    .steps, .note { padding-inline: 16px; }
    h2 { font-size: 17px; }
    table, tbody { display: block; }
    thead { position: absolute; clip-path: inset(50%); height: 1px; width: 1px; overflow: hidden; }
    tbody tr { display: flex; gap: 10px 18px; flex-wrap: wrap; align-items: center; padding: 16px; border-top: 1px solid var(--line); }
    tbody tr:last-child { border-radius: 0 0 18px 18px; }
    tbody tr td, tbody tr td:first-child, tbody tr td:last-child { padding: 0; border: 0; }
    td:first-child, td:last-child { width: 100%; }
    .channel::before { content: 'Канал '; color: var(--muted); }
    .actions button { flex: 1 1 auto; min-height: 44px; }
  }
  @container (max-width: 620px) {
    header { padding: 20px; border-radius: 17px; }
    h1 { font-size: 27px; gap: 10px; }
    header p { max-width: 100%; font-size: 14px; margin: 16px 0; }
    .art { width: 158px; right: -30px; top: 35px; }
    .bar button { padding: 9px 7px; font-size: 14px; flex: 1 1 auto; gap: 6px; }
    .warning { align-items: start; }
  }
  @container (max-width: 385px) { .art { display: none; } .bar button { width: 100%; } }
`;

const ICONS = {
  scan: '<circle cx="12" cy="12" r="9"/><path d="M12 12l6.4-6.4M12 7a5 5 0 1 0 5 5"/>',
  network: '<circle cx="12" cy="5" r="3"/><circle cx="5" cy="18" r="3"/><circle cx="19" cy="18" r="3"/><path d="M12 8v4M5 15v-3h14v3"/>',
  bulb: '<path d="M9 17c0-3-4-3-4-8a7 7 0 0 1 14 0c0 5-4 5-4 8zM10 21h4M12 17v-5l-2-2m2 2 2-2"/>',
  color: '<path d="M12 3a9 9 0 1 0 0 18c2 0 3-2 2-3.5S14 14 16 14h2a3 3 0 0 0 3-3c0-4-4-8-9-8Z"/><circle cx="7" cy="11" r="1"/><circle cx="11" cy="7.5" r="1"/><circle cx="16" cy="9" r="1"/>',
  unlink: '<path d="M8 10l-3 3a4.25 4.25 0 0 0 6 6l3-3m-4-8 3-3a4.25 4.25 0 0 1 6 6l-3 3M3 4l3 3M18 17l3 3"/>',
  warning: '<path d="M10.3 4a2 2 0 0 1 3.4 0l8 14a2 2 0 0 1-1.7 3H4a2 2 0 0 1-1.7-3zM12 10v4m0 3v.1"/>',
  info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5m0-9v.1"/>',
  busy: '<path d="M21 12a9 9 0 1 1-9-9"/>',
};

function icon(name) {
  return `<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICONS[name]}</svg>`;
}

const ILLUSTRATION = `
  <svg class="art" viewBox="0 0 480 244" aria-hidden="true">
    <defs>
      <radialGradient id="light"><stop stop-color="#ffc65b" stop-opacity=".48"/><stop offset="1" stop-color="#ffbd4e" stop-opacity="0"/></radialGradient>
      <linearGradient id="glass" x2=".5" y2="1"><stop stop-color="#fff6a8"/><stop offset="1" stop-color="#ffad36"/></linearGradient>
      <linearGradient id="orbit"><stop stop-color="#38aaff"/><stop offset="1" stop-color="#42f3d0"/></linearGradient>
    </defs>
    <g transform="translate(274 122)" fill="none">
      <g stroke="#72dbff" opacity=".18">
        <circle r="108"/><circle r="146"/><circle r="186" stroke-dasharray="2 7"/>
        <ellipse rx="236" ry="53" transform="rotate(-19)"/>
      </g>
      <circle r="96" fill="url(#light)"/>
      <circle cx="-108" r="5" fill="#4de8cc"/><circle cx="-108" r="11" stroke="#4de8cc" opacity=".5"/>
      <circle cx="120" cy="-83" r="4" fill="#7bc9ff"/><circle cx="144" cy="24" r="5" fill="#ffe391"/>
      <circle cx="-165" cy="86" r="3" fill="#7bc9ff"/>
      <path d="M-44 57A72 72 0 1 1 48 54" stroke="url(#orbit)" stroke-width="13" stroke-linecap="round"/>
      <path d="M34 66l6-38 32 32z" fill="#42f3d0"/>
      <path d="M-18 25C-18 15-37 10-37-14a37 37 0 1 1 74 0C37 10 18 15 18 25Z" fill="url(#glass)"/>
      <path d="M-14-12L0 2l14-14M0 2v23" stroke="#112f51" stroke-width="8" stroke-linecap="round"/>
      <path d="M-14 38h28M-7 54H7" stroke="#effaff" stroke-width="10" stroke-linecap="round"/>
    </g>
  </svg>`;

function signal(rssi) {
  if (!Number.isFinite(rssi) || rssi === 0) return "—";
  const bars = [-100, -80, -65, -50].map((threshold, i) =>
    `<rect x="${1 + i * 5}" y="${14 - i * 4}" width="3.5" height="${4 + i * 4}" rx="1" opacity="${rssi >= threshold ? 1 : 0.2}"/>`
  );
  return `<span class="signal"><svg width="20" height="20" fill="currentColor" aria-hidden="true">${bars.join("")}</svg>${rssi} дБм</span>`;
}

function escapeText(value) {
  return String(value).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

function usesColorIdentify(device) {
  return String(device.manufacturer || "").trim().toLowerCase() === "haipaitech" &&
    String(device.model || "").trim().toLowerCase() === "vivi zlight";
}

class TouchlinkPanel extends HTMLElement {
  constructor() {
    super();
    this._hass = null;
    this._devices = null;
    this._zhaDevices = null;
    this._showKnown = false;
    this._identified = null;
    this._busy = false;
    this._status = "";
    this._statusError = false;
    this.attachShadow({ mode: "open" });
  }

  set hass(hass) {
    this._hass = hass;
    if (!this._rendered) this._render();
  }

  set panel(panel) {
    this._panel = panel;
  }

  _setStatus(text, isError = false) {
    this._status = text;
    this._statusError = isError;
    this._render();
  }

  async _call(type, extra = {}) {
    if (this._busy) return null;
    this._busy = true;
    this._render();
    try {
      const res = await this._hass.callWS({ type, ...extra });
      return res;
    } catch (err) {
      this._setStatus(err.message || String(err), true);
      return null;
    } finally {
      this._busy = false;
      this._render();
    }
  }

  async _scan() {
    this._identified = null;
    this._devices = null;
    this._diag = null;
    this._zhaDevices = null;
    this._showKnown = false;
    this._setStatus("Сканирую каналы 11–26…");
    const res = await this._call("touchlink/scan");
    if (res) {
      this._devices = res.devices || [];
      this._diag = res.diag || null;
      this._setStatus("");
    }
  }

  async _loadZhaDevices() {
    this._identified = null;
    if (this._zhaDevices !== null) {
      this._zhaDevices = null;
      this._setStatus("");
      return;
    }
    this._setStatus("Загружаю устройства ZHA…");
    this._diag = null;
    const res = await this._call("touchlink/devices");
    if (res) {
      this._zhaDevices = res.devices || [];
      this._zhaChannel = res.channel;
      this._setStatus(`Устройств ZHA: ${this._zhaDevices.length}`);
    }
  }

  async _identifyZha(dev) {
    this._identified = null;
    this._diag = null;
    this._setStatus(`Запрашиваю индикацию через ZHA на ${dev.extended_address}…`);
    const res = await this._call("touchlink/identify_zha", {
      extended_address: dev.extended_address,
    });
    if (res) {
      this._diag = res.diag || null;
      const command = res.command || "Identify";
      this._setStatus(
        res.zcl_confirmed
          ? `${dev.extended_address} ответило на ${command} через ZHA. Проверьте реакцию устройства.`
          : `Команда ${command} отправлена через ZHA на ${dev.extended_address}, ответа ZCL нет.`
      );
    }
  }

  async _identify(dev) {
    this._identified = null;
    this._diag = null;
    this._setStatus(`Отправляю Identify на ${dev.extended_address}…`);
    const res = await this._call("touchlink/identify", {
      extended_address: dev.extended_address,
      channel: dev.channel,
    });
    if (res) {
      this._diag = res.diag || null;
      if (res.delivery_confirmed) this._identified = dev;
      this._setStatus(
        res.delivery_confirmed
          ? `Координатор подтвердил передачу Identify на ${dev.extended_address}. Если устройство не мигнуло, не отвязывайте его.`
          : `Передача Identify на ${dev.extended_address} не подтверждена. Сброс недоступен.`
      );
    }
  }

  async _colorIdentify(dev) {
    this._identified = null;
    this._diag = null;
    this._setStatus(`Запрашиваю красный цвет на ${dev.extended_address}…`);
    const res = await this._call("touchlink/color_identify", dev);
    if (res) {
      this._diag = res.diag || null;
      if (res.zcl_status != null && res.zcl_status !== 0) {
        const code = res.zcl_status.toString(16).toUpperCase().padStart(2, "0");
        this._setStatus(`Устройство ${dev.extended_address} отклонило смену цвета (ZCL 0x${code}). Сброс недоступен.`, true);
        return;
      }
      if (res.delivery_confirmed !== true) {
        this._setStatus(`Передача команды смены цвета на ${dev.extended_address} не подтверждена. Сброс недоступен.`, true);
        return;
      }
      this._identified = { ...dev, method: "color" };
      const report = res.zcl_status === 0
        ? `Устройство ${dev.extended_address} ответило на смену цвета (ZCL SUCCESS).`
        : `Координатор передал команду на ${dev.extended_address}, но ответа ZCL нет.`;
      this._setStatus(`${report} Если лампа не стала красной, не отвязывайте её.`);
    }
  }

  async _reset(dev) {
    if (!this._canReset(dev)) return;
    const question = this._identified.method === "color"
      ? "Стала красной именно выбранная лампа"
      : "Мигнуло именно выбранное устройство";
    const ok = window.confirm(
      `${question} ${dev.extended_address} на канале ${dev.channel}?\n\n` +
        `Подтвердите необратимый сброс только в этом случае. Устройство покинет сеть.`
    );
    if (!ok) return;
    this._identified = null;
    this._diag = null;
    this._setStatus(`Отвязываю ${dev.extended_address}…`);
    const res = await this._call("touchlink/factory_reset", {
      extended_address: dev.extended_address,
      channel: dev.channel,
    });
    if (res) {
      this._diag = res.diag || null;
      this._setStatus(`Команда сброса отправлена на ${dev.extended_address}. Повторите поиск и проверьте статус factory-new перед подключением к ZHA.`);
    }
  }

  _canReset(dev) {
    return !this._busy && this._identified?.extended_address === dev.extended_address &&
      this._identified.channel === dev.channel;
  }

  _render() {
    this._rendered = true;
    const disabled = this._busy ? "disabled" : "";
    const zhaOpen = this._zhaDevices !== null;
    const knownCount = (this._devices || []).filter((d) => d.in_zha).length;
    const visible = (this._devices || []).filter((d) => this._showKnown || !d.in_zha);
    const rows = visible
      .map(
        (d) => `
        <tr class="${this._canReset(d) ? "selected" : ""}">
          <td><code>${d.extended_address}</code></td>
          <td class="channel">${d.channel}</td>
          <td>${signal(d.rssi)}</td>
          <td>${d.factory_new ? '<span class="badge new">factory-new</span>' : '<span class="badge">В сети</span>'}
              ${d.in_zha ? '<span class="badge known">Известно ZHA</span>' : ""}</td>
          <td><div class="actions">
            <button data-act="identify" data-ext="${d.extended_address}" data-ch="${d.channel}" ${disabled}>${icon("bulb")}Мигнуть${d.in_zha ? " (Touchlink)" : ""}</button>
            ${d.in_zha === false ? `<button data-act="color" data-ext="${d.extended_address}" data-ch="${d.channel}" title="Экспериментальная команда: установить красный цвет без автоматического возврата" ${disabled}>${icon("color")}Изменить цвет</button>` : ""}
            <button class="danger" data-act="reset" data-ext="${d.extended_address}" data-ch="${d.channel}" ${this._canReset(d) ? "" : "disabled"}>${icon("unlink")}Отвязать…</button>
          </div></td>
        </tr>`
      )
      .join("");

    const zhaRows = (this._zhaDevices || [])
      .map(
        (d) => {
          const colorIdentify = d.can_color_identify === true;
          return `
        <tr>
          <td><code>${d.extended_address}</code></td>
          <td class="name">${escapeText(d.name || d.manufacturer || "—")}${d.model && !d.name?.includes(d.model) ? ` ${escapeText(d.model)}` : ""}</td>
          <td><div class="actions">
            ${d.can_identify ? `<button data-act="identify-zha" data-ext="${d.extended_address}" ${disabled}>${icon("bulb")}${colorIdentify ? "Сменить цвет (ZHA)" : "Мигнуть (ZHA)"}</button>` : '<span class="badge">Нет Identify</span>'}
          </div></td>
        </tr>`
        }
      )
      .join("");

    const zhaBlock = zhaOpen ? `
      <section>
        <div class="heading"><h2>${icon("network")}Устройства ZHA</h2>
          ${this._zhaChannel ? `<span class="badge known">Канал ${this._zhaChannel}</span>` : ""}</div>
        ${zhaRows ? `
          <p class="note">Проверка через сеть ZHA без смены канала. Отвязка здесь недоступна.</p>
          <table aria-label="Устройства ZHA">
            <thead><tr><th>Адрес IEEE</th><th>Устройство</th><th>Проверка</th></tr></thead>
            <tbody>${zhaRows}</tbody>
          </table>` : '<p class="empty">В ZHA нет устройств с доступным адресом IEEE.</p>'}
      </section>` : "";

    const results = this._devices !== null ? `
      <section>
        <div class="heading">
          <h2>${icon("scan")}Результаты поиска <span>${visible.length} из ${this._devices.length}</span></h2>
          ${knownCount ? `<label><input type="checkbox" id="known" ${this._showKnown ? "checked" : ""} ${disabled}>Показать известные ZHA (${knownCount})</label>` : ""}
        </div>
        ${rows ? `
          <table aria-label="Результаты поиска Touchlink">
            <thead><tr><th>Адрес IEEE</th><th>Канал</th><th>Сигнал</th><th>Состояние</th><th>Действия</th></tr></thead>
            <tbody>${rows}</tbody>
          </table>` : `<p class="empty">${knownCount
            ? "Все ответившие устройства уже известны ZHA. Включите флажок, чтобы увидеть их."
            : "Нет ответов Touchlink. Проверьте питание и поднесите устройство ближе к координатору."}</p>`}
      </section>` : "";

    const start = !results && !zhaOpen ? `
      <section>
        <div class="heading"><h2>Как вернуть устройство в ZHA</h2></div>
        <ol class="steps">
          <li>${icon("scan")}<h3>1. Найдите устройство</h3><p>Подайте питание, поднесите устройство к координатору и нажмите «Сканировать».</p></li>
          <li>${icon("bulb")}<h3>2. Проверьте адрес</h3><p>Нажмите «Мигнуть» или «Изменить цвет». Убедитесь, что отреагировало именно выбранное устройство.</p></li>
          <li>${icon("network")}<h3>3. Подключите заново</h3><p>После отвязки добавьте устройство в ZHA. Для factory-new сброс не нужен.</p></li>
        </ol>
      </section>` : "";

    const statusIcon = this._statusError ? "warning" : this._busy ? "busy" : "info";
    const diagOpen = this.shadowRoot.querySelector("details")?.open;

    this.shadowRoot.innerHTML = `
      <style>${STYLE}</style>
      <main>
        <header>
          ${ILLUSTRATION}
          <h1>Touchlink <small>ZLL</small></h1>
          <p>Поиск и отвязка Zigbee-устройств без доступа к старому шлюзу. Отключать ZHA не нужно.</p>
          <div class="bar">
            <button id="scan" ${disabled}>${icon("scan")}Сканировать</button>
            <button id="zha" aria-expanded="${zhaOpen}" ${disabled}>${icon("network")}${zhaOpen ? "Скрыть список ZHA" : "Устройства ZHA"}</button>
          </div>
        </header>
        ${this._status ? `<div role="status" class="status ${this._statusError ? "error" : this._busy ? "busy" : ""}">${icon(statusIcon)}<span>${escapeText(this._status)}</span></div>` : ""}
        ${start}
        ${results}
        ${!zhaOpen || results ? `<div class="warning">${icon("warning")}<span><strong>Сброс необратим.</strong> Не отвязывайте устройство без видимой реакции на последнюю проверку. Работайте с устройствами по одному.</span></div>` : ""}
        ${zhaBlock}
        ${this._diag?.length ? `<details ${diagOpen ? "open" : ""}><summary>Диагностика</summary><pre class="diag">${this._diag.map(escapeText).join("\n")}</pre></details>` : ""}
      </main>
    `;

    this.shadowRoot.getElementById("scan").addEventListener("click", () => this._scan());
    this.shadowRoot.getElementById("zha").addEventListener("click", () => this._loadZhaDevices());
    this.shadowRoot.getElementById("known")?.addEventListener("change", (event) => {
      this._showKnown = event.target.checked;
      this._identified = null;
      this._render();
    });
    this.shadowRoot.querySelectorAll("button[data-act]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const dev = { extended_address: btn.dataset.ext, channel: Number(btn.dataset.ch) };
        if (btn.dataset.act === "identify") this._identify(dev);
        else if (btn.dataset.act === "color") this._colorIdentify(dev);
        else if (btn.dataset.act === "identify-zha") this._identifyZha(dev);
        else if (btn.dataset.act === "reset") this._reset(dev);
      });
    });
  }
}

if (!customElements.get("touchlink-panel")) {
  customElements.define("touchlink-panel", TouchlinkPanel);
}
