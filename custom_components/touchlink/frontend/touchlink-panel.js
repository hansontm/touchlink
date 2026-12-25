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

function escapeText(value) {
  return String(value).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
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
      this._setStatus(`Ответов Touchlink: ${this._devices.length}`);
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
    this._setStatus(`Отправляю Identify через ZHA на ${dev.extended_address}…`);
    const res = await this._call("touchlink/identify_zha", {
      extended_address: dev.extended_address,
    });
    if (res) {
      this._diag = res.diag || null;
      this._setStatus(
        res.zcl_confirmed
          ? `${dev.extended_address} ответило на Identify через ZHA. Проверьте реакцию устройства.`
          : `Identify через ZHA отправлен на ${dev.extended_address}, ответа ZCL нет.`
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
    const knownCount = (this._devices || []).filter((d) => d.in_zha).length;
    const rows = (this._devices || [])
      .filter((d) => this._showKnown || !d.in_zha)
      .map(
        (d) => `
        <tr>
          <td><code>${d.extended_address}</code></td>
          <td>${d.channel}</td>
          <td>${d.rssi} dBm</td>
          <td>${d.factory_new ? '<span class="badge new">factory-new</span>' : '<span class="badge">в сети</span>'}
              ${d.in_zha ? '<span class="badge">известно ZHA</span>' : ""}</td>
          <td class="actions">
            <button data-act="identify" data-ext="${d.extended_address}" data-ch="${d.channel}" ${this._busy ? "disabled" : ""}>Мигнуть${d.in_zha ? " (Touchlink)" : ""}</button>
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
          <td>${escapeText(d.name || d.manufacturer || "—")}${d.model && !d.name?.includes(d.model) ? ` <span class="badge">${escapeText(d.model)}</span>` : ""}</td>
          <td>${d.channel}</td>
          <td class="actions">
            ${d.can_identify ? `<button data-act="identify-zha" data-ext="${d.extended_address}" ${this._busy ? "disabled" : ""}>Мигнуть (ZHA)</button>` : '<span class="badge">Нет Identify</span>'}
          </td>
        </tr>`
      )
      .join("");

    const zhaBlock =
      this._zhaDevices?.length
        ? `<h2 class="sub">Устройства в сети ZHA (канал ${this._zhaChannel})</h2>
           <p class="warn">Обычный Identify через ZHA без смены канала. Эта проверка не разрешает сброс.</p>
           <table>
             <thead><tr><th>Адрес</th><th>Устройство</th><th>Канал</th><th></th></tr></thead>
             <tbody>${zhaRows}</tbody>
           </table>`
        : this._zhaDevices !== null
        ? `<p class="empty">ZHA не вернула устройств с доступным IEEE.</p>`
        : "";

    const diagBlock =
      this._diag && this._diag.length
        ? `<pre class="diag">${this._diag.map(escapeText).join("\n")}</pre>`
        : "";

    const body =
      this._devices === null
        ? (this._zhaDevices === null ? `<p class="empty">Нажмите «Сканировать», чтобы найти устройства Touchlink рядом с координатором.</p>` : "")
        : this._devices.length === 0
        ? `<p class="empty">Ответов Touchlink нет. Поднесите устройство к координатору и повторите сканирование.</p>`
        : !rows
        ? `<p class="empty">Все ответившие устройства уже известны ZHA.</p>`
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
        <button id="zha" ${this._busy ? "disabled" : ""}>${this._zhaDevices === null ? "Устройства ZHA" : "Скрыть список ZHA"}</button>
        ${knownCount ? `<label><input type="checkbox" id="known" ${this._showKnown ? "checked" : ""} ${this._busy ? "disabled" : ""}>Показать в скане известные ZHA (${knownCount})</label>` : ""}
        <span role="status" class="status ${this._statusError ? "error" : ""}">${escapeText(this._status)}</span>
      </div>
      ${body}
      ${zhaBlock}
      ${diagBlock}
      <p class="warn">Сначала нажмите «Мигнуть» и убедитесь, что реагирует именно то устройство. Отвязывайте по одному: отвязали → привязали в ZHA → следующее.</p>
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
        else if (btn.dataset.act === "identify-zha") this._identifyZha(dev);
        else if (btn.dataset.act === "reset") this._reset(dev);
      });
    });
  }
}

if (!customElements.get("touchlink-panel")) {
  customElements.define("touchlink-panel", TouchlinkPanel);
}
