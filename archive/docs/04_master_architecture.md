# 04. Целевая 5-плоскостная архитектура «Проверо»

Платформа **«Проверо» (`Provero`)** строится как **5-плоскостная контрольная архитектура (5-Plane Control Architecture)** с жёстким разделением детерминированного ядра и вероятностного интеллекта, нативной опорой на мировые открытые протоколы (`MCP`, `A2A`, `AP2/x402`, `OTel GenAI`, `SPIFFE`, `Cedar/OPA`, `VDA 5050`, `Open-RMF`, `OCEL 2.0`) и эволюцией от модульного монолита **Minimal Viable Kernel (6 модулей)** к распределённой корпоративной платформе.

---

## 1. Обоснование 5-плоскостной архитектуры

Представление корпоративной ОС работы в виде плоского вертикального стека из 15 слоёв и десятков сервисов страдает от трёх системных дефектов:
1. **Ложная линейность:** политики безопасности (`Authority`), телеметрия (`Evidence`) и учёт стоимости (`Economics`) являются сквозными реактивными контурами, перехватывающими каждое действие в реальном времени, а не шагами в конце процесса.
2. **Смешение контуров надёжности:** сбой внешнего LLM API или задержка ответа человека не должны блокировать или повреждать ядро состояний и обязательств.
3. **Избыточная переработка открытых стандартов:** к 2026–2027 гг. индустрия стандартизировала нижние слои подключения (`MCP` для инструментов, `A2A` для межагентной связи, `Temporal` для устойчивого исполнения, `OpenTelemetry GenAI` для трассировки). Платформа использует их нативно, концентрируя собственные разработки на уровне семантики, полномочий, верификации и экономики.

### Место в технологическом стеке 2026–2031

| Уровень стека | Аналог в классическом IT | Открытый стандарт 2026+ | Роль платформы |
| :--- | :--- | :--- | :--- |
| **Физические и цифровые актуаторы** | Оборудование и драйверы | ERP/1C/SAP API, LLM API, ROS 2, OEM Fleet API | Подключаются через стандартные адаптеры; вендор-нейтральны |
| **Шины инструментов и связи** | USB / POSIX / TCP/IP | **MCP** (agent ↔ tool), **A2A** (agent ↔ agent), **VDA 5050 / Open-RMF** (fleet) | Используются нативно без создания проприетарных замен |
| **Устойчивый рантайм исполнения** | Process Scheduler / WAL | **Temporal** (Durable Execution) + Event Store (PostgreSQL / Kafka) | Базовый слой живучести для долгоживущих саг и ретраев |
| **Операционное ядро работы** | **OS Kernel (Linux / Kubernetes)** | Незанятая инфраструктурная ниша | **Work Kernel:** `WDL 1.0`, `Work Graph`, `Commitments`, `Authority/CaMeL`, `Verified Capability Graph`, `Evidence & Verification`, `Work Economics` |
| **Межорганизационный клиринг** | SWIFT / VISA / DNS | **AP2 / ACP / x402** + **W3C Verifiable Credentials** | **Work Network (2029–2031):** расчёт, эскроу и арбитраж по доказанному результату |

---

## 2. Общая схема 5-плоскостной архитектуры (5-Plane Architecture)

