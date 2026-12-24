/* Touchlink (ZLL) sidebar panel for Home Assistant. No build step, vanilla web component. */

const STYLE = `
  :host { display: block; padding: 16px; max-width: 1100px; margin: 0 auto; }
  h1 { font-size: 1.5rem; font-weight: 600; margin: 0 0 4px; }
  .lead { color: var(--secondary-text-color); margin: 0 0 16px; max-width: 70ch; }
  .bar { display: flex; gap: 12px; align-items: center; margin-bottom: 16px; flex-wrap: wrap; }
  button {
    font: inherit; border-radius: 6px; border: 1px solid var(--divider-color);
    background: var(--card-background-color); color: var(--primary-text-color);
    padding: 8px 14px; cursor: pointer;
  }
  button.primary { background: var(--primary-color); color: var(--text-primary-color, #fff); border-color: var(--primary-color); }
  button.danger { color: var(--error-color); border-color: var(--error-color); }
  button:disabled { opacity: 0.5; cursor: default; }
  .status { color: var(--secondary-text-color); font-size: 0.9rem; }
  .status.error { color: var(--error-color); }
  table { width: 100%; border-collapse: collapse; background: var(--card-background-color); border-radius: 8px; overflow: hidden; }
  th, td { text-align: left; padding: 10px 12px; border-bottom: 1px solid var(--divider-color); font-size: 0.92rem; }
  th { color: var(--secondary-text-color); font-weight: 500; }
  code { font-family: ui-monospace, Consolas, monospace; }
  .actions { display: flex; gap: 8px; flex-wrap: wrap; }
  .badge { font-size: 0.78rem; padding: 2px 8px; border-radius: 999px; border: 1px solid var(--divider-color); white-space: nowrap; }
  .badge.new { border-color: var(--success-color, #2e7d32); color: var(--success-color, #2e7d32); }
  .empty { color: var(--secondary-text-color); padding: 24px 0; }
  .warn { font-size: 0.88rem; color: var(--secondary-text-color); margin-top: 16px; max-width: 75ch; }
  .sub { font-size: 1.05rem; font-weight: 600; margin: 20px 0 4px; }
  .diag { font-size: 0.8rem; color: var(--secondary-text-color); background: var(--card-background-color); border: 1px solid var(--divider-color); border-radius: 6px; padding: 10px 12px; overflow-x: auto; white-space: pre-wrap; }
  @media (max-width: 640px) { table { display: block; overflow-x: auto; } }
`;

class TouchlinkPanel extends HTMLElement {
  constructor() {
    super();
    this._hass = null;
    this._devices = null;
    this._zhaDevices = null;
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
    this._setStatus("Сканирую каналы 11–26…");
    const res = await this._call("touchlink/scan");
    if (res) {
      this._devices = res.devices || [];
      this._diag = res.diag || null;
      this._setStatus(`Найдено устройств: ${this._devices.length}`);
      if (this._devices.length === 0) await this._loadZhaDevices();
    }
  }

