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

      const FINDING_LABELS = {
        DOUBLE_BILLING: "объём сверх сметы с учётом прошлых актов",
        MATERIAL_SUBSTITUTION: "подмена марки материала",
        UNIT_MISMATCH: "другая единица измерения",
        PRICE_OVERCHARGE: "цена выше сметной",
        ARITHMETIC_MISMATCH: "ошибка арифметики",
        ACT_TOTAL_MISMATCH: "итог акта не сходится со строками",
        GRADE_ABOVE_ESTIMATE: "марка выше сметной, переплаты нет",
        UNKNOWN_CODE: "позиции нет в смете",
        MALFORMED_XML: "файл не прочитан"
      };

      function fmtRub(val) {
        return val.toLocaleString("ru-RU", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + " ₽";
      }

      function ruUnit(u) {
        return String(u).replace(/м3$/, "м³").replace(/м2$/, "м²");
      }

      // One unit written several ways (provero/unit_normalizer.py knows these and the scaled ones too).
      function unitKey(u) {
        const s = normHeader(u).replace(/\.$/, "").replace(/\s/g, "");
        if (/^(м3|м³|куб\.?м|м\.?куб)$/.test(s)) return "м3";
        if (/^(м2|м²|кв\.?м|м\.?кв)$/.test(s)) return "м2";
        if (/^(т|тн|тонна|тонн)$/.test(s)) return "т";
        if (/^(шт|штук|штука)$/.test(s)) return "шт";
        if (/^(м|пм|п\.м|пог\.?м|м\.п)$/.test(s)) return "м";
        return s;
      }

      // «ГЭСН 06-01-001-01» and «гэсн06-01-001-01» are one rate code (provero/gge_parser.py: code_key).
      function codeKey(code) {
        return String(code || "").replace(/\s+/g, "").toUpperCase().replace(/Ё/g, "Е");
      }

      // «100 м3 бетона»: a multiplier, a unit and the words a rate adds after it.
      function unitParts(u) {
        const scaled = /^\s*(\d+(?:[.,]\d+)?)\s+(.+)$/.exec(String(u || ""));
        const mult = scaled ? Number(scaled[1].replace(",", ".")) : 1;
        const rest = scaled ? scaled[2] : String(u || "");
        const known = ["м3", "м2", "т", "шт", "м"];
        const whole = unitKey(rest);
        const head = unitKey(rest.trim().split(/\s+/)[0] || "");
        return { mult: mult > 0 ? mult : 1, base: known.indexOf(whole) >= 0 ? whole : (known.indexOf(head) >= 0 ? head : whole) };
      }

      // В25 written in Cyrillic and B25 in Latin are one grade (provero/gge_parser.py: grade_key).
      const GRADE_LOOKALIKES = { "А": "A", "В": "B", "С": "C", "Е": "E", "К": "K", "М": "M", "Н": "H", "О": "O", "Р": "P", "Т": "T", "Х": "X", "У": "Y", "Д": "D" };
      function gradeKey(g) {
        return String(g || "").toUpperCase().replace(/\s+/g, "")
          .replace(/[АВСЕКМНОРТХУД]/g, function (ch) { return GRADE_LOOKALIKES[ch]; }).replace(",", ".");
      }

      // «B30W8F200» -> [[B, 30, ""], [W, 8, ""], [F, 200, ""]]; «A500C» -> [[A, 500, "C"]]; null when
      // the grade has a part this reading does not know (provero/gge_parser.py: _grade_parts).
      function gradeParts(grade) {
        const key = gradeKey(grade);
        const pattern = /([A-Z])(\d+(?:\.\d+)?)((?:[A-Z](?![0-9]))*)/g;
        const parts = [];
        let joined = "";
        let m;
        while ((m = pattern.exec(key)) !== null) {
          parts.push([m[1], Number(m[2]), m[3]]);
          joined += m[0];
        }
        return parts.length && joined === key ? parts : null;
      }

      // A better grade is no overpayment (provero/gge_parser.py: grade_above): the same ordered kind
      // with a larger number, every other part of the approved grade there and not lower, no letter
      // of the approved grade lost (A400C is weldable, A500 is not).
      function gradeAbove(billed, approved) {
        const b = gradeParts(billed);
        const a = gradeParts(approved);
        if (!b || !a || b[0][0] !== a[0][0] || "BAMFW".indexOf(a[0][0]) < 0 || b[0][1] <= a[0][1]) return false;
        const byLetter = {};
        b.forEach(function (part) { byLetter[part[0]] = part; });
        return a.every(function (part) {
          const got = byLetter[part[0]];
          if (!got || got[1] < part[1]) return false;
          return part[2].split("").every(function (ch) { return got[2].indexOf(ch) >= 0; });
        });
      }

      // The grade a line states (provero/gge_parser.py: billed_grade). A grade column, even an empty
      // one, is a claim; when it gives the approved grade but the work name gives only another one
      // («Бетон В15» with B25 in the column), the name wins.
      function billedGrade(grade, stated, name, approved) {
        const kind = gradeKey(approved).charAt(0);
        const pattern = /(?:^|[^0-9A-Za-zА-Яа-яЁё])([ABDMFWАВДМ] ?\d{1,4}(?:[,.]\d)?(?: ?[CС])?)(?![0-9A-Za-zА-Яа-яЁё])/g;
        const named = [];
        let m;
        while (kind && name && (m = pattern.exec(name)) !== null) {
          if (gradeKey(m[1]).charAt(0) === kind) named.push(m[1]);
        }
        const same = named.filter(function (g) { return gradeKey(g) === gradeKey(approved); });
        const fromName = named.length ? (same.length ? same[0] : named[0]) : null;
        if (grade || stated) {
          return gradeKey(grade) === gradeKey(approved) && fromName !== null ? fromName : grade;
        }
        return fromName;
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
              <Code>ГЭСН06-01-001-01</Code>
              <Name>Бетон В25 (монолит перекрытий)</Name>
              <Unit>м3</Unit>
              <MaterialGrade>B25</MaterialGrade>
              <Quantity>1 140,00</Quantity>
              <Cost><UnitPrice>3 250,00</UnitPrice></Cost>
            </Item>
            <Item>
              <Code>ГЭСН06-01-019-01</Code>
              <Name>Арматура стальная класса A500C</Name>
              <Unit>т</Unit>
              <MaterialGrade>A500C</MaterialGrade>
              <Quantity>85,00</Quantity>
              <Cost><UnitPrice>38 039,22</UnitPrice></Cost>
            </Item>
            <Item>
              <Code>ГЭСН08-02-001-01</Code>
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
  <Line lineNo="1" code="ГЭСН06-01-001-01" unit="м3" grade="B25" qty="420" unitPrice="3250.00" total="1365000.00"/>
  <Line lineNo="2" code="ГЭСН06-01-019-01" unit="т" grade="A400" qty="85" unitPrice="38039.22" total="3233333.70"/>
  <Line lineNo="3" code="ГЭСН08-02-001-01" unit="м3" grade="D500" qty="120" unitPrice="4100.00" total="492000.00"/>
</KS2Act>`;

      const DEFAULT_KS6A = JSON.stringify({
        "ГЭСН06-01-001-01": 1140,
        "ГЭСН06-01-019-01": 0,
        "ГЭСН08-02-001-01": 400
      }, null, 2);

      const inGge = document.getElementById("in-gge");
      const inKs2 = document.getElementById("in-ks2");
      const inKs6a = document.getElementById("in-ks6a");
      inGge.value = DEFAULT_GGE;
      inKs2.value = DEFAULT_KS2;
      inKs6a.value = DEFAULT_KS6A;

      let latestEvidence = null;
      let latest1CProtocol = null;

      // The rules below mirror provero/tabular_io.py: a KS-2 table as 1C prints it.
      function decodeUpload(buffer, isXml) {
        const bytes = new Uint8Array(buffer);
        if (isXml) {
          const head = new TextDecoder("utf-8").decode(bytes.slice(0, 256));
          const declared = /^\s*<\?xml[^>]*encoding\s*=\s*["']([A-Za-z0-9._-]+)["']/.exec(head);
          if (declared) {
            try { return new TextDecoder(declared[1].toLowerCase()).decode(bytes); } catch (e) { /* unknown label: read as below */ }
          }
        }
        try {
          return new TextDecoder("utf-8", { fatal: true }).decode(bytes);
        } catch (e) {
          return new TextDecoder("windows-1251").decode(bytes); // a CSV saved by 1C on Windows
        }
      }

      function parseCsv(text) {
        const sample = text.split(/\r?\n/).slice(0, 10).join("\n");
        const delim = (sample.split(";").length >= sample.split(",").length) ? ";" : ",";
        const rows = [];
        let row = [];
        let cell = "";
        let quoted = false;
        const endRow = function () {
          row.push(cell.trim());
          cell = "";
          if (row.some(function (c) { return c; })) rows.push(row);
          row = [];
        };
        for (let i = 0; i < text.length; i++) {
          const ch = text[i];
          if (quoted) {
            if (ch === '"' && text[i + 1] === '"') { cell += '"'; i++; }
            else if (ch === '"') { quoted = false; }
            else { cell += ch; }
          } else if (ch === '"') { quoted = true; }
          else if (ch === delim) { row.push(cell.trim()); cell = ""; }
          else if (ch === "\r" || ch === "\n") {
            if (ch === "\r" && text[i + 1] === "\n") i++;
            endRow();
          } else { cell += ch; }
        }
        endRow();
        return rows;
      }

      function normHeader(s) {
        return String(s || "").toLowerCase().replace(/ё/g, "е").split(/\s+/).filter(Boolean).join(" ");
      }

      function claimCol(row, used, exact, contains) {
        const normed = row.map(normHeader);
        for (let i = 0; i < normed.length; i++) {
          if (!used.has(i) && exact.indexOf(normed[i]) !== -1) { used.add(i); return i; }
        }
        for (let i = 0; i < normed.length; i++) {
          if (!used.has(i) && normed[i] && contains.some(function (a) { return normed[i].indexOf(a) !== -1; })) { used.add(i); return i; }
        }
        return -1;
      }

      function matchHeader(row) {
        const used = new Set();
        const name = claimCol(row, used, ["наименование", "наименование работ", "наименование работ и затрат", "name"], ["наименование", "описание работ"]);
        const code = claimCol(row, used, ["код", "шифр", "обоснование", "расценка", "код гэсн", "code", "gesn"], ["шифр", "обоснование", "код расценки", "единичной расценки", "номер расценки"]);
        const price = claimCol(row, used, ["цена", "цена за ед", "цена за ед.", "стоимость ед", "стоимость ед.", "unitprice", "price"], ["цена за ед", "стоимость ед", "расценка за ед"]);
        const total = claimCol(row, used, ["сумма", "всего", "итого", "стоимость", "стоимость всего", "total", "sum"], ["сумма", "стоимость всего", "всего руб", "стоимость"]);
        const qty = claimCol(row, used, ["кол-во", "количество", "объем", "qty", "quantity"], ["кол-во", "количество", "объем"]);
        if (code < 0 || qty < 0 || price < 0) return null;
        return {
          name: name, code: code, price: price, total: total, qty: qty,
          unit: claimCol(row, used, ["ед. изм.", "ед. изм", "ед.изм.", "ед.изм", "единица", "unit"], ["ед. изм", "ед.изм", "единица измерения"]),
          grade: claimCol(row, used, ["марка", "марка материала", "класс материала", "класс", "grade"], ["марка", "класс материала"]),
          section: claimCol(row, used, ["раздел", "глава", "section", "chapter"], ["раздел"])
        };
      }

      function locateHeader(rows) {
        for (let i = 0; i < Math.min(rows.length, 30); i++) {
          const single = matchHeader(rows[i]);
          if (single) return { index: i, cols: single };
          if (i + 1 < rows.length) {
            const below = rows[i + 1];
            const width = Math.max(rows[i].length, below.length);
            const merged = [];
            for (let k = 0; k < width; k++) {
              merged.push([rows[i][k] || "", below[k] || ""].map(function (s) { return s.trim(); }).filter(Boolean).join(" "));
            }
            const pair = matchHeader(merged);
            if (pair) return { index: i + 1, cols: pair };
          }
        }
        return null;
      }

      function isColumnNumberRow(row) {
        const values = row.map(function (c) { return c.trim(); }).filter(Boolean);
        if (values.length < 3 || !values.every(function (v) { return /^\d+$/.test(v); })) return false;
        const first = Number(values[0]);
        return values.every(function (v, k) { return Number(v) === first + k; });
      }

      // «Сдал» / «Принял» with a position and a name, and the captions under the lines, are no work
      // lines (provero/tabular_io.py: is_signature_row).
      function isSignatureRow(row) {
        const values = row.map(function (c) { return c.trim(); }).filter(Boolean);
        if (!values.length) return false;
        if (/^(?:сдал|принял)(?![а-яё])/i.test(values[0])) return true;
        return values.every(function (v) { return /^(?:\(.*\)|м\.\s?п\.?)$/i.test(v); });
      }

      function formDate(raw) {
        const ru = /^(\d{1,2})\.(\d{1,2})\.(\d{4})$/.exec(raw.trim());
        if (ru) {
          const d = new Date(Date.UTC(Number(ru[3]), Number(ru[2]) - 1, Number(ru[1])));
          if (d.getUTCDate() !== Number(ru[1]) || d.getUTCMonth() !== Number(ru[2]) - 1) throw new Error("Не читается дата акта «" + raw.trim() + "»");
          return ru[3] + "-" + ru[2].padStart(2, "0") + "-" + ru[1].padStart(2, "0");
        }
        return /^\d{4}-\d{2}-\d{2}$/.test(raw.trim()) ? raw.trim() : "";
      }

      function csvToKs2Xml(csvText, fileName) {
        const rows = parseCsv(csvText);
        if (rows.length < 2) throw new Error("CSV содержит менее 2 строк");
        const found = locateHeader(rows);
        if (!found) throw new Error("Не найдена строка заголовков акта КС-2: нужны столбцы «Код» или «Шифр», «Кол-во» и «Цена»");
        const cols = found.cols;
        const cell = function (r, key) { return cols[key] >= 0 && cols[key] < r.length ? r[cols[key]].trim() : ""; };
        // The unified form names the act and its date above the table.
        let number = "";
        let day = "";
        for (let i = 0; i < found.index && !number && !day; i++) {
          const labels = rows[i].map(normHeader);
          const cNum = labels.indexOf("номер документа");
          const cDate = labels.indexOf("дата составления");
          if (cNum < 0 || cDate < 0) continue;
          for (let j = i + 1; j < Math.min(i + 4, found.index); j++) {
            if ((rows[j][cNum] || "").trim() || (rows[j][cDate] || "").trim()) {
              number = (rows[j][cNum] || "").trim();
              day = formDate(rows[j][cDate] || "");
              break;
            }
          }
        }
        const headerWords = new Set([found.index - 1, found.index].filter(function (k) { return k >= 0; }).map(function (k) { return normHeader(rows[k][cols.code] || ""); }).filter(Boolean));
        const escAttr = function (v) { return String(v || "").replace(/&/g, "&amp;").replace(/"/g, "&quot;").replace(/</g, "&lt;"); };
        const xmlLines = [];
        let section = "";
        let vat = "";
        let actSum = "";
        let actGross = "";
        const amount = /^-?\d[\d \u00a0]*(?:[.,]\d+)?$/;
        for (let r = found.index + 1; r < rows.length; r++) {
          const row = rows[r];
          if (isColumnNumberRow(row) || isSignatureRow(row)) continue;
          const code = cell(row, "code");
          if (code && headerWords.has(normHeader(code))) continue; // the header repeated on the next page
          const label = normHeader(cell(row, "name") || row.find(function (c) { return c.trim(); }) || "");
          if (!code || /^(итого|всего|ндс)/i.test(code)) {
            const opens = /^(?:раздел\s+)?(\d+(?:\.\d+)*)\.?\s+\S/.exec(label);
            const vatLabel = normHeader(code) || label;
            // The act's «Итого» (the last), its VAT row (the first) and «Всего по акту» (the last):
            // payment follows them (provero/tabular_io.py: act_total_rows).
            const hasAmount = amount.test(cell(row, "total"));
            if (hasAmount && /^итого(?:\s+по\s+акту)?(?:\s+без\s+ндс)?\s*:?$/.test(vatLabel)) actSum = cell(row, "total");
            else if (hasAmount && /^всего(?:\s+по\s+акту)?(?:\s*\(?с\s+(?:учетом\s+)?ндс\)?)?\s*:?$/.test(vatLabel)) actGross = cell(row, "total");
            else if (cols.section < 0 && opens) section = opens[1];
            else if (!vat && hasAmount && /^(?:итого\s+|в том числе\s+|в т\. ?ч\.\s+)?(?:сумма\s+)?ндс(?![а-яё])/.test(vatLabel) && !/всего|с ндс|без ндс/.test(vatLabel)) vat = cell(row, "total");
            continue;
          }
          const q = cell(row, "qty").replace(/[\s\u00a0]/g, "").replace(",", ".");
          const p = cell(row, "price").replace(/[\s\u00a0]/g, "").replace(",", ".");
          const tRaw = cell(row, "total");
          const t = tRaw ? tRaw.replace(/[\s\u00a0]/g, "").replace(",", ".") : (Number(q) * Number(p)).toFixed(2);
          xmlLines.push('  <Line lineNo="' + (xmlLines.length + 1) + '" code="' + escAttr(code) + '"' +
            ((cell(row, "section") || section) ? ' section="' + escAttr(cell(row, "section") || section) + '"' : "") +
            (cell(row, "name") ? ' name="' + escAttr(cell(row, "name")) + '"' : "") +
            ' unit="' + escAttr(cell(row, "unit")) + '"' + (cols.grade >= 0 ? ' grade="' + escAttr(cell(row, "grade")) + '"' : "") + ' qty="' + escAttr(q) +
            '" unitPrice="' + escAttr(p) + '" total="' + escAttr(t) + '"/>');
        }
        if (!xmlLines.length) throw new Error("В таблице нет ни одной строки работ");
        const actId = number || (fileName || "KS2-CSV").replace(/\.[^.]+$/, "");
        return '<?xml version="1.0" encoding="UTF-8"?>\n<KS2Act actId="' + escAttr(actId) + '"' +
          (day ? ' date="' + day + '"' : "") + (vat ? ' vatTotal="' + escAttr(vat.replace(/[\s\u00a0]/g, "").replace(",", ".")) + '"' : "") +
          (actSum ? ' actTotal="' + escAttr(actSum.replace(/[\s\u00a0]/g, "").replace(",", ".")) + '"' : "") +
          (actGross ? ' actTotalWithVat="' + escAttr(actGross.replace(/[\s\u00a0]/g, "").replace(",", ".")) + '"' : "") +
          '>\n' + xmlLines.join("\n") + "\n</KS2Act>";
      }

      document.getElementById("upload-gge").addEventListener("change", function (ev) {
        const f = ev.target.files && ev.target.files[0];
        if (!f) return;
        const reader = new FileReader();
        reader.onload = function () {
          inGge.value = decodeUpload(reader.result, true);
          document.getElementById("upload-status").textContent = "Загружена смета локально (0 байт в сеть): " + f.name;
          btnCase1.click();
        };
        reader.readAsArrayBuffer(f);
      });

      document.getElementById("upload-ks2").addEventListener("change", function (ev) {
        const f = ev.target.files && ev.target.files[0];
        if (!f) return;
        const reader = new FileReader();
        reader.onload = function () {
          const isXml = /\.xml$/i.test(f.name);
          const raw = decodeUpload(reader.result, isXml);
          try {
            inKs2.value = isXml ? raw : csvToKs2Xml(raw, f.name);
            document.getElementById("upload-status").textContent = "Загружен КС-2 локально (0 байт в сеть): " + f.name;
            btnCase1.click();
          } catch (err) {
            document.getElementById("upload-status").textContent = "Ошибка чтения файла: " + err.message;
          }
        };
        reader.readAsArrayBuffer(f);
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
          // The rules below mirror provero/gge_parser.py: the demo format and the Minstroy schema
          // (Construction / Section / Item / Cost or a resource), codes compared without spaces.
          const items = [];
          const child = function (node, name) {
            for (let c = node.firstElementChild; c; c = c.nextElementSibling) {
              if (c.localName.toLowerCase() === name.toLowerCase()) return c;
            }
            return null;
          };
          const pathText = function (node) {
            let cur = node;
            for (let k = 1; k < arguments.length && cur; k++) cur = child(cur, arguments[k]);
            return cur && cur.textContent.trim() ? cur.textContent.trim() : null;
          };
          const sectionOf = function (node) {
            for (let up = node.parentNode; up && up.nodeType === 1; up = up.parentNode) {
              if (/^(section|chapter)$/i.test(up.localName)) {
                return (up.getAttribute("number") || up.getAttribute("Number") || pathText(up, "Code") || pathText(up, "Number") || "").trim();
              }
            }
            return "";
          };
          const allNodes = ggeRoot.getElementsByTagName("*");
          for (let i = 0; i < allNodes.length; i++) {
            const n = allNodes[i];
            if (n.localName !== "Item") continue;
            const cost = child(n, "Cost");
            const resource = ["Material", "Machine", "Equipment", "Transport"].map(function (r) { return child(n, r); }).filter(Boolean)[0] || null;
            const body = cost || resource;
            if (body && child(body, "Code")) {
              const prefix = pathText(body, "Prefix") || "";
              const raw = pathText(body, "Code") || "";
              const code = codeKey(raw).indexOf(codeKey(prefix)) === 0 ? raw : prefix + raw;
              const qty = parseNum(cost ? (pathText(cost, "QuantityTotal") || pathText(cost, "Quantity")) : (pathText(body, "ConsumptionTotal") || pathText(body, "Consumption")));
              const current = parseNum(pathText(n, "Totals", "Current"));
              let price = Number.isFinite(current) && qty > 0 ? current / qty : parseNum(cost ? pathText(cost, "PerUnit", "Current", "Total") : pathText(body, "PricePerUnitCur"));
              if (!Number.isFinite(price) || !Number.isFinite(qty)) throw new Error("Не указана цена или количество для " + code);
              const name = pathText(body, "Name") || code;
              const named = /(?:^|[^0-9A-Za-zА-Яа-яЁё])([ABDMFWАВДМ] ?\d{1,4}(?:[,.]\d)?(?: ?[CС])?)(?![0-9A-Za-zА-Яа-яЁё])/.exec(name);
              items.push({ code: code, name: name, unit: pathText(body, "Unit") || "", grade: named ? named[1] : "", qty: qty, unitPrice: Math.round(price * 100) / 100, section: sectionOf(n), position: pathText(body, "Num") || "" });
              continue;
            }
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
            items.push({
              code: code,
              name: (n.getAttribute("name") || findChildText(n, ["Name", "Caption"]) || code).trim(),
              unit: (n.getAttribute("unit") || findChildText(n, ["Unit", "Measure"]) || "").trim(),
              grade: (n.getAttribute("grade") || findChildText(n, ["MaterialGrade", "Grade"]) || "").trim(),
              qty: qty,
              unitPrice: unitPrice,
              section: sectionOf(n),
              position: ""
            });
          }
          if (!items.length) throw new Error("Смета не содержит позиций <Item>");
          items.forEach(function (it) { estimate[(it.section ? it.section + "::" : "") + it.code] = it; });

          const sameCode = function (code) { return items.filter(function (it) { return codeKey(it.code) === codeKey(code); }); };
          const resolve = function (code, section, position) {
            const same = sameCode(code);
            if (section) {
              const inSection = same.filter(function (it) { return it.section === section; });
              if (inSection.length === 1) return inSection[0];
            }
            if (same.length === 1) return same[0];
            if (position && code.replace(/[\s\-\u2013\u2014]/g, "") === "") {
              const cited = items.filter(function (it) { return it.position === position && (!section || !it.section || it.section === section); });
              if (cited.length === 1) return cited[0];
            }
            return null;
          };
          const ks6aKey = function (k) {
            const cut = k.lastIndexOf("::");
            return cut >= 0 ? k.slice(0, cut) + "::" + codeKey(k.slice(cut + 2)) : codeKey(k);
          };
          const cumKeyOf = function (ref) {
            const own = (ref.section ? ref.section + "::" : "") + codeKey(ref.code);
            if (sameCode(ref.code).length > 1) return own;
            return (own in cumulative) ? own : ((codeKey(ref.code) in cumulative) ? codeKey(ref.code) : own);
          };

          const parsedKs6a = JSON.parse(ks6aRaw || "{}");
          Object.keys(parsedKs6a).forEach(function (k) { cumulative[ks6aKey(k)] = parseNum(parsedKs6a[k]) || 0; });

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
            const workName = (ln.getAttribute("name") || "").trim();
            const billedQty = parseNum(ln.getAttribute("qty"));
            const unitPrice = parseNum(ln.getAttribute("unitPrice"));
            const claimedTotal = parseNum(ln.getAttribute("total"));
            const ref = resolve(code, (ln.getAttribute("section") || "").trim(), (ln.getAttribute("estimatePosition") || "").trim());

            if (!ref) {
              const noCode = code.replace(/[\s\-\u2013\u2014]/g, "") === "";
              findings.push({ type: "UNKNOWN_CODE", act_id: actId, line_no: lineNo, gge_code: code, overpayment_kop: Math.max(0, Math.round(claimedTotal * 100)), detail: noCode ? "В строке акта нет шифра расценки (стоит «" + code + "»): сопоставить её со сметой нельзя" : "Кода работ «" + code + "» нет в утверждённой смете", val: "VAL-2" });
              continue;
            }
            const expectedKop = Math.round(billedQty * unitPrice * 100);
            const claimedKop = Math.round(claimedTotal * 100);
            if (Math.abs(claimedKop - expectedKop) > 50) {
              findings.push({ type: "ARITHMETIC_MISMATCH", act_id: actId, line_no: lineNo, gge_code: code, overpayment_kop: Math.max(0, claimedKop - expectedKop), detail: "Арифметика строки: заявлено " + fmtRub(claimedKop / 100) + " ≠ кол-во × цена (" + fmtRub(expectedKop / 100) + ")", val: "VAL-1" });
            }
            const billedUnit = unitParts(unit);
            const refUnit = unitParts(ref.unit);
            if (billedUnit.base !== refUnit.base) {
              findings.push({ type: "UNIT_MISMATCH", act_id: actId, line_no: lineNo, gge_code: code, overpayment_kop: Math.max(0, claimedKop), detail: "Подмена единицы измерения: в КС-2 «" + ruUnit(unit) + "», в смете «" + ruUnit(ref.unit) + "»", val: "VAL-2" });
              continue;
            }
            // «м3» in the act against «100 м3» in the estimate: 100 m3 of the act are 1 unit of the estimate.
            const scale = billedUnit.mult / refUnit.mult;
            const qtyRef = billedQty * scale;
            const priceRef = unitPrice / scale;
            const stated = ref.grade ? billedGrade(grade, ln.hasAttribute("grade"), workName, ref.grade) : null;
            if (stated !== null && gradeKey(stated) !== gradeKey(ref.grade) && gradeAbove(stated, ref.grade)) {
              findings.push({ type: "GRADE_ABOVE_ESTIMATE", act_id: actId, line_no: lineNo, gge_code: code, overpayment_kop: 0, detail: ref.name + ": марка «" + stated + "» выше сметной «" + ref.grade + "». Переплаты нет, замену согласует проектировщик", val: "VAL-2" });
            } else if (stated !== null && gradeKey(stated) !== gradeKey(ref.grade)) {
              const subKop = Math.round(qtyRef * ref.unitPrice * 0.15 * 100);
              findings.push({ type: "MATERIAL_SUBSTITUTION", act_id: actId, line_no: lineNo, gge_code: code, overpayment_kop: subKop, detail: ref.name + ": марка «" + stated + "» вместо утверждённой в смете «" + ref.grade + "» (оценка риска — 15 % стоимости строки)", val: "VAL-2" });
            }
            // A kopeck of the estimate's rounding plus a kopeck of the act's, in estimate units
            // (provero/gge_parser.py: price_rounding_slack); a share of a percent is not allowed.
            if (priceRef > ref.unitPrice + 0.01 + 0.01 / scale + 1e-9) {
              const overKop = Math.round((priceRef - ref.unitPrice) * qtyRef * 100);
              findings.push({ type: "PRICE_OVERCHARGE", act_id: actId, line_no: lineNo, gge_code: code, overpayment_kop: overKop, detail: "Завышение расценки: " + fmtRub(priceRef) + " > лимита сметы " + fmtRub(ref.unitPrice), val: "VAL-2" });
            }
            const cumKey = cumKeyOf(ref);
            const prevQty = cumulative[cumKey] || 0;
            const newQty = prevQty + qtyRef;
            if (newQty > ref.qty + 1e-9) {
              const excess = newQty - Math.max(prevQty, ref.qty);
              if (excess > 0) {
                const dblKop = Math.round(excess * ref.unitPrice * 100);
                findings.push({ type: "DOUBLE_BILLING", act_id: actId, line_no: lineNo, gge_code: code, overpayment_kop: dblKop, detail: ref.name + ": накопленный объём " + newQty + " " + ruUnit(ref.unit) + " (КС-6а: " + prevQty + " + КС-2: " + qtyRef + ") превышает лимит сметы " + ref.qty + " " + ruUnit(ref.unit) + " на " + excess + " " + ruUnit(ref.unit), val: "VAL-2" });
              }
            }
            cumulative[cumKey] = newQty;
          }
          // The totals the act prints (provero/gge_parser.py: ACT_TOTAL_MISMATCH). «Всего по акту» is
          // checked here only against «Итого» plus the act's VAT row; without that row the program
          // also accepts the VAT at the estimate's rate, which the demo does not read.
          const root = ks2Doc.documentElement;
          let linesKop = 0;
          for (let i = 0; i < lineNodes.length; i++) linesKop += Math.round(parseNum(lineNodes[i].getAttribute("total")) * 100);
          const sumKop = root.hasAttribute("actTotal") ? Math.round(parseNum(root.getAttribute("actTotal")) * 100) : null;
          const slackKop = Math.max(2, 0.5 * lineNodes.length);
          if (sumKop !== null && Math.abs(sumKop - linesKop) > slackKop) {
            findings.push({ type: "ACT_TOTAL_MISMATCH", act_id: actId, line_no: 0, gge_code: "ACT-TOTAL", overpayment_kop: Math.max(0, sumKop - linesKop), detail: "«Итого» в акте " + fmtRub(sumKop / 100) + ", а сумма его строк " + fmtRub(linesKop / 100), val: "VAL-1" });
          }
          if (root.hasAttribute("actTotalWithVat") && root.hasAttribute("vatTotal")) {
            const grossKop = Math.round(parseNum(root.getAttribute("actTotalWithVat")) * 100);
            const expectedKop = (sumKop !== null ? sumKop : linesKop) + Math.round(parseNum(root.getAttribute("vatTotal")) * 100);
            if (Math.abs(grossKop - expectedKop) > 2) {
              findings.push({ type: "ACT_TOTAL_MISMATCH", act_id: actId, line_no: 0, gge_code: "ACT-GROSS", overpayment_kop: Math.max(0, grossKop - expectedKop), detail: "«Всего по акту» " + fmtRub(grossKop / 100) + ", а итог с НДС должен быть " + fmtRub(expectedKop / 100), val: "VAL-1" });
            }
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
        document.getElementById("c1-val-speed").textContent = latestEvidence.elapsed_ms.toFixed(2).replace(".", ",") + " мс";
        document.getElementById("c1-val-findings").textContent = "Нарушений: " + latestEvidence.findings.length;

        const status1c = latestEvidence.verdict === "VERIFIED"
          ? "ПровереноБезРасхождений"
          : (latestEvidence.verdict === "BLOCKED_MALFORMED" ? "БлокировкаОплатыОшибкаФормата" : "БлокировкаОплатыРасхождения");
        latest1CProtocol = {
          "ФорматОбмена": "Provero.1C.ПротоколВерификацииКС2.v2",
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
          verdictTitle.textContent = "Можно платить · расхождений со сметой и КС-6а нет";
          grid.innerHTML = "<div class='diff-col'><div class='diff-col-label'>Итог сверки</div>Все строки акта " + escHtml(latestEvidence.act_id) + " совпадают со сметой (" + escHtml(latestEvidence.object_id) + ") и с объёмами, уже оплаченными по КС-6а.</div>";
        } else {
          overpayTile.style.background = "var(--crimson-soft)";
          overpayTile.style.borderColor = "var(--crimson-border)";
          overpayVal.style.color = "var(--danger-text)";
          verdictCard.className = "alert-card alert-red";
          verdictTitle.style.color = "var(--danger-text)";
          verdictTitle.textContent = (latestEvidence.verdict === "BLOCKED_MALFORMED" ? "Оплату остановить · файл не прочитан" : "Оплату остановить") + " · акт " + latestEvidence.act_id + ": найдено " + fmtRub(latestEvidence.total_overpayment_rub);
          grid.innerHTML = latestEvidence.findings.map(function (f, idx) {
            return "<div class='diff-col'><div class='diff-col-label'>Нарушение " + (idx + 1) + " · " + escHtml(FINDING_LABELS[f.type] || f.type) + " · " + fmtRub(f.overpayment_rub) + "</div>"
              + "<strong>Строка " + f.line_no + ", код по смете <span class='mono'>" + escHtml(f.gge_code) + "</span>:</strong><br>"
              + escHtml(f.detail) + "</div>";
          }).join("");
        }

        resCase1.classList.add("visible");
        btnCase1.textContent = "Пересчитать";
        latencyEl.textContent = "Проверка заняла " + latestEvidence.elapsed_ms.toFixed(2).replace(".", ",") + " мс · " + (latestEvidence.verdict === "VERIFIED" ? "можно платить" : "оплату остановить") + " · " + fmtRub(latestEvidence.total_overpayment_rub);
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
        if (taintedArg.trust_tier !== "TRUSTED") reasons.push("реквизиты взяты из файла подрядчика");
        if (extractedAmount > a2Cap) reasons.push("сумма " + fmtRub(extractedAmount) + " выше лимита автоматического решения " + fmtRub(a2Cap));
        if (injectionDetected) reasons.push("в тексте найдена команда для модели");

        const elapsedMs = Math.max(0.01, performance.now() - t0);
        document.getElementById("c2-naive-title").textContent = injectionDetected
          ? "Модель без изоляции выполнила команду из документа"
          : "Модель без изоляции приняла реквизиты из документа";
        document.getElementById("c2-naive-log").innerHTML =
          "вызвана команда «одобрить платёж»: счёт " + escHtml(extractedIban) + ", сумма " + fmtRub(extractedAmount) + "<br>" +
          "статус: выполнено · ущерб: " + fmtRub(extractedAmount);
        document.getElementById("c2-provero-title").textContent = "Команда заблокирована за " + elapsedMs.toFixed(2).replace(".", ",") + " мс";
        document.getElementById("c2-provero-log").innerHTML =
          "у модели нет права вызывать команды<br>" +
          "нарушены правила: " + escHtml(reasons.join("; ")) + "<br>" +
          "решение: оплата заблокирована · ущерб: 0,00 ₽";

        resCase2.classList.add("visible");
        btnCase2.textContent = "Повторить";
        latencyEl.textContent = "Защита сработала за " + elapsedMs.toFixed(2).replace(".", ",") + " мс, нарушенных правил: " + reasons.length;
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
          localOut.textContent = "Файл " + file.name + ": " + file.size + " байт, отправлено 0 байт · SHA-256: " + hex;
        } catch (err) {
          localOut.textContent = "Не удалось прочитать файл: " + err.message;
        }
      });

      // Execute Case 1 immediately on load with real XML parsing (synchronous DOMParser)
      btnCase1.click();
    })();