```mermaid
flowchart TB
    EXP["EXPERIENCE AND API GATEWAY - Command Center / Work Graph Studio / Human Diff UI / REST-gRPC-Webhooks"]

    subgraph P2["PLANE 2: SEMANTIC AND INTELLIGENCE PLANE - Вероятностный контур"]
        IC["Intent-to-WDL Compiler"]
        ECG["Enterprise Context Graph - Онтология"]
        VCG["Verified Capability Graph - 6 уровней"]
        MR["Economic Matcher and Model Router"]
        OCPM["OCPM Analytics and Learning Loop"]
    end

    subgraph P1["PLANE 1: DETERMINISTIC WORK KERNEL - Ядро состояний и обязательств"]
        WR["Work Registry and WDL Static Verifier"]
        SM["Durable State Machine - поверх Temporal"]
        CM["Commitment and Saga Compensation Manager"]
        EL["Immutable OCEL 2.0 Event Log"]
    end

    subgraph P3["PLANE 3: ZERO-TRUST AUTHORITY AND ISOLATION PLANE - Контур власти и защиты"]
        ID["Workload Identity - SPIFFE / МЧД 63-ФЗ"]
        POL["Policy-as-Code Engine - Cedar / OPA"]
        AB["Autonomy Budget A0-A5 and Mandate Vault"]
        CML["CaMeL Control/Data-Flow Guard and Sandbox"]
    end

    subgraph P4["PLANE 4: UNIVERSAL EXECUTION AND PROTOCOL PLANE - Контур исполнения"]
        H_RT["Human Execution Runtime - Anti-Rubber-Stamp HITL"]
        AI_RT["AI Agent Runtime - MCP Client + A2A Bridge"]
        SW_RT["Software and RPA Runtime - ERP / 1C / BPM / PIX"]
        RB_RT["Edge Robot Execution Runtime - VDA 5050 / Open-RMF / ROS 2"]
        EXT_RT["External Provider Gateway - A2A + AP2 / x402"]
    end

    subgraph P5["PLANE 5: INDEPENDENT ASSURANCE AND ECONOMICS PLANE - Контур доказательств и ценности"]
        EC["Evidence Collector - OTel GenAI + Sensor/System Snapshots"]
        VE["Asymmetric Verification Engine - VAL 0-4"]
        EVL["Cryptographic Evidence Ledger - W3C VC + Merkle"]
        WE["Work Economics and CVaR Risk Engine"]
        STL["Billing, Settlement and Dispute Arbitrator"]
    end

    EXP --> P2
    EXP --> P1
    P2 -->|"Компилированный WDL и план"| P1
    P1 <-->|"Pre/Mid/Post-авторизация"| P3
    P1 -->|"Идемпотентный Execution Contract"| P4
    P3 -.->|"Жёсткий перехват вызовов и песочница"| P4
    P4 -->|"Телеметрия, артефакты, сенсоры"| P5
    P5 -->|"Вердикт VERIFIED / REJECTED и Acceptance"| P1
    P5 -->|"Факт стоимости и надёжности"| P2
```

### Ключевой инвариант разделения контуров (Architectural Firewall) и Физика распределённой согласованности

Между **Plane 2 (Вероятностный интеллект)** / **Plane 4 (Исполнители)** и **Plane 1 (Детерминированное ядро)** / **Plane 3 (Политики)** / **Plane 5 (Верификация)** проходит жёсткий архитектурный барьер:
1. Ни один LLM-агент (Plane 2 или Plane 4) **не имеет прямого доступа к записям ядра**, к секретам внешних систем или к изменению собственной политики (`Authority`).
2. Любой план, сгенерированный `Intent Compiler` (Plane 2), обязан пройти **статическую компиляцию и валидацию WDL** в Plane 1 и **проверку полномочий** в Plane 3 *до* начала исполнения.
3. Любой исполнитель (Plane 4) возвращает *сырые артефакты*, но **не имеет права перевести `Work Unit` в статус `ACCEPTED`** — это исключительная привилегия Plane 5 (`Verification Engine`) и уполномоченного владельца результата.

