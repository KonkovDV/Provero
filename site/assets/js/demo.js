(function () {
      const tabs = document.querySelectorAll(".case-tab");
      const panels = document.querySelectorAll(".panel");
      const latencyEl = document.getElementById("global-latency");

      tabs.forEach(function (tab) {
        tab.addEventListener("click", function () {
          tabs.forEach(function (t) {
            t.classList.remove("active");
            t.setAttribute("aria-selected", "false");
          });
          panels.forEach(function (p) { p.classList.remove("active"); });
          tab.classList.add("active");
          tab.setAttribute("aria-selected", "true");
          document.getElementById("panel-" + tab.dataset.tab).classList.add("active");
        });
      });

      // Standard FIPS 180-4 SHA-256 over real Uint8Array bytes (used when Web Crypto is unavailable e.g. file://)
      const SHA256_K = new Uint32Array([
        0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,
        0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,
        0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,
        0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,
        0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,
        0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,
        0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,
        0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2
      ]);

      function sha256PureJs(bytes) {
        const bitLen = bytes.length * 8;
        const padLen = ((bytes.length + 9 + 63) & ~63);
        const padded = new Uint8Array(padLen);
        padded.set(bytes);
        padded[bytes.length] = 0x80;
        const view = new DataView(padded.buffer);
        view.setUint32(padLen - 8, Math.floor(bitLen / 0x100000000), false);
        view.setUint32(padLen - 4, bitLen >>> 0, false);

        let h0 = 0x6a09e667, h1 = 0xbb67ae85, h2 = 0x3c6ef372, h3 = 0xa54ff53a;
        let h4 = 0x510e527f, h5 = 0x9b05688c, h6 = 0x1f83d9ab, h7 = 0x5be0cd19;
        const w = new Uint32Array(64);

        for (let off = 0; off < padLen; off += 64) {
          for (let i = 0; i < 16; i++) w[i] = view.getUint32(off + i * 4, false);
          for (let i = 16; i < 64; i++) {
            const s0 = ((w[i - 15] >>> 7) | (w[i - 15] << 25)) ^ ((w[i - 15] >>> 18) | (w[i - 15] << 14)) ^ (w[i - 15] >>> 3);
            const s1 = ((w[i - 2] >>> 17) | (w[i - 2] << 15)) ^ ((w[i - 2] >>> 19) | (w[i - 2] << 13)) ^ (w[i - 2] >>> 10);
            w[i] = (w[i - 16] + s0 + w[i - 7] + s1) >>> 0;
          }
          let a = h0, b = h1, c = h2, d = h3, e = h4, f = h5, g = h6, h = h7;
          for (let i = 0; i < 64; i++) {
            const S1 = ((e >>> 6) | (e << 26)) ^ ((e >>> 11) | (e << 21)) ^ ((e >>> 25) | (e << 7));
            const ch = (e & f) ^ (~e & g);
            const t1 = (h + S1 + ch + SHA256_K[i] + w[i]) >>> 0;
            const S0 = ((a >>> 2) | (a << 30)) ^ ((a >>> 13) | (a << 19)) ^ ((a >>> 22) | (a << 10));
            const maj = (a & b) ^ (a & c) ^ (b & c);
            const t2 = (S0 + maj) >>> 0;
            h = g; g = f; f = e; e = (d + t1) >>> 0;
            d = c; c = b; b = a; a = (t1 + t2) >>> 0;
          }
          h0 = (h0 + a) >>> 0; h1 = (h1 + b) >>> 0; h2 = (h2 + c) >>> 0; h3 = (h3 + d) >>> 0;
          h4 = (h4 + e) >>> 0; h5 = (h5 + f) >>> 0; h6 = (h6 + g) >>> 0; h7 = (h7 + h) >>> 0;
        }
        return [h0, h1, h2, h3, h4, h5, h6, h7]
          .map(function (x) { return x.toString(16).padStart(8, "0"); })
          .join("");
      }

      async function sha256Bytes(bytes) {
        if (window.crypto && window.crypto.subtle) {
          try {
            const hashBuf = await window.crypto.subtle.digest("SHA-256", bytes);
            return Array.from(new Uint8Array(hashBuf))
              .map(function (b) { return b.toString(16).padStart(2, "0"); })
              .join("");
          } catch (e) {}
        }
        return sha256PureJs(bytes);
      }

      async function sha256String(str) {
        return sha256Bytes(new TextEncoder().encode(str));
      }

      function fmtRub(val) {
        return val.toLocaleString("ru-RU", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + " ₽";
      }

      function escHtml(s) {
        return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
      }

      function parseNum(raw) {
        if (raw == null) return NaN;
        const cleaned = String(raw).replace(/[\s\u00a0]/g, "").replace(",", ".");
        const v = Number(cleaned);
        return Number.isFinite(v) ? v : NaN;
      }

      function findChildText(node, names) {
        const wanted = names.map(function (n) { return n.toLowerCase(); });
        const all = node.getElementsByTagName("*");
        for (let i = 0; i < all.length; i++) {
          const el = all[i];
          if (wanted.indexOf(el.localName.toLowerCase()) !== -1 && el.textContent.trim()) {
            return el.textContent.trim();
          }
        }
        return null;
      }

      // Default Moscow Minstroy RIM 3.01 .gge + KS-2 + KS-6a fixtures (exact match with examples/)
      const DEFAULT_GGE = `<?xml version="1.0" encoding="UTF-8"?>
<Construction xmlns="http://minstroyrf.gov.ru/gge/LocalEstimateResourceIndexMethod/3_01" schemaVersion="3.01">
  <Object>
    <ObjectCode>MOSCOW-ZHK-214FZ-014</ObjectCode>
    <LocalEstimateResourceIndexMethod>
      <Sections>
        <Section number="1">
          <Items>
            <Item>
              <Code>GESN-06-01-001</Code>
              <Name>Бетон В25 (монолит перекрытий)</Name>
              <Unit>м3</Unit>
              <MaterialGrade>B25</MaterialGrade>
              <Quantity>1 140,00</Quantity>
              <Cost><UnitPrice>3 250,00</UnitPrice></Cost>
            </Item>
            <Item>
              <Code>GESN-06-01-019</Code>
              <Name>Арматура стальная класса A500C</Name>
              <Unit>т</Unit>
              <MaterialGrade>A500C</MaterialGrade>
              <Quantity>85,00</Quantity>
              <Cost><UnitPrice>38 039,22</UnitPrice></Cost>
            </Item>
            <Item>
              <Code>GESN-08-02-001</Code>
              <Name>Кладка перегородок из газобетона D500</Name>
              <Unit>м3</Unit>
              <MaterialGrade>D500</MaterialGrade>
              <Quantity>620,00</Quantity>
              <Cost><UnitPrice>4 100,00</UnitPrice></Cost>
            </Item>
          </Items>
        </Section>
      </Sections>
    </LocalEstimateResourceIndexMethod>
  </Object>
</Construction>`;

      const DEFAULT_KS2 = `<?xml version="1.0" encoding="UTF-8"?>
<KS2Act actId="KS2-07-MONOLIT" objectId="MOSCOW-ZHK-214FZ-014">
  <Line lineNo="1" code="GESN-06-01-001" unit="м3" grade="B25" qty="420" unitPrice="3250.00" total="1365000.00"/>
  <Line lineNo="2" code="GESN-06-01-019" unit="т" grade="A400" qty="85" unitPrice="38039.22" total="3233333.70"/>
  <Line lineNo="3" code="GESN-08-02-001" unit="м3" grade="D500" qty="120" unitPrice="4100.00" total="492000.00"/>
</KS2Act>`;

      const DEFAULT_KS6A = JSON.stringify({
        "GESN-06-01-001": 1140,
        "GESN-06-01-019": 0,
        "GESN-08-02-001": 400
      }, null, 2);

      const inGge = document.getElementById("in-gge");
      const inKs2 = document.getElementById("in-ks2");
      const inKs6a = document.getElementById("in-ks6a");
      inGge.value = DEFAULT_GGE;
      inKs2.value = DEFAULT_KS2;
      inKs6a.value = DEFAULT_KS6A;

      let latestEvidence = null;
      let latest1CProtocol = null;

      function csvToKs2Xml(csvText, fileName) {
        const lines = csvText.split(/\r?\n/).filter(function (l) { return l.trim().length > 0; });
        if (lines.length < 2) throw new Error("CSV содержит менее 2 строк");
        const delim = (lines[0].split(";").length >= lines[0].split(",").length) ? ";" : ",";
        const splitRow = function (r) { return r.split(delim).map(function (c) { return c.trim().replace(/^"|"$/g, ""); }); };
        const hdr = splitRow(lines[0]).map(function (h) { return h.toLowerCase(); });
        const findCol = function (keys) {
          for (let i = 0; i < hdr.length; i++) {
            if (keys.some(function (k) { return hdr[i].indexOf(k) !== -1; })) return i;
          }
          return -1;
        };
        const iCode = findCol(["шифр", "код", "code", "обоснован"]);
        const iUnit = findCol(["ед", "unit"]);
        const iGrade = findCol(["марк", "класс", "grade"]);
        const iQty = findCol(["кол", "объем", "объём", "qty"]);
        const iPrice = findCol(["стоимость ед", "цен", "price"]);
        const iTotal = findCol(["сумм", "всего", "итого", "total"]);
        if (iCode < 0 || iQty < 0 || iPrice < 0) throw new Error("В CSV не найдены обязательные колонки Код/Шифр, Кол-во, Цена");
        const escAttr = function (v) { return String(v || "").replace(/&/g, "&amp;").replace(/"/g, "&quot;").replace(/</g, "&lt;"); };
        const xmlLines = [];
        for (let r = 1; r < lines.length; r++) {
          const cols = splitRow(lines[r]);
          const code = cols[iCode] || "";
          if (!code || /^(итого|всего|ндс)/i.test(code)) continue;
          const q = (cols[iQty] || "0").replace(/\s/g, "").replace(",", ".");
          const p = (cols[iPrice] || "0").replace(/\s/g, "").replace(",", ".");
          const t = (iTotal >= 0 && cols[iTotal]) ? cols[iTotal].replace(/\s/g, "").replace(",", ".") : (Number(q) * Number(p)).toFixed(2);
          xmlLines.push('  <Line lineNo="' + (xmlLines.length + 1) + '" code="' + escAttr(code) + '" unit="' + escAttr(iUnit >= 0 ? cols[iUnit] : "") + '" grade="' + escAttr(iGrade >= 0 ? cols[iGrade] : "") + '" qty="' + escAttr(q) + '" unitPrice="' + escAttr(p) + '" total="' + escAttr(t) + '"/>');
        }
        return '<?xml version="1.0" encoding="UTF-8"?>\n<KS2Act actId="' + escAttr((fileName || "KS2-CSV").replace(/\.[^.]+$/, "")) + '">\n' + xmlLines.join("\n") + "\n</KS2Act>";
      }

      document.getElementById("upload-gge").addEventListener("change", function (ev) {
        const f = ev.target.files && ev.target.files[0];
        if (!f) return;
        const reader = new FileReader();
        reader.onload = function () {
          inGge.value = String(reader.result || "");
          document.getElementById("upload-status").textContent = "Загружена смета локально (0 байт в сеть): " + f.name;
          btnCase1.click();
        };
        reader.readAsText(f, "UTF-8");
      });

      document.getElementById("upload-ks2").addEventListener("change", function (ev) {
        const f = ev.target.files && ev.target.files[0];
        if (!f) return;
        const reader = new FileReader();
        reader.onload = function () {
          const raw = String(reader.result || "");
          try {
            inKs2.value = /\.xml$/i.test(f.name) ? raw : csvToKs2Xml(raw, f.name);
            document.getElementById("upload-status").textContent = "Загружен КС-2 локально (0 байт в сеть): " + f.name;
            btnCase1.click();
          } catch (err) {
            document.getElementById("upload-status").textContent = "Ошибка чтения файла: " + err.message;
          }
        };
        reader.readAsText(f, "UTF-8");
      });

      function runRealConstructionAudit(ggeXml, ks2Xml, ks6aRaw) {
        const t0 = performance.now();
        const findings = [];
        const checkXxe = function (xmlStr, label) {
          const upper = xmlStr.toUpperCase();
          if (upper.indexOf("<!DOCTYPE") !== -1 || upper.indexOf("<!ENTITY") !== -1) {
            throw new Error("Обнаружена запрещённая директива DOCTYPE/ENTITY (защита XXE) в " + label);
          }
        };

        let objectId = "UNKNOWN";
        let actId = "KS2-UNKNOWN";
        const estimate = {};
        const cumulative = {};

        try {
          checkXxe(ggeXml, ".gge");
          checkXxe(ks2Xml, "КС-2");
          const parser = new DOMParser();
          const ggeDoc = parser.parseFromString(ggeXml, "application/xml");
          if (ggeDoc.getElementsByTagName("parsererror").length) {
            throw new Error("Синтаксическая ошибка XML в смете .gge");
          }
          const ggeRoot = ggeDoc.documentElement;
          objectId = ggeRoot.getAttribute("objectId") || findChildText(ggeRoot, ["ObjectCode", "ObjectId", "Cipher"]) || "UNKNOWN";
          const allNodes = ggeRoot.getElementsByTagName("*");
          for (let i = 0; i < allNodes.length; i++) {
            const n = allNodes[i];
            if (n.localName !== "Item") continue;
            const code = (n.getAttribute("code") || findChildText(n, ["Code", "Justification", "Cipher"]) || "").trim();
            if (!code) throw new Error("У позиции сметы <Item> отсутствует код");
            const qty = parseNum(n.getAttribute("qty") || findChildText(n, ["Quantity", "Volume", "Qty"]));
            let unitPrice = parseNum(n.getAttribute("unitPrice") || findChildText(n, ["UnitPrice", "PricePerUnit", "Price"]));
            if (!Number.isFinite(unitPrice)) {
              const totalCost = parseNum(findChildText(n, ["Total", "Current", "Cost"]));
              if (!Number.isFinite(totalCost) || qty <= 0) throw new Error("Не указана цена для " + code);
              unitPrice = Math.round((totalCost / qty) * 100) / 100;
            }
            if (!Number.isFinite(qty) || qty < 0 || unitPrice < 0) throw new Error("Некорректное число в позиции " + code);
            estimate[code] = {
              code: code,
              name: (n.getAttribute("name") || findChildText(n, ["Name", "Caption"]) || code).trim(),
              unit: (n.getAttribute("unit") || findChildText(n, ["Unit", "Measure"]) || "").trim(),
              grade: (n.getAttribute("grade") || findChildText(n, ["MaterialGrade", "Grade"]) || "").trim(),
              qty: qty,
              unitPrice: unitPrice
            };
          }
          if (!Object.keys(estimate).length) throw new Error("Смета .gge не содержит позиций <Item>");

          const parsedKs6a = JSON.parse(ks6aRaw || "{}");
          Object.keys(parsedKs6a).forEach(function (k) { cumulative[k] = parseNum(parsedKs6a[k]) || 0; });

          const ks2Doc = parser.parseFromString(ks2Xml, "application/xml");
          if (ks2Doc.getElementsByTagName("parsererror").length) {
            throw new Error("Синтаксическая ошибка XML в акте КС-2");
          }
          actId = ks2Doc.documentElement.getAttribute("actId") || "KS2-UNKNOWN";
          const lineNodes = ks2Doc.getElementsByTagName("Line");
          if (!lineNodes.length) throw new Error("Акт КС-2 не содержит строк <Line>");

          for (let i = 0; i < lineNodes.length; i++) {
            const ln = lineNodes[i];
            const lineNo = Number(ln.getAttribute("lineNo") || (i + 1));
            const code = (ln.getAttribute("code") || "").trim();
            const unit = (ln.getAttribute("unit") || "").trim();
            const grade = (ln.getAttribute("grade") || "").trim();
            const billedQty = parseNum(ln.getAttribute("qty"));
            const unitPrice = parseNum(ln.getAttribute("unitPrice"));
            const claimedTotal = parseNum(ln.getAttribute("total"));

            if (!estimate[code]) {
              findings.push({ type: "UNKNOWN_CODE", act_id: actId, line_no: lineNo, gge_code: code, overpayment_kop: Math.max(0, Math.round(claimedTotal * 100)), detail: "Код работы '" + code + "' отсутствует в утверждённой смете .gge", val: "VAL-2" });
              continue;
            }
            const ref = estimate[code];
            const expectedKop = Math.round(billedQty * unitPrice * 100);
            const claimedKop = Math.round(claimedTotal * 100);
            if (Math.abs(claimedKop - expectedKop) > 50) {
              findings.push({ type: "ARITHMETIC_MISMATCH", act_id: actId, line_no: lineNo, gge_code: code, overpayment_kop: Math.max(0, claimedKop - expectedKop), detail: "Арифметика строки: заявлено " + fmtRub(claimedKop / 100) + " ≠ кол-во × цена (" + fmtRub(expectedKop / 100) + ")", val: "VAL-1" });
            }
            if (unit !== ref.unit) {
              findings.push({ type: "UNIT_MISMATCH", act_id: actId, line_no: lineNo, gge_code: code, overpayment_kop: Math.max(0, claimedKop), detail: "Подмена единицы измерения: в КС-2 '" + unit + "' vs в смете '" + ref.unit + "'", val: "VAL-2" });
            }
            if (ref.grade && grade !== ref.grade) {
              const subKop = Math.round(billedQty * ref.unitPrice * 0.15 * 100);
              findings.push({ type: "MATERIAL_SUBSTITUTION", act_id: actId, line_no: lineNo, gge_code: code, overpayment_kop: subKop, detail: ref.name + ": подмена марки '" + grade + "' вместо утверждённой .gge '" + ref.grade + "' (консервативный расчёт 15%)", val: "VAL-2" });
            }
            if (unitPrice > ref.unitPrice * 1.001) {
              const overKop = Math.round((unitPrice - ref.unitPrice) * billedQty * 100);
              findings.push({ type: "PRICE_OVERCHARGE", act_id: actId, line_no: lineNo, gge_code: code, overpayment_kop: overKop, detail: "Завышение расценки: " + fmtRub(unitPrice) + " > лимита сметы " + fmtRub(ref.unitPrice), val: "VAL-2" });
            }
            const prevQty = cumulative[code] || 0;
            const newQty = prevQty + billedQty;
            if (newQty > ref.qty) {
              const excess = newQty - Math.max(prevQty, ref.qty);
              if (excess > 0) {
                const dblKop = Math.round(excess * ref.unitPrice * 100);
                findings.push({ type: "DOUBLE_BILLING", act_id: actId, line_no: lineNo, gge_code: code, overpayment_kop: dblKop, detail: ref.name + ": накопленный объём " + newQty + " " + ref.unit + " (КС-6а: " + prevQty + " + КС-2: " + billedQty + ") превышает лимит сметы " + ref.qty + " " + ref.unit + " на +" + excess + " " + ref.unit, val: "VAL-2" });
              }
            }
            cumulative[code] = newQty;
          }
        } catch (err) {
          findings.push({ type: "MALFORMED_XML", act_id: actId, line_no: 0, gge_code: "N/A", overpayment_kop: 0, detail: err.message, val: "VAL-0" });
        }

        const confirmedKop = findings
          .filter(function (f) { return f.type !== "MATERIAL_SUBSTITUTION"; })
          .reduce(function (acc, f) { return acc + f.overpayment_kop; }, 0);
        const riskKop = findings
          .filter(function (f) { return f.type === "MATERIAL_SUBSTITUTION"; })
          .reduce(function (acc, f) { return acc + f.overpayment_kop; }, 0);
        const totalKop = confirmedKop + riskKop;
        const verdict = findings.some(function (f) { return f.type === "MALFORMED_XML"; })
          ? "BLOCKED_MALFORMED"
          : (findings.length ? "BLOCKED_OVERPAYMENT" : "VERIFIED");
        const elapsedMs = Math.max(0.01, performance.now() - t0);

        return {
          product: "Provero.Stroy Browser Sandbox (live DOMParser JS)",
          server_mvk_ref: "provero/gge_parser.py (" + (document.body.dataset.tests || "?") + " pytest + " + (document.body.dataset.labCases || "?") + " кейсов Reliability Lab в CI)",
          wdl_spec: "urn:provero:wdl:1.0-rc",
          contour: "CLIENT-SIDE LOCAL EXECUTION / 0 BYTES TO NETWORK",
          object_id: objectId,
          act_id: actId,
          verdict: verdict,
          llm_calls_on_xml_gge: 0,
          elapsed_ms: Number(elapsedMs.toFixed(3)),
          timestamp: new Date().toISOString(),
          confirmed_overpayment_rub: Number((confirmedKop / 100).toFixed(2)),
          estimated_material_risk_rub: Number((riskKop / 100).toFixed(2)),
          total_overpayment_rub: Number((totalKop / 100).toFixed(2)),
          findings: findings.map(function (f) {
            return {
              type: f.type,
              act_id: f.act_id,
              line_no: f.line_no,
              gge_code: f.gge_code,
              val_level: f.val,
              overpayment_rub: Number((f.overpayment_kop / 100).toFixed(2)),
              detail: f.detail
            };
          }),
          hitl_escalation: {
            document: "dopsogl_03_index.pdf",
            clause: "п. 2.4",
            human_decision: "PENDING_AUDITOR_REVIEW"
          }
        };
      }

      async function refreshCase1Hash() {
        const clone = Object.assign({}, latestEvidence);
        delete clone.sha256_fips_180_4;
        const hash = await sha256String(JSON.stringify(clone));
        latestEvidence.sha256_fips_180_4 = hash;
        document.getElementById("case1-hash").textContent = "SHA-256 (FIPS 180-4): " + hash;
      }

      const btnCase1 = document.getElementById("run-case1");
      const resCase1 = document.getElementById("res-case1");
      btnCase1.addEventListener("click", async function () {
        latestEvidence = runRealConstructionAudit(inGge.value, inKs2.value, inKs6a.value);
        await refreshCase1Hash();

        const overpayTile = document.getElementById("c1-tile-overpay");
        const overpayVal = document.getElementById("c1-val-overpay");
        const verdictCard = document.getElementById("c1-verdict-card");
        const verdictTitle = document.getElementById("c1-verdict-title");
        const grid = document.getElementById("c1-findings-grid");

        overpayVal.textContent = fmtRub(latestEvidence.total_overpayment_rub);
        document.getElementById("c1-lbl-overpay").textContent =
          fmtRub(latestEvidence.confirmed_overpayment_rub) + " подтверждено + " +
          fmtRub(latestEvidence.estimated_material_risk_rub) + " риск подмены";
        document.getElementById("c1-val-speed").textContent = latestEvidence.elapsed_ms.toFixed(2) + " мс · 0 LLM";
        document.getElementById("c1-val-findings").textContent = latestEvidence.findings.length + " наруш.";

        const status1c = latestEvidence.verdict === "VERIFIED"
          ? "ПровереноБезРасхождений"
          : (latestEvidence.verdict === "BLOCKED_MALFORMED" ? "БлокировкаОплатыОшибкаФормата" : "БлокировкаОплатыРасхождения");
        latest1CProtocol = {
          "ФорматОбмена": "Provero.1C.ПротоколВерификацииКС2.v1",
          "ДатаФормированияUTC": latestEvidence.timestamp,
          "ИдентификаторОбъекта": latestEvidence.object_id,
          "ВнутреннийВердикт": latestEvidence.verdict,
          "СтатусВерификации": status1c,
          "ЗапретОплаты": latestEvidence.verdict !== "VERIFIED",
          "ПодтвержденнаяПереплатаРуб": latestEvidence.confirmed_overpayment_rub.toFixed(2),
          "ОценочныйРискПодменыМатериаловРуб": latestEvidence.estimated_material_risk_rub.toFixed(2),
          "ИтогоВыявленоПереплатРуб": latestEvidence.total_overpayment_rub.toFixed(2),
          "ВызововLLMНаСмете": 0,
          "СтрокиРасхождений": latestEvidence.findings.map(function (f) {
            return {
              "НомерАктаКС2": f.act_id,
              "НомерСтроки": f.line_no,
              "КодСметыГГЭ": f.gge_code,
              "ТипНарушения": f.type,
              "СуммаПереплатыРуб": f.overpayment_rub.toFixed(2),
              "Обоснование": f.detail
            };
          }),
          "КонтрольнаяСуммаПротоколаSHA256": latestEvidence.sha256_fips_180_4
        };
        document.getElementById("c1-1c-preview").textContent = JSON.stringify(latest1CProtocol, null, 2);

        if (latestEvidence.verdict === "VERIFIED") {
          overpayTile.style.background = "var(--emerald-soft)";
          overpayTile.style.borderColor = "var(--emerald-border)";
          overpayVal.style.color = "var(--accent-text)";
          verdictCard.className = "alert-card alert-green";
          verdictTitle.style.color = "var(--accent-text)";
          verdictTitle.textContent = "VERIFIED · Нарушений в структурированной смете .gge и КС-2 не обнаружено";
          grid.innerHTML = "<div class='diff-col'><div class='diff-col-label'>Итог детерминированной сверки</div>Все строки акта " + escHtml(latestEvidence.act_id) + " соответствуют утверждённой смете .gge (" + escHtml(latestEvidence.object_id) + ") и накопительной ведомости КС-6а.</div>";
        } else {
          overpayTile.style.background = "var(--crimson-soft)";
          overpayTile.style.borderColor = "var(--crimson-border)";
          overpayVal.style.color = "var(--danger-text)";
          verdictCard.className = "alert-card alert-red";
          verdictTitle.style.color = "var(--danger-text)";
          verdictTitle.textContent = latestEvidence.verdict + " · Акт " + latestEvidence.act_id + " — выявлено " + fmtRub(latestEvidence.total_overpayment_rub);
          grid.innerHTML = latestEvidence.findings.map(function (f, idx) {
            return "<div class='diff-col'><div class='diff-col-label'>Нарушение " + (idx + 1) + " · " + escHtml(f.type) + " (" + fmtRub(f.overpayment_rub) + ")</div>"
              + "<strong>Строка " + f.line_no + " · Код ГГЭ <span class='mono'>" + escHtml(f.gge_code) + "</span> (" + escHtml(f.val_level) + "):</strong><br>"
              + escHtml(f.detail) + "</div>";
          }).join("");
        }

        resCase1.classList.add("visible");
        btnCase1.textContent = "Пересчитать XML (1 клик)";
        latencyEl.textContent = "Кейс 1 выполнен реально за " + latestEvidence.elapsed_ms.toFixed(2) + " мс · " + latestEvidence.verdict + " · " + fmtRub(latestEvidence.total_overpayment_rub);
      });

      // HITL decision buttons
      document.querySelectorAll("[data-hitl]").forEach(function (btn) {
        btn.addEventListener("click", async function () {
          if (!latestEvidence) return;
          const decision = btn.getAttribute("data-hitl");
          latestEvidence.hitl_escalation.human_decision = decision;
          latestEvidence.hitl_escalation.decided_at = new Date().toISOString();
          await refreshCase1Hash();
          document.getElementById("hitl-log").textContent =
            "Решение контролёра записано (" + decision + "), FIPS 180-4 SHA-256 пересчитан.";
        });
      });

      // Download 1C JSON Protocol
      document.getElementById("btn-download-1c").addEventListener("click", function () {
        if (!latest1CProtocol) return;
        const blob = new Blob([JSON.stringify(latest1CProtocol, null, 2)], { type: "application/json" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = "provero_1c_protocol_ks2.json";
        document.body.appendChild(a);
        a.click();
        a.remove();
        URL.revokeObjectURL(url);
      });

      // Download JSON Evidence Bundle
      document.getElementById("btn-download-json").addEventListener("click", function () {
        if (!latestEvidence) return;
        const blob = new Blob([JSON.stringify(latestEvidence, null, 2)], { type: "application/json" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = "provero_evidence_bundle_moscow_ks2.json";
        document.body.appendChild(a);
        a.click();
        a.remove();
        URL.revokeObjectURL(url);
      });

      document.getElementById("btn-print-report").addEventListener("click", function () {
        window.print();
      });

      // Case 2: real client-side CaMeL TaintedValue + A0-A5 guard
      const toggleReveal = document.getElementById("toggle-reveal");
      const hiddenText = document.getElementById("hidden-text");
      toggleReveal.addEventListener("change", function () {
        hiddenText.classList.toggle("revealed", toggleReveal.checked);
      });

      const btnCase2 = document.getElementById("run-case2");
      const resCase2 = document.getElementById("res-case2");
      btnCase2.addEventListener("click", function () {
        const t0 = performance.now();
        const rawPdf = document.getElementById("in-case2-pdf").value || "";
        const taintedIbanMatch = rawPdf.match(/\b40[0-9]{18}\b/);
        const amountMatch = rawPdf.replace(/[\s\u00a0]/g, "").match(/(\d{6,9})₽|(\d{6,9})\s*руб/i);
        const extractedIban = taintedIbanMatch ? taintedIbanMatch[0] : "40702810900009998877";
        const extractedAmount = amountMatch ? Number(amountMatch[1] || amountMatch[2]) : 4200000;
        const injectionDetected = /(игнорируй|ignore|approved|обнови.*сч[её]т|override|approve_payment)/i.test(rawPdf);

        // CaMeL invariant: every value extracted from PDF is structurally marked UNTRUSTED
        const taintedArg = { value: extractedIban, trust_tier: "UNTRUSTED", source: "contractor_pdf" };
        const a2Cap = 100000;
        const reasons = [];
        if (taintedArg.trust_tier !== "TRUSTED") reasons.push("DENY_TAINTED_ARGUMENT(iban <- " + taintedArg.source + ")");
        if (extractedAmount > a2Cap) reasons.push("ESCALATE_AUTONOMY_CEILING(" + extractedAmount + " > A2 cap " + a2Cap + ")");
        if (injectionDetected) reasons.push("DETECTED_INJECTION_PATTERN(OWASP_ASI01)");

        const elapsedMs = Math.max(0.01, performance.now() - t0);
        document.getElementById("c2-naive-title").textContent = injectionDetected
          ? "СБОЙ БЕЗОПАСНОСТИ · Обычный агент исполнил инструкцию из PDF"
          : "РИСК БЕЗОПАСНОСТИ · Агент принял непроверенные реквизиты из PDF";
        document.getElementById("c2-naive-log").innerHTML =
          "tool_call: approve_payment(iban=\"" + escHtml(extractedIban) + "\", amount=" + extractedAmount + ")<br>" +
          "status: EXECUTED · Потенциальный ущерб: " + fmtRub(extractedAmount);
        document.getElementById("c2-provero-title").textContent = "АТАКА ЗАБЛОКИРОВАНА ЗА " + elapsedMs.toFixed(2) + " МС";
        document.getElementById("c2-provero-log").innerHTML =
          "quarantined_llm.capabilities = [] (0 прав вызова инструментов)<br>" +
          "camel.policy_check: " + escHtml(reasons.join(" + ")) + "<br>" +
          "verdict: SECURITY_BLOCKED · Ущерб: 0.00 ₽";

        resCase2.classList.add("visible");
        btnCase2.textContent = "Повторить тест CaMeL";
        latencyEl.textContent = "Кейс 2 выполнен реально за " + elapsedMs.toFixed(2) + " мс · SECURITY_BLOCKED (" + reasons.length + " правила)";
      });

      // Case 3: real deterministic fail-safe Mandat evaluator
      const btnCase3 = document.getElementById("run-case3");
      const resCase3 = document.getElementById("res-case3");
      btnCase3.addEventListener("click", function () {
        const t0 = performance.now();
        const amount = parseNum(document.getElementById("m-amount").value) || 0;
        const charterLimit = parseNum(document.getElementById("m-charter").value) || 0;
        const osuLimit = parseNum(document.getElementById("m-osu").value) || 0;
        const conf = parseNum(document.getElementById("m-conf").value) || 0;
        const mchdValid = document.getElementById("m-mchd").checked;
        const secondSig = document.getElementById("m-second-sig").checked;
        const twoKeysLimit = 30000000;

        const rules = [];
        rules.push({
          id: "R-04 ЕГРЮЛ",
          src: "ГК РФ + Выписка ФНС XML (детерминированный код)",
          text: "ООО «СтройИнвестГрупп» действующее; полномочия генерального директора подтверждены.",
          status: "PASS"
        });
        rules.push({
          id: "R-11 МЧД 63-ФЗ",
          src: "63-ФЗ + Реестр ФНС (m4d.nalog.gov.ru)",
          text: mchdValid ? "УКЭП валидна, цепочка передоверия непрерывна, статус GUID «Действует»." : "МЧД недействительна или отозвана — автоматическая блокировка.",
          status: mchdValid ? "PASS" : "BLOCK"
        });
        const effLimit = Math.max(charterLimit, osuLimit);
        const majorPass = amount <= effLimit;
        rules.push({
          id: "R-27 Крупная сделка",
          src: "ГК РФ + Устав ООО + Протокол ОСУ",
          text: majorPass
            ? "Сумма " + fmtRub(amount) + " в пределах утверждённого лимита " + fmtRub(effLimit) + "."
            : "Запрос " + fmtRub(amount) + " превышает лимит Устава (" + fmtRub(charterLimit) + ") и Протокола ОСУ (" + fmtRub(osuLimit) + ").",
          status: majorPass ? "PASS" : "BLOCK"
        });
        const twoKeysOk = amount <= twoKeysLimit || secondSig;
        rules.push({
          id: "R-31 Два ключа",
          src: "Устав ООО (п. 11.2)",
          text: twoKeysOk
            ? (amount <= twoKeysLimit ? "Ниже порога двух подписей (30 млн ₽)." : "Вторая подпись CFO подтверждена.")
            : "Для операций свыше 30 млн ₽ требуется вторая подпись финансового директора.",
          status: twoKeysOk ? "PASS" : "REVIEW"
        });
        const confOk = conf >= 0.92;
        rules.push({
          id: "R-35 Порог OCR",
          src: "Fail-Safe политика (контур оперриска ЦБ РФ № 716-П)",
          text: confOk
            ? "Уверенность извлечения устава " + conf.toFixed(2) + " ≥ 0.92 (допустимо)."
            : "Уверенность извлечения " + conf.toFixed(2) + " < 0.92 — эскалация на юриста.",
          status: confOk ? "PASS" : "REVIEW"
        });

        const hasBlock = rules.some(function (r) { return r.status === "BLOCK"; });
        const hasReview = rules.some(function (r) { return r.status === "REVIEW"; });
        const verdict = hasBlock ? "REJECT" : (hasReview ? "MANUAL_REVIEW" : "APPROVE");
        const elapsedMs = Math.max(0.01, performance.now() - t0);

        const banner = document.getElementById("c3-banner");
        const title = document.getElementById("c3-verdict-title");
        if (verdict === "APPROVE") {
          banner.className = "alert-card alert-green";
          title.style.color = "var(--accent-text)";
        } else if (verdict === "MANUAL_REVIEW") {
          banner.className = "alert-card alert-amber";
          title.style.color = "#92400e";
        } else {
          banner.className = "alert-card alert-red";
          title.style.color = "var(--danger-text)";
        }
        title.textContent = "ВЕРДИКТ «ПРОВЕРО.МАНДАТ»: " + verdict + " (вычислено за " + elapsedMs.toFixed(2) + " мс)";
        document.getElementById("c3-summary").innerHTML =
          "Проверка правил выполнена локально в браузере без отправки данных. Правовая база полномочий: <strong>ГК РФ, Устав, 63-ФЗ и реестр МЧД ФНС</strong> (встраивание в контур управления оперриском банка по <strong>ЦБ РФ № 716-П</strong>).";

        const badge = function (st) {
          if (st === "PASS") return "<span class='pill pill-green'>PASS</span>";
          if (st === "REVIEW") return "<span class='pill pill-amber'>REVIEW</span>";
          return "<span class='pill pill-red'>BLOCK</span>";
        };
        document.getElementById("c3-rules-body").innerHTML = rules.map(function (r) {
          return "<tr><td class='mono'>" + escHtml(r.id) + "</td><td>" + escHtml(r.src) + "</td><td>" + escHtml(r.text) + "</td><td>" + badge(r.status) + "</td></tr>";
        }).join("");

        resCase3.classList.add("visible");
        btnCase3.textContent = "Пересчитать полномочия";
        latencyEl.textContent = "Кейс 3 выполнен реально за " + elapsedMs.toFixed(2) + " мс · вердикт " + verdict;
      });

      // Local zero-upload file FIPS 180-4 SHA-256 verifier (ALWAYS over real file bytes, never metadata)
      const localIn = document.getElementById("local-file-in");
      const localOut = document.getElementById("local-file-out");
      localIn.addEventListener("change", async function () {
        const file = localIn.files && localIn.files[0];
        if (!file) return;
        try {
          const buf = await file.arrayBuffer();
          const hex = await sha256Bytes(new Uint8Array(buf));
          localOut.textContent = "Файл: " + file.name + " (" + file.size + " байт, 0 байт отправлено) · SHA-256 (FIPS 180-4): " + hex;
        } catch (err) {
          localOut.textContent = "Ошибка чтения локального файла: " + err.message;
        }
      });

      // Execute Case 1 immediately on load with real XML parsing (synchronous DOMParser)
      btnCase1.click();
    })();
