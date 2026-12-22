from __future__ import annotations

import json
import os
import socket
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PORT = 8080


def load_env(env_path: Path = Path(".env")) -> dict[str, str]:
    env = dict(os.environ)
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    return env


ENV = load_env()
SUPABASE_URL = ENV.get("SUPABASE_URL", "").rstrip("/")
SUPABASE_SECRET_KEY = ENV.get("SUPABASE_SECRET_KEY", "")


def get_local_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


def supabase_headers(extra: dict[str, str] | None = None) -> dict[str, str]:
    headers = {
        "apikey": SUPABASE_SECRET_KEY,
        "Authorization": f"Bearer {SUPABASE_SECRET_KEY}",
        "Accept": "application/json",
    }
    if extra:
        headers.update(extra)
    return headers


def fetch_product_supabase(barcode: str) -> dict | None:
    params = urllib.parse.urlencode(
        {
            "barcode": f"eq.{barcode}",
            "select": "barcode,name,price,category",
        }
    )
    url = f"{SUPABASE_URL}/rest/v1/products?{params}"
    req = urllib.request.Request(url, headers=supabase_headers(), method="GET")
    with urllib.request.urlopen(req, timeout=6) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return data[0] if data else None


def suggest_name_openfoodfacts(barcode: str) -> str:
    url = f"https://world.openfoodfacts.org/api/v2/product/{urllib.parse.quote(barcode)}.json?fields=product_name,brands"
    req = urllib.request.Request(url, headers={"User-Agent": "POSAlmacenLoader/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=2.5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if data.get("status") == 1:
            prod = data.get("product") or {}
            name = (prod.get("product_name") or "").strip()
            brand = (prod.get("brands") or "").split(",")[0].strip()
            if name and brand and brand.lower() not in name.lower():
                return f"{name} {brand}"
            return name
    except Exception:
        pass
    return ""


def upsert_product_supabase(barcode: str, name: str, price: float, category: str) -> dict:
    url = f"{SUPABASE_URL}/rest/v1/products?on_conflict=barcode"
    payload = json.dumps(
        {
            "barcode": barcode,
            "name": name,
            "price": round(price, 2),
            "category": category.lower(),
        }
    ).encode("utf-8")
    headers = supabase_headers(
        {
            "Content-Type": "application/json",
            "Prefer": "resolution=merge-duplicates,return=representation",
        }
    )
    req = urllib.request.Request(url, data=payload, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=6) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return data[0] if isinstance(data, list) and data else {}


HTML_PAGE = """<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0" />
  <title>Cargador Rápido - Almacén</title>
  <style>
    * { box-sizing: border-box; font-family: system-ui, -apple-system, sans-serif; }
    body { margin: 0; padding: 16px; background: #121417; color: #f1f5f9; }
    .container { max-width: 640px; margin: 0 auto; }
    h1 { font-size: 1.35rem; margin: 0 0 14px; display: flex; justify-content: space-between; align-items: center; }
    .badge { font-size: 0.85rem; padding: 5px 10px; border-radius: 999px; font-weight: 700; }
    .badge-idle { background: #334155; color: #cbd5e1; }
    .badge-exist { background: #0284c7; color: #fff; }
    .badge-new { background: #d97706; color: #fff; }
    .card { background: #1e293b; border-radius: 14px; padding: 16px; margin-bottom: 14px; }
    label { display: block; font-size: 0.9rem; color: #94a3b8; margin-bottom: 6px; font-weight: 600; }
    input[type="text"], input[type="number"] {
      width: 100%; padding: 14px; font-size: 1.25rem; border-radius: 10px;
      border: 2px solid #334155; background: #0f172a; color: #fff; margin-bottom: 14px;
    }
    input:focus { outline: none; border-color: #38bdf8; }
    .cats { display: grid; grid-template-columns: repeat(2, 1fr); gap: 8px; margin-bottom: 16px; }
    .cat-btn {
      padding: 12px; font-size: 1rem; font-weight: 600; border-radius: 10px;
      border: 2px solid #334155; background: #0f172a; color: #cbd5e1; cursor: pointer;
    }
    .cat-btn.active { background: #0284c7; border-color: #38bdf8; color: #fff; }
    .actions { display: flex; gap: 10px; }
    .btn-save {
      flex: 1; padding: 18px; font-size: 1.2rem; font-weight: 800; border: none;
      border-radius: 12px; background: #16a34a; color: #fff; cursor: pointer;
    }
    .btn-save:active { background: #15803d; }
    .btn-clear {
      padding: 18px 20px; font-size: 1.05rem; font-weight: 700; border: none;
      border-radius: 12px; background: #475569; color: #fff; cursor: pointer;
    }
    .toast {
      display: none; padding: 12px 14px; border-radius: 10px; margin-bottom: 14px;
      font-weight: 700; font-size: 1rem;
    }
    .toast.ok { display: block; background: #14532d; color: #bbf7d0; border: 1px solid #22c55e; }
    .toast.err { display: block; background: #7f1d1d; color: #fecaca; border: 1px solid #ef4444; }
    .history { font-size: 0.95rem; }
    .history-item {
      display: flex; justify-content: space-between; padding: 8px 0;
      border-bottom: 1px solid #334155;
    }
    .history-item:last-child { border-bottom: none; }
  </style>
</head>
<body>
  <div class="container">
    <h1>
      <span>Cargador de Precios</span>
      <span id="statusBadge" class="badge badge-idle">Listo para escanear</span>
    </h1>

    <div id="toast" class="toast"></div>

    <div class="card">
      <label for="barcode">1. Código de barras (escaneá con el Gadnic)</label>
      <input id="barcode" type="text" inputmode="numeric" autocomplete="off" placeholder="Escaneá un producto..." autofocus />

      <label for="name">2. Nombre del producto</label>
      <input id="name" type="text" autocomplete="off" placeholder="Ej: Leche La Serenísima 1L" />

      <label for="price">3. Precio ($)</label>
      <input id="price" type="number" step="0.01" inputmode="decimal" placeholder="0.00" />

      <label>4. Rubro</label>
      <div class="cats" id="cats">
        <button type="button" class="cat-btn active" data-cat="almacen">Almacén</button>
        <button type="button" class="cat-btn" data-cat="lacteos">Lácteos</button>
        <button type="button" class="cat-btn" data-cat="fiambreria">Fiambrería</button>
        <button type="button" class="cat-btn" data-cat="verduleria">Verdulería</button>
      </div>

      <div class="actions">
        <button type="button" class="btn-clear" onclick="resetForm()">Limpiar</button>
        <button type="button" class="btn-save" onclick="saveProduct()">GUARDAR EN SUPABASE</button>
      </div>
    </div>

    <div class="card">
      <label>Últimos guardados en esta sesión (<span id="count">0</span>)</label>
      <div id="history" class="history">
        <span style="color:#64748b">Todavía no cargaste productos.</span>
      </div>
    </div>
  </div>

  <script>
    const barcodeEl = document.getElementById("barcode");
    const nameEl = document.getElementById("name");
    const priceEl = document.getElementById("price");
    const badgeEl = document.getElementById("statusBadge");
    const toastEl = document.getElementById("toast");
    const historyEl = document.getElementById("history");
    const countEl = document.getElementById("count");

    let selectedCat = "almacen";
    let savedCount = 0;

    document.querySelectorAll(".cat-btn").forEach(btn => {
      btn.addEventListener("click", () => setCategory(btn.dataset.cat));
    });

    function setCategory(cat) {
      selectedCat = (cat || "almacen").toLowerCase();
      document.querySelectorAll(".cat-btn").forEach(btn => {
        btn.classList.toggle("active", btn.dataset.cat === selectedCat);
      });
    }

    function showToast(msg, isError = false) {
      toastEl.textContent = msg;
      toastEl.className = "toast " + (isError ? "err" : "ok");
    }

    function setBadge(text, cls) {
      badgeEl.textContent = text;
      badgeEl.className = "badge " + cls;
    }

    function resetForm() {
      barcodeEl.value = "";
      nameEl.value = "";
      priceEl.value = "";
      setCategory("almacen");
      setBadge("Listo para escanear", "badge-idle");
      barcodeEl.focus();
    }

    async function lookupBarcode() {
      const code = barcodeEl.value.trim();
      if (!code) return;
      setBadge("Buscando...", "badge-idle");
      try {
        const res = await fetch("/api/product?barcode=" + encodeURIComponent(code));
        const data = await res.json();
        if (!res.ok) throw new Error(data.error || "Error consultando Supabase");

        if (data.found) {
          nameEl.value = data.product.name || "";
          priceEl.value = data.product.price ?? "";
          setCategory(data.product.category || "almacen");
          setBadge("YA EXISTE (Editar precio)", "badge-exist");
          priceEl.focus();
          priceEl.select();
        } else {
          nameEl.value = data.suggested_name || "";
          priceEl.value = "";
          setCategory("almacen");
          setBadge(data.suggested_name ? "NUEVO (Nombre sugerido)" : "PRODUCTO NUEVO", "badge-new");
          if (data.suggested_name) {
            priceEl.focus();
          } else {
            nameEl.focus();
          }
        }
      } catch (err) {
        showToast("Error: " + err.message, true);
        setBadge("Error de red", "badge-new");
      }
    }

    async function saveProduct() {
      const barcode = barcodeEl.value.trim();
      const name = nameEl.value.trim();
      const price = parseFloat(String(priceEl.value).replace(",", "."));

      if (!barcode) return showToast("Falta el código de barras.", true);
      if (!name) return showToast("Falta el nombre del producto.", true);
      if (isNaN(price) || price < 0) return showToast("Ingresá un precio válido.", true);

      try {
        const res = await fetch("/api/product", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ barcode, name, price, category: selectedCat })
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.error || "No se pudo guardar");

        showToast(`Guardado: ${name} — $${price.toFixed(2)}`);
        addHistory(name, price, barcode);
        resetForm();
      } catch (err) {
        showToast("Error al guardar: " + err.message, true);
      }
    }

    function addHistory(name, price, barcode) {
      if (savedCount === 0) historyEl.innerHTML = "";
      savedCount++;
      countEl.textContent = savedCount;
      const div = document.createElement("div");
      div.className = "history-item";
      div.innerHTML = `<span><strong>${name}</strong> <small style="color:#94a3b8">(${barcode})</small></span><span>$${price.toFixed(2)}</span>`;
      historyEl.prepend(div);
    }

    barcodeEl.addEventListener("keydown", e => {
      if (e.key === "Enter") {
        e.preventDefault();
        lookupBarcode();
      }
    });
    nameEl.addEventListener("keydown", e => {
      if (e.key === "Enter") {
        e.preventDefault();
        priceEl.focus();
      }
    });
    priceEl.addEventListener("keydown", e => {
      if (e.key === "Enter") {
        e.preventDefault();
        saveProduct();
      }
    });
  </script>
</body>
</html>
"""


class Handler(BaseHTTPRequestHandler):
    def _send_json(self, status: int, data: dict) -> None:
        body = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/":
            body = HTML_PAGE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if parsed.path == "/api/product":
            qs = urllib.parse.parse_qs(parsed.query)
            barcode = (qs.get("barcode") or [""])[0].strip()
            if not barcode:
                return self._send_json(400, {"error": "Código vacío"})
            try:
                prod = fetch_product_supabase(barcode)
                if prod:
                    return self._send_json(200, {"found": True, "product": prod})
                suggested = suggest_name_openfoodfacts(barcode)
                return self._send_json(200, {"found": False, "suggested_name": suggested})
            except urllib.error.HTTPError as e:
                detail = e.read().decode("utf-8", errors="ignore")
                return self._send_json(500, {"error": f"Supabase HTTP {e.code}: {detail}"})
            except Exception as e:
                return self._send_json(500, {"error": str(e)})

        self.send_error(404)

    def do_POST(self) -> None:
        if self.path != "/api/product":
            self.send_error(404)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            barcode = str(body.get("barcode", "")).strip()
            name = str(body.get("name", "")).strip()
            price = float(body.get("price", 0))
            category = str(body.get("category", "almacen")).strip() or "almacen"

            saved = upsert_product_supabase(barcode, name, price, category)
            self._send_json(200, {"ok": True, "product": saved})
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", errors="ignore")
            self._send_json(500, {"error": f"Supabase HTTP {e.code}: {detail}"})
        except Exception as e:
            self._send_json(500, {"error": str(e)})


def main() -> None:
    if not SUPABASE_URL or not SUPABASE_SECRET_KEY:
        raise SystemExit(
            "Falta SUPABASE_URL o SUPABASE_SECRET_KEY en tu archivo .env.\n"
            "Agregá SUPABASE_SECRET_KEY con tu Secret key de Supabase (Project Settings -> API Keys)."
        )

    ip = get_local_ip()
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print(f"\nCargador Rápido activo!")
    print(f"  En esta PC:     http://127.0.0.1:{PORT}")
    print(f"  En tu tablet:   http://{ip}:{PORT}")
    print("\n(Presioná Ctrl + C para detenerlo)\n")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServidor detenido.")


if __name__ == "__main__":
    main()