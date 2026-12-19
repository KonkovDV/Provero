(function () {
      const slides = Array.from(document.querySelectorAll(".slide"));
      const counter = document.getElementById("counter");
      const btnPrev = document.getElementById("btn-prev");
      const btnNext = document.getElementById("btn-next");
      const btnMode = document.getElementById("btn-mode");
      const btnFs = document.getElementById("btn-fs");
      const btnPdf = document.getElementById("btn-pdf");
      const selTarget = document.getElementById("deck-target");

      const TARGETS = {
        mik: {
          kicker: "Что просим у Академии",
          title: "Просим трекера по продажам, выход на застройщиков Москвы и пилотные площадки",
          c1t: "1. Трекер по продажам",
          c1p: "Каждую неделю разбирать воронку: два первых аудита по 200 тыс. ₽, один-два по 400–500 тыс. ₽ и первый годовой контракт.",
          c2t: "2. Пилотные площадки Москвы",
          c2p: "Через программу пилотного тестирования выйти на застройщиков, подрядчиков реновации и банки 214-ФЗ, в первую очередь ДОМ.РФ, и проверить программу на реальных архивах.",
          c3t: "3. Партнёр и Демо-день",
          c3p: "Найти в сообществе Академии партнёра с опытом продаж застройщикам, зарегистрировать ООО и программу и прийти на Демо-день с результатом настоящего аудита.",
          foot: "Проверо.Строй · Академия инноваторов, 11-й поток"
        },
        universal: {
          kicker: "План на 2027 год",
          title: "В 2027 году — 3–4 платных аудита, 1–2 пилота и первые годовые контракты",
          c1t: "1. Аудит архива за 48 часов",
          c1p: "3–4 платные проверки обезличенных архивов: смета, акты КС-2, КС-6а. Дальше — годовая подписка за 3,0–7,8 млн ₽.",
          c2t: "2. Реальные архивы и версия 0.2",
          c2p: "1–2 пилота у застройщиков или банков 214-ФЗ, расширение для 1С, распознавание сканов и регистрация программы в Роспатенте.",
          c3t: "3. Команда",
          c3p: "Партнёр по продажам и отраслевой эксперт, чтобы к концу 2027 года выйти на 3–5 годовых контрактов.",
          foot: "Проверо.Строй · пилоты у заказчиков"
        },
        "1c_skolkovo": {
          kicker: "«1С: ИИ Вызов» · Сколково и фирма «1С» · 2027",
          title: "Сделаем расширение для 1С:УСО и 1С:ERP, которое принимает протокол проверки и придерживает оплату до решения человека",
          c1t: "1. Расширение для 1С:УСО и 1С:ERP",
          c1p: "Протокол с контрольным кодом уже есть. Расширение будет проверять код и придержит оплату акта с расхождениями до решения ответственного.",
          c2t: "2. Дополняем 1С:РПД",
          c2p: "1С:РПД вводит первичку, «Проверо.Строй» сверяет акт КС-2 со сметой и с КС-6а до оплаты.",
          c3t: "3. Пилоты у 2–3 строительных клиентов 1С",
          c3p: "Вход через аудит архива за 48 часов без изменений в рабочей базе 1С, регистрация в Роспатенте и в реестре российского ПО.",
          foot: "Проверо.Строй · «1С: ИИ Вызов» и Сколково"
        },
        buildup: {
          kicker: "Build UP · Сколково и ДОМ.РФ · 2027",
          title: "Проверим акты КС-2 до выдачи транша: 48 часов, без подключения к 1С",
          c1t: "1. Пробная проверка архива за 48 часов",
          c1p: "Смета в XML Минстроя или из «Гранд-Сметы» и акты из Excel проверяются на компьютере заказчика без сети. Отчёт отдельно показывает переплату по расчёту и риск.",
          c2t: "2. Контроль траншей",
          c2p: "Сверка КС-2 со сметой и КС-6а до выдачи транша. Это особенно важно, когда эскроу покрывает только 65 % долга.",
          c3t: "3. От пилота к подписке",
          c3p: "После пилота — годовая подписка за 3,0–7,8 млн ₽ в зависимости от числа актов.",
          foot: "Проверо.Строй · Build UP, ДОМ.РФ и застройщики"
        },
        corp: {
          kicker: "Корпоративные акселераторы: МТС StartUp Hub, ФРИИ, Sber500",
          title: "Проверим архив капстроя за 48 часов, ничего не меняя в корпоративной ERP и 1С",
          c1t: "1. Пилот капстроя за 48 часов",
          c1p: "Программа без сети и без сторонних пакетов проверяет архив смет и актов КС-2 и выдаёт отчёт финансовому директору и протокол для 1С.",
          c2t: "2. Продажи крупным заказчикам",
          c2p: "Выход на службы капстроя и внутреннего контроля, 3–5 годовых контрактов (15–25 млн ₽ в год) в 2027 году.",
          c3t: "3. Требования службы безопасности",
          c3p: "Данные остаются у заказчика, весь код написан основателем, распознавание сканов в версии 0.2 тоже будет работать у заказчика.",
          foot: "Проверо.Строй · корпоративные пилоты"
        }
      };

      function applyTarget(key) {
        const cfg = TARGETS[key] || TARGETS.mik;
        document.getElementById("s12-kicker").textContent = cfg.kicker;
        document.getElementById("s12-title").textContent = cfg.title;
        document.getElementById("s12-c1-t").textContent = cfg.c1t;
        document.getElementById("s12-c1-p").textContent = cfg.c1p;
        document.getElementById("s12-c2-t").textContent = cfg.c2t;
        document.getElementById("s12-c2-p").textContent = cfg.c2p;
        document.getElementById("s12-c3-t").textContent = cfg.c3t;
        document.getElementById("s12-c3-p").textContent = cfg.c3p;
        document.getElementById("s12-foot").textContent = cfg.foot;
      }

      // The public deck shows the Academy request; other programs get theirs through ?target= when the
      // PDFs are printed (scripts/export_pitch_pdf.py), so the menu is optional.
      const initialTarget = new URLSearchParams(window.location.search).get("target");
      const startTarget = initialTarget && TARGETS[initialTarget] ? initialTarget : "mik";
      if (selTarget) {
        selTarget.value = startTarget;
        selTarget.addEventListener("change", function () { applyTarget(selTarget.value); });
      }
      applyTarget(startTarget);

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

      btnMode.addEventListener("click", function () {
        document.body.classList.toggle("mode-all");
        btnMode.textContent = document.body.classList.contains("mode-all") ? "По 1 слайду (G)" : "Все слайды (G)";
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
    })();