#### Строгое решение проблемы Dual-Write и Split-Brain (Распределённые системы)
Поскольку реальное исполнение затрагивает четыре независимых хранилища состояний (`Temporal History`, `PostgreSQL Event Log`, `S3 WORM Evidence` и внешнюю неидемпотентную `1С/ERP/АБС`), в архитектуре закреплены **четыре инварианта распределённой согласованности**:
1. **Единый источник юридической истины (Single Source of Truth):** Каноническим состоянием `Work Unit` и `Commitment` является **PostgreSQL Append-Only OCEL Event Log** с оптимистической блокировкой по монотонной версии (`work_version`) и паттерном **Transactional Outbox**. `Temporal` выступает исключительно *движком живучести и оркестрации* (*liveness engine*), но никогда не является альтернативным источником бизнес-состояния.
2. **Токены ограждения (Fencing Tokens, M. Kleppmann) и запись намерения до побочного эффекта:** Перед вызовом любого мутирующего внешнего API ядро атомарно записывает событие `PRE_EXECUTION_INTENT(fencing_token, idempotency_key)`. При падении воркера после успешной записи в `1С/АБС`, но *до* возврата ответа в `Temporal`, адаптер на ретрае обязан выполнить **Read-Before-Retry Reconciliation Probe** (проверку наличия транзакции по `idempotency_key` во внешней системе), исключая двойное списание или дубль документа.
3. **Контентно-адресуемые доказательства (Content-Addressed Storage — CAS):** Артефакты сначала идемпотентно записываются в `S3 WORM` с адресацией по криптографическому хэшу (`sha256`), и только после подтверждения записи ядро атомарно фиксирует переход `EXECUTING → VERIFYING` со ссылкой на `content_hash`.
4. **Двухконтурный спекулятивный конвейер (`Fast-Path / Deep-Path`) на реальных российских форматах:** ~70% структурированного потока — **обязательные XML-схемы Минстроя / Главгосэкспертизы (`.gge`: ЛСР по приказу № 421/пр, ВОР с 11 января 2025, Конъюнктурный анализ v4.02+), выгрузки «Гранд-Смета 2025/2026» (Excel), структурированные УПД/КС-2 и валидные XML МЧД/ЕГРЮЛ** — проходят `Fast-Path` (детерминированный парсер + `Cedar` + код, `<1.5 сек`, **0 вызовов LLM, 0 галлюцинаций**); тяжёлый `Deep-Path` (`CaMeL` + карантинный LLM-экстрактор + кодовая кросс-сверка со структурированным эталоном) запускается только на ~30% неструктурированных сканов PDF (договоры подряда, допсоглашения, уставы ООО, протоколы), снижая вычислительный COGS на **65%** и задержку в **5 раз**.

---

## 3. Функциональная карта подсистем по этапам эволюции

Все функциональные домены системы распределены по 5 плоскостям с чётким разделением по горизонтам реализации (`MVK` — месяцы 1–3, `Релиз 1` — месяцы 4–12, `Масштаб` — годы 2–5):

| Плоскость | Ядро (MVK: мес. 1–3) | Расширение (мес. 4–12) | Масштаб (годы 2–5) | Функциональные домены |
| :--- | :--- | :--- | :--- | :--- |
| **Plane 1. Deterministic Work Kernel** | `Work Registry`, `Work State Machine` (Temporal), `WDL Validator`, `Append-only Event Log` | `Dependency Manager`, `Commitment Manager`, `Version/Schema Registry`, `Saga Compensation` | `Cross-Org Work Contracts`, `OCEL 2.0 Global Graph`, `Impact Propagation` | Слой 4 (Work Kernel), Слой 7 (Orchestration), часть Слоя 13 (Data) |
| **Plane 2. Semantic & Intelligence** | `Model Router` (2+ LLM + on-prem), `Work Unit Templates` | `Capability Registry` (L1–L5), `Matching Engine`, `Organizational Memory` (RAG/Procedural), `Eval Framework` | `Intent Compiler`, `Outcome Modeler`, `Enterprise Context Graph`, `OCPM Process Mining`, `Dynamic Optimization` | Слой 2 (Intent & Outcome), Слой 3 (Work Intelligence), Слой 5 (Workforce & Capability), Слой 11 (Learning) |
| **Plane 3. Zero-Trust Authority & Isolation** | `Policy Engine` (Cedar/OPA), `Autonomy Budget` (A0–A3), `Secrets & Tool Gateway`, `MChD/IAM Check` | `CaMeL Control/Data Guard`, `Sandbox Manager`, `SPIFFE Workload ID`, `Risk Engine`, `Audit Manager` | `Authority Graph`, `Autonomy A4–A5`, `Safety Interface` (ISO 10218), `Tenant Hardware Isolation` | Слой 6 (Authority & Trust), Слой 14 (Security & Governance) |
| **Plane 4. Universal Execution & Protocols** | `AI Agent Runtime` (MCP), `Software/API Adapter` (ЕГРЮЛ/ERP), `Human Approval Runtime` | `A2A Protocol Bridge`, `RPA/BPM Connectors` (1C, ELMA, PIX), `Anti-Rubber-Stamp HITL UI` | `Edge Robot Execution Runtime` (VDA 5050 v3.0, Open-RMF, ROS 2), `VLA Adapters`, `External Provider Gateway` | Слой 1 (Experience — рабочие контуры), Слой 8 (Execution), Слой 12 (Integration) |
| **Plane 5. Independent Assurance & Economics** | `Evidence Registry`, `Deterministic Verification Engine` (VAL-3/4), `Basic Cost Tracker` | `OTel GenAI Collector`, `Cross-System & Ensemble Verifier`, `Unit Economics Engine` (CVaR), `SLA Manager` | `Cryptographic Evidence Ledger` (W3C VC/Merkle), `Dispute Arbitrator`, `AP2/x402 Settlement`, `Certification` | Слой 9 (Evidence & Verification), Слой 10 (Work Economics), часть Слоя 15 (Observability) |

