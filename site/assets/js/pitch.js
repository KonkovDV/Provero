(function () {
      const slides = Array.from(document.querySelectorAll(".slide"));
      const counter = document.getElementById("counter");
      const btnPrev = document.getElementById("btn-prev");
      const btnNext = document.getElementById("btn-next");
      const btnMode = document.getElementById("btn-mode");
      const btnFs = document.getElementById("btn-fs");
      const btnPdf = document.getElementById("btn-pdf");

      // What we ask for, on the last slide, and the name on the cover. Its Academy text stands in pitch.html; the other
      // programmes get theirs through ?target= when the PDF is printed (scripts/export_pitch_pdf.py).
      const ASKS = {
        universal: {
          cover: "Декабрь 2026 года",
          part: "План на 2027 год",
          title: "В 2027 году — 3–4 платных аудита, 1–2 пилота\nи первые годовые контракты",
          asks: [
            ["Аудит архива за 48 часов", "Проверяем обезличенные смету, акты КС-2 и журнал КС-6а одного объекта. Если заказчику подошло, дальше годовая подписка за 3,0–7,8 млн ₽."],
            ["Пилоты", "Один-два: у застройщика или в банке. После них делаем расширение для 1С и чтение сканов."],
            ["Команда", "Ищем партнёра по продажам и сметчика, чтобы к концу года вести 3–5 годовых контрактов."]
          ]
        },
        buildup: {
          cover: "Build UP, Сколково и ДОМ.РФ",
          part: "Что предлагаем",
          title: "Проверим акты КС-2 до выдачи транша:\n48 часов, и подключать к 1С ничего не нужно",
          asks: [
            ["Пробная проверка архива", "Смета в XML и акты из Excel проверяются на компьютере заказчика. Через 48 часов он видит, где переплатил и сколько."],
            ["Контроль траншей", "Банк сверяет акт со сметой и прошлыми оплатами, прежде чем выдать деньги. Эскроу покрывает 65 % долга, остальное — его риск."],
            ["Подписка после пилота", "От 3,0 до 7,8 млн ₽ в год, цена зависит от числа актов."]
          ]
        },
        corp: {
          cover: "МТС StartUp Hub",
          part: "Что предлагаем",
          title: "Проверим архив вашей стройки за 48 часов.\nВ ERP и 1С ничего менять не нужно",
          asks: [
            ["Пилот на вашем архиве", "Обезличенные смета и акты КС-2 одного объекта. Финансовый директор получит отчёт, 1С — протокол: платить или остановить."],
            ["Выход на службы капстроя", "Познакомьте нас с теми, кто принимает работы и платит за них. Цель на 2027 год — 3–5 годовых контрактов на 15–25 млн ₽ в год."],
            ["Ваша служба безопасности", "Программа работает без интернета, данные остаются у вас. Исходный код открыт для оценки."]
          ]
        }
      };

      // A number stays on one line with its unit, a range in one piece and a dash with the word before it.
      // A line break in the text starts a new line of the heading.
      function put(id, text) {
        const lines = text
          .replace(/(\d|млн|млрд|тыс\.) (?=[а-яё₽%])/g, "$1\u00a0")
          .replace(/ —/g, "\u00a0—")
          .replace(/(\d)–(?=\d)/g, "$1–\u2060")
          .split("\n");
        const node = document.getElementById(id);
        node.textContent = lines[0];
        lines.slice(1).forEach(function (line) { node.append(document.createElement("br"), line); });
      }

      const target = ASKS[new URLSearchParams(window.location.search).get("target")];
      if (target && document.getElementById("ask-title")) {
        put("cover-part", target.cover);
        put("ask-part", target.part);
        put("ask-title", target.title);
        target.asks.forEach(function (ask, i) {
          put("ask-" + (i + 1) + "-title", ask[0]);
          put("ask-" + (i + 1) + "-text", ask[1]);
        });
      }

      let current = 0;

      function show(idx) {
        current = (idx + slides.length) % slides.length;
        slides.forEach(function (s, i) {
          s.classList.toggle("active", i === current);
        });
        counter.textContent = (current + 1) + " / " + slides.length;
      }

      btnPrev.addEventListener("click", function () { show(current - 1); });
      btnNext.addEventListener("click", function () { show(current + 1); });

      function showAll(all) {
        document.body.classList.toggle("mode-all", all);
        document.getElementById("mode-name").textContent = all ? "По 1 слайду" : "Все слайды";
      }

      btnMode.addEventListener("click", function () {
        showAll(!document.body.classList.contains("mode-all"));
      });

      btnFs.addEventListener("click", function () {
        if (!document.fullscreenElement) {
          document.documentElement.requestFullscreen && document.documentElement.requestFullscreen();
        } else {
          document.exitFullscreen && document.exitFullscreen();
        }
      });

      btnPdf.addEventListener("click", function () {
        window.print();
      });

      document.addEventListener("keydown", function (e) {
        if (e.key === "ArrowRight" || e.key === " " || e.key === "PageDown") {
          if (!document.body.classList.contains("mode-all")) {
            e.preventDefault();
            show(current + 1);
          }
        } else if (e.key === "ArrowLeft" || e.key === "PageUp") {
          if (!document.body.classList.contains("mode-all")) {
            e.preventDefault();
            show(current - 1);
          }
        } else if (e.key === "Home") {
          show(0);
        } else if (e.key === "End") {
          show(slides.length - 1);
        } else if (e.key === "g" || e.key === "G") {
          btnMode.click();
        } else if (e.key === "f" || e.key === "F") {
          btnFs.click();
        }
      });

      show(0);
      // On a phone the deck is a page to scroll: the slides stand one under another.
      if (window.matchMedia("screen and (max-width: 600px)").matches) { showAll(true); }
    })();