  async _loadZhaDevices() {
    const res = await this._call("touchlink/devices");
    if (res) {
      this._zhaDevices = res.devices || [];
      this._zhaChannel = res.channel;
      if (this._devices && this._devices.length === 0) {
        this._setStatus(`Сканирование не нашло устройств. Устройств в сети ZHA: ${this._zhaDevices.length}`);
      }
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
          ? `Identify доставлен на ${dev.extended_address}. Проверьте, что мигнуло нужное устройство.`
          : `Identify отправлен на ${dev.extended_address}, подтверждения доставки нет. Reset не запускайте.`
      );
    }
  }

  async _reset(dev) {
    if (!this._canReset(dev)) return;
    const ok = window.confirm(
      `Мигнуло именно выбранное устройство ${dev.extended_address} на канале ${dev.channel}?\n\n` +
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
      this._setStatus(`Команда reset отправлена на ${dev.extended_address}. Проверьте scan и привяжите устройство в ZHA.`);
    }
  }

  _canReset(dev) {
    return !this._busy && this._identified?.extended_address === dev.extended_address &&
      this._identified.channel === dev.channel;
  }

  _render() {
    this._rendered = true;
    const rows = (this._devices || [])
      .map(
        (d) => `
        <tr>
          <td><code>${d.extended_address}</code></td>
          <td>${d.channel}</td>
          <td>${d.rssi} dBm</td>
          <td>${d.factory_new ? '<span class="badge new">factory-new</span>' : '<span class="badge">в сети</span>'}</td>
          <td class="actions">
            <button data-act="identify" data-ext="${d.extended_address}" data-ch="${d.channel}" ${this._busy ? "disabled" : ""}>Мигнуть</button>
            <button class="danger" data-act="reset" data-ext="${d.extended_address}" data-ch="${d.channel}" ${this._canReset(d) ? "" : "disabled"}>Отвязать…</button>
          </td>
        </tr>`
      )
      .join("");

    const zhaRows = (this._zhaDevices || [])
      .map(
        (d) => `
        <tr>
          <td><code>${d.extended_address}</code></td>
          <td>${d.name || "—"}${d.model ? ` <span class="badge">${d.model}</span>` : ""}</td>
          <td>${d.channel}</td>
          <td class="actions">
            <button data-act="identify" data-ext="${d.extended_address}" data-ch="${d.channel}" ${this._busy ? "disabled" : ""}>Мигнуть</button>
          </td>
        </tr>`
      )
      .join("");

    const zhaBlock =
      this._zhaDevices && this._zhaDevices.length
        ? `<h2 class="sub">Устройства в сети ZHA (канал ${this._zhaChannel})</h2>
           <p class="warn">В списке ZHA доступна только проверка Identify. Для сброса нужен ответ на сканирование Touchlink.</p>
           <table>
             <thead><tr><th>Адрес</th><th>Устройство</th><th>Канал</th><th></th></tr></thead>
             <tbody>${zhaRows}</tbody>
           </table>`
        : "";

    const diagBlock =
      this._diag && this._diag.length
        ? `<pre class="diag">${this._diag.map((l) => String(l).replace(/</g, "&lt;")).join("\n")}</pre>`
        : "";

    const body =
      this._devices === null
        ? `<p class="empty">Нажмите «Сканировать», чтобы найти устройства Touchlink рядом с координатором.</p>`
        : this._devices.length === 0
        ? `<p class="empty">Ответов Touchlink нет. Поднесите устройство к координатору и повторите сканирование.</p>`
        : `<table>
             <thead><tr><th>Адрес</th><th>Канал</th><th>Сигнал</th><th>Состояние</th><th></th></tr></thead>
             <tbody>${rows}</tbody>
           </table>`;

    this.shadowRoot.innerHTML = `
      <style>${STYLE}</style>
      <h1>Touchlink (ZLL)</h1>
      <p class="lead">Сканирование ничего не меняет. «Мигнуть» проверяет, что адрес относится к нужному устройству. «Отвязать» необратимо сбрасывает одно устройство в factory-new, после чего привяжите его в ZHA обычным способом.</p>
      <div class="bar">
        <button class="primary" id="scan" ${this._busy ? "disabled" : ""}>Сканировать</button>
        <button id="zha" ${this._busy ? "disabled" : ""}>Устройства ZHA</button>
        <span class="status ${this._statusError ? "error" : ""}">${this._status}</span>
      </div>
      ${body}
      ${zhaBlock}
      ${diagBlock}
      <p class="warn">Сначала нажмите «Мигнуть» и убедитесь, что реагирует именно то устройство. Отвязывайте по одному: отвязали → привязали в ZHA → следующее.</p>
    `;

    this.shadowRoot.getElementById("scan").addEventListener("click", () => this._scan());
    this.shadowRoot.getElementById("zha").addEventListener("click", () => this._loadZhaDevices());
    this.shadowRoot.querySelectorAll("button[data-act]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const dev = { extended_address: btn.dataset.ext, channel: Number(btn.dataset.ch) };
        if (btn.dataset.act === "identify") this._identify(dev);
        else this._reset(dev);
      });
    });
  }
}

if (!customElements.get("touchlink-panel")) {
  customElements.define("touchlink-panel", TouchlinkPanel);
}