---

## 4. Эволюция развёртывания: от MVK (6 модулей) к Enterprise Scale

Построение микросервисной архитектуры под десятки тысяч запросов до появления первых коммерческих внедрений создаёт неоправданные накладные расходы. На старте закреплён **принцип модульного монолита**:

### Стадия 1. Minimal Viable Kernel — MVK (Месяцы 1–3, команда 2–4 инженера)
Единый развёртываемый контур (**Modular Monolith** в Docker/Kubernetes, полностью способный работать **on-premise в закрытом контуре банка** без выхода в публичный интернет):
1. **Kernel Core (`Work Registry` + `State Machine` + `WDL Parser`):** PostgreSQL (транзакции + Append-only OCEL Event Log + `pgvector`) + Temporal Server (или лёгкий встроенный воркер с миграцией на Temporal).
2. **Authority & Mandate Guard (`Policy Engine` + `МЧД/IAM`):** Движок политик Cedar/OPA + модуль проверки корпоративных полномочий и лимитов (МЧД, ЕГРЮЛ, правила устава, бюджет автономности `A0–A3`).
3. **Execution & MCP Gateway (`Agent Runtime` + `Model Router`):** Python/FastAPI-адаптер поверх локальных (vLLM/Qwen/GigaChat on-prem) и облачных LLM, подключение корпоративных инструментов строго через **MCP-серверы** и разделение данных/инструкций (`CaMeL`).
4. **Independent Verification & Evidence Core:** Детерминированные правила проверки (Python/SQL/JSON-Schema + кодовая привязка каждого вывода ИИ к дословной цитате и хэшу документа) + неизменяемое S3/MinIO хранилище артефактов (WORM — Write Once Read Many).
5. **Focused HITL Workbench:** Веб-интерфейс (TypeScript/React) для 5% эскалаций в формате *Evidence-Diff* (не сырой чат, а сопоставление пункта устава/договора, данных реестра/ERP, расхождения и кнопок вердикта с обязательной причиной).
6. **Work Economics Ledger:** Автоматический расчёт себестоимости, времени, процента эскалаций и `Cost per Verified Outcome` по каждой единице работы с привязкой к внешнему финансовому/системному доказательству.

### Стадия 2. Enterprise Hybrid Edition (Месяцы 4–12)
* Выделение `Verification Engine` и `Policy Engine` в отдельные изолированные сервисы (чтобы компрометация контейнера исполнения `Agent Runtime` физически не могла затронуть контур верификации и хранилище секретов).
* Подключение **A2A Protocol Bridge** (оркестрация сторонних агентов внутри корпорации), **OpenTelemetry GenAI** трассировки и **SPIFFE/SPIRE** идентификации воркеров.
* Появление `Verified Capability Graph` (автоматическое накопление статистики надёжности моделей, промптов, сотрудников и коннекторов).

