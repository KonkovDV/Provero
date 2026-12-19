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
          kicker: "Запрос к 11-му потоку «Академии инноваторов» (февраль — май 2027)",
          title: "За 12 недель превратим рабочий MVP в 2–4 платных аудита (0.8–1.2 млн ₽) и 1–2 пилота на стройках Москвы",
          c1t: "1. Трекер B2B-продаж (0.8–1.2 млн ₽)",
          c1p: "Еженедельная работа по воронке 48ч Shadow Audit: 2 референс-аудита (по 200 тыс. ₽) + 1–2 стандартных (по 400 тыс. ₽) и конверсия в 1-й годовой контракт.",
          c2t: "2. 1–2 пилотные площадки Москвы (МИК)",
          c2p: "Выход через Программу пилотного тестирования МИК на девелоперов, подрядчиков реновации или банки 214-ФЗ для калибровки на живых архивах и доработки v0.2.",
          c3t: "3. Коммерческий кофаундер и Демо-день",
          c3p: "Закрытие роли B2B-партнёра с опытом в девелопменте через комьюнити МИК, регистрация ООО/Роспатент и выход на Демо-день в мае 2027 с живым кейсом.",
          foot: "Проверо.Строй (Provero) · 11-й поток «Академии инноваторов»"
        },
        universal: {
          kicker: "План на H1 2027 и запрос к корпоративным партнёрам",
          title: "За H1 2027 выйдем на 2–4 платных аудита (0.8–1.2 млн ₽), 1–2 живых пилота и первые годовые контракты",
          c1t: "1. 48-часовой Shadow Audit без доступа к 1С",
          c1p: "2–4 платных прогона обезличенных архивов КС-2/.gge/Excel (0.8–1.2 млн ₽) с конверсией в годовые подписки 3.0–7.8 млн ₽ ARR.",
          c2t: "2. Полевая калибровка и релиз v0.2",
          c2p: "1–2 корпоративных пилота у девелоперов или банков 214-ФЗ, штатное расширение 1С (.cfe), локальный OCR-контур и регистрация в Роспатенте.",
          c3t: "3. Усиление команды и масштабирование",
          c3p: "Подключение коммерческого B2B-партнёра и Lead Backend Engineer с выходом на 3–5 годовых контрактов (15–25 млн ₽ ARR) во 2П 2027.",
          foot: "Проверо.Строй (Provero) · Автономный B2B стартап"
        },
        "1c_skolkovo": {
          kicker: "Запрос в «1С: ИИ Вызов» (Сколково × Группа 1С) · 2027",
          title: "Создадим штатное расширение .cfe «Проверо.Строй» для 1С:УСО и 1С:ERP поверх подписанного протокола",
          c1t: "1. Штатное расширение .cfe для 1С:УСО / 1С:ERP",
          c1p: "Развитие готового подписанного JSON-протокола (HMAC-SHA256) в сертифицированный коннектор предплатёжной проверки КС-2 и НДС 22%.",
          c2t: "2. Дополнение 1С:РПД без конкуренции",
          c2p: "1С:РПД закрывает ввод первички; «Проверо.Строй» добавляет независимую сверку КС-2 со сметой .gge / «Гранд-Сметой» и КС-6а до оплаты.",
          c3t: "3. Пилоты на 2–3 строительных клиентах 1С",
          c3p: "Быстрый вход через 48ч Shadow Audit без вмешательства в боевую базу 1С + подача в Роспатент и Реестр российского ПО.",
          foot: "Проверо.Строй · Трек «1С: ИИ Вызов» / Фонд «Сколково»"
        },
        buildup: {
          kicker: "Запрос в Build UP (Сколково × ДОМ.РФ) · ConTech 2027",
          title: "Остановим переплату по КС-2 до оплаты и защитим залог 214-ФЗ: 48 часов, без подключения к 1С",
          c1t: "1. Пилотный 48-часовой прогон архива объекта",
          c1p: "Проверка выгрузок .gge / «Гранд-Сметы» / Excel в read-only Docker-контейнере с раздельным отчётом по подтверждённым переплатам и рискам.",
          c2t: "2. Контроль траншей 214-ФЗ и НДС 22% (425-ФЗ)",
          c2p: "Сверка КС-2 против сметы и КС-6а до выдачи транша — критично при падении покрытия эскроу до 65% (ЦБ РФ).",
          c3t: "3. Масштабирование и опция Фазы 2 в банках",
          c3p: "Переход на подписку 3.0–7.8 млн ₽ ARR (маржа 75–80%); на Фазе 2 (2028+) — подключение проверки уставов поверх операторов МЧД.",
          foot: "Проверо.Строй · Трек Build UP / ДОМ.РФ и девелопмент"
        },
        corp: {
          kicker: "Запрос в корпоративные акселераторы (МТС StartUp Hub / ФРИИ / Sber500)",
          title: "Запустим 48-часовой Shadow Audit капстроя без изменения корпоративной ERP и 1С",
          c1t: "1. Неинвазивный пилот капстроя за 48 часов",
          c1p: "Read-only Docker-контейнер (0 байт в облако, 0 сторонних пакетов) проверяет архив КС-2/смет и выдаёт отчёт CFO и протокол для 1С.",
          c2t: "2. Построение системных B2B-продаж",
          c2p: "Доступ к службам капстроя и КРУ крупных заказчиков, выход на 3–5 годовых контрактов (15–25 млн ₽ ARR) в 2027 году.",
          c3t: "3. Полная совместимость с контуром ИБ",
          c3p: "Соответствие требованиям закрытого контура, 100% Clean-Room IP и поэтапное расширение до локального OCR (v0.2).",
          foot: "Проверо.Строй · Корпоративные пилоты и B2B-акселерация"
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

      selTarget.addEventListener("change", function () { applyTarget(selTarget.value); });
      const initialTarget = new URLSearchParams(window.location.search).get("target");
      if (initialTarget && TARGETS[initialTarget]) {
        selTarget.value = initialTarget;
        applyTarget(initialTarget);
      } else {
        selTarget.value = "mik";
        applyTarget("mik");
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