### Стадия 3. Distributed Adaptive & Cyber-Physical Scale (Годы 2–5)
* Мультирегиональные и гибридные кластеры (**Cloud Control Plane + On-Prem Data Plane + Factory Edge Gateway**).
* Событийная шина (Kafka / NATS JetStream) для потоковой телеметрии и OCPM Process Mining.
* Выделенный **Edge Robot Execution Runtime** с автономной работой при обрыве связи (детально в [07_physical_ai_and_robotics.md](07_physical_ai_and_robotics.md)).
* Межорганизационная федерация **Work Network** (обмен подписанными `W3C Verifiable Credentials` и расчёты через `AP2` / `x402` / банковский эскроу).

---

## 5. Сквозной поток исполнения (Sequence Architecture)

Ниже показан точный жизненный цикл одной высокоответственной банковской операции (*«Проверка полномочий представителя юрлица по МЧД + уставу + ЕГРЮЛ при открытии счёта»*) в 5-плоскостной архитектуре:

```mermaid
sequenceDiagram
    participant Biz as Банковская система / ДБО
    participant K as Plane 1: Work Kernel (Temporal)
    participant A as Plane 3: Authority and CaMeL
    participant E as Plane 4: AI / Software / Human
    participant V as Plane 5: Verification and Economics

    Biz->>K: POST /v1/work (Intent + Idempotency-Key + Документы)
    K->>K: Валидация WDL, создание Work Unit (PROPOSED -> PLANNED)
    K->>A: Проверка полномочий инициатора и Autonomy Budget (A2)
    A-->>K: Выдан Execution Mandate (SPIFFE token + лимит стоимости и прав)
    K->>E: Диспетчеризация шага 1: Извлечение клаузул устава (AI в CaMeL-песочнице)
    E-->>V: Артефакт 1: Структурированный JSON + цитаты + OTel-трейс
    K->>E: Диспетчеризация шага 2: Запрос ЕГРЮЛ и реестра МЧД ФНС (Детерминированный MCP)
    E-->>V: Артефакт 2: Подписанные выписки ЕГРЮЛ и XML МЧД
    K->>V: Запуск независимой верификации (VAL-3: детерминированная сверка правил)
    alt Все инварианты сошлись и нет конфликтов
        V->>V: Запись W3C VC в Evidence Ledger + расчёт Effective Cost
        V-->>K: VERIFIED -> ACCEPTED
        K-->>Biz: Webhook: Полномочия подтверждены + ссылка на Evidence Bundle
    else Обнаружен конфликт (например, лимит крупной сделки в уставе)
        V-->>K: ESCALATION_REQUIRED (причина + Evidence Diff)
        K->>E: Маршрутизация на юриста (Anti-Rubber-Stamp HITL Workbench)
        E-->>V: Подписанное решение юриста + обоснование
        V-->>K: ACCEPTED / REJECTED + обновление Capability Graph
        K-->>Biz: Итоговый вердикт + полный аудиторский след (716-П)
    end
```

---

## 6. Рекомендуемый технологический стек (Прагматичный Enterprise On-Prem Ready)

Технологический стек выбран по четырём жёстким критериям: (1) возможность полного **air-gapped / on-premise** развёртывания в банке и на заводе; (2) доступность сильных инженеров; (3) отсутствие лицензионного lock-in; (4) нативная совместимость с российским и глобальным enterprise-контуром.

| Слой | Технологии (MVK → Enterprise) | Обоснование выбора |
| :--- | :--- | :--- |
| **Work Kernel & API** | **Go** (ядро, state/policy gateway, высокая надёжность) + **Python** (AI/Verification/ML) | Go идеален для детерминированного ядра, gRPC и Temporal-воркеров; Python — безальтернативен для LLM/NLP/Data |
| **Durable Orchestration** | **Temporal** (self-hosted open-source MIT) | Промышленный стандарт durable execution: решает ретраи, многодневные ожидания HITL, идемпотентность и crash-recovery без изобретения своего движка |
| **Хранилище и аудит** | **PostgreSQL 17+** (JSONB + `pgvector` + партиционированный OCEL log) + **S3/MinIO (WORM Object Lock)** + **Redis** | Минимальное число движков на старте; WORM-режим S3 обеспечивает неизменяемость доказательств для аудиторов ЦБ и ISO 42001 |
| **Потоковые события (v2+)** | **NATS JetStream** или **Apache Kafka** | Подключается при росте нагрузки >1 000 событий/сек и для телеметрии робофлотов |
| **Policy & Identity** | **Cedar** или **OPA (Rego)** + **SPIFFE/SPIRE** + **КриптоПро / ГОСТ-подпись** (для РФ) | Формально проверяемые политики доступа; нативная поддержка корпоративных PKI и УКЭП/МЧД |
| **Протоколы AI и агентов** | **MCP (Model Context Protocol)**, **A2A (Agent2Agent)**, **LiteLLM / собственный Model Router**, **vLLM** (on-prem) | Полная независимость от вендоров LLM (OpenAI, Anthropic, Gemini, GigaChat, YandexGPT, Qwen/DeepSeek on-prem) |
| **Observability** | **OpenTelemetry (GenAI `gen_ai.*` semconv)** + **ClickHouse / Prometheus / Grafana** | Единая сквозная трассировка от бизнес-намерения до токена LLM, вызова ERP и сигнала датчика |
| **Frontend / Workbench** | **TypeScript + React/Next.js** | Единый портал: Command Center, Work Graph Studio, Evidence-Diff HITL Workbench |

---

## 7. Принцип автономной Clean-Room сборки MVK (100% собственное IP)

Стартап разрабатывает ядро и все 6 модулей MVK как **полностью автономный, юридически чистый продукт (Clean-Room IP)** без зависимостей от сторонних компаний, внешних хакатонных оферт и закрытых вендорских платформ:

| Модуль MVK v0.1 | Плоскость архитектуры | Срок базовой сборки | Артефакт для демонстрации в АИ (11 поток) |
| :--- | :--- | :---: | :--- |
| **1. Work Kernel & WDL Validator** | Plane 1 | Недели 1–3 | Валидатор `WDL 1.0-rc`, конечный автомат `Work Unit`, журнал событий `OCEL 2.0` |
| **2. Authority & CaMeL Guard** | Plane 3 | Недели 2–4 | Изоляция недоверенного PDF (`allowed_tools: []`) + Cedar-политика блокировки prompt injection |
| **3. MCP Gateway & Model Router** | Plane 2 + Plane 4 | Недели 3–5 | Переключение 2+ LLM (локальная + облачная) и адаптеры реестров/ERP через MCP |
| **4. Verification & Evidence Core** | Plane 5 | Недели 3–6 | Кодовая проверка цитат/сумм/правил (`VAL-3`) + неизменяемый `Evidence Bundle` (WORM + хэши) |
| **5. Evidence-Diff HITL Workbench** | Plane 4 (Experience) | Недели 5–7 | Рабочий экран эскалации с подсветкой расхождений без подсказки ИИ |
| **6. Work Economics Dashboard** | Plane 5 | Недели 6–8 | Живой расчёт `Cost per Verified Outcome`, SLA, доли ошибок и экономии vs ручной процесс |

---

### Связанные документы
* Назад: [03. Футурологический прогноз 2026–2031](03_futurology_5_year_horizon.md)
* Далее: [05. Формальная онтология, спецификация WDL 1.0, теоремы корректности и протокол обязательств](05_wdl_and_formal_model.md)
* Безопасность и верификация: [06. Теория верификации, доверия и безопасности](06_verification_trust_security.md)
* Робототехника: [07. Киберфизический контур и Physical AI](07_physical_ai_and_robotics.md)
