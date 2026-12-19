# 11. Единый глоссарий, мировые публикации, стандарты и нормативная база

Единый терминологический справочник платформы и структурированный каталог первоисточников — научных публикаций, отраслевых бенчмарков, открытых протоколов и нормативных актов, лежащих в основе архитектуры и 5-летней стратегии (2026–2031).

---

## 1. Единый глоссарий проекта

| Термин | Определение |
| :--- | :--- |
| **Actor (Исполнитель)** | Полиморфный субъект, способный выполнять `Work Unit`: человек (`HUMAN`), ИИ-агент (`AI_AGENT`), детерминированное ПО/RPA (`SOFTWARE`), физический робот (`PHYSICAL_ROBOT`), внешняя организация (`EXTERNAL_ORG`) или гибридная команда. |
| **Anti-Rubber-Stamp HITL** | Инженерно спроектированный контур участия человека, нейтрализующий предвзятость автоматизации и «иронии автоматизации» Бейнбридж через `Evidence-Diff UI`, слепой режим без подсказки ИИ и инъекцию контрольных «канареечных» кейсов (`Canary Decoys`). |
| **Authority Mandate** | Криптографически подписанный пакет делегированных полномочий (с привязкой к IAM / МЧД 63-ФЗ / AP2), задающий лимиты действий, бюджета, данных и времени с возможностью мгновенного отзыва. |
| **Autonomy Budget (A0–A5)** | Строгий регламент допустимой автономности исполнителя — от `A0` (только рекомендации) до `A5` (адаптация параметров в утверждённом коридоре). Никогда не включает право менять стратегические цели и политику. |
| **CaMeL Guard** | Механизм защиты от prompt injection *по конструкции* (по работе Google DeepMind / ETH Zurich, 2025): физическое разделение потока управления (`Control Flow`) и потока недоверенных данных (`Data Flow`) + контроль происхождения аргументов (`Data Provenance`). |
| **Commitment (Обязательство)** | Формальное социально-договорное отношение $C(\text{debtor}, \text{creditor}, p, q, \text{terms})$ (по Винограду-Флоресу и М. Сингху) с собственным конечным автоматом состояний; основа SLA и межорганизационной сети `Work Network`. |
| **Cost per Verified Outcome** | Главная продуктовая и экономическая метрика (*North Star*): полная риск-взвешенная стоимость получения одного бизнес-результата, прошедшего независимую верификацию и приёмку. |
| **CVaR (Conditional Value at Risk)** | Мера катастрофического хвостового риска (средний ущерб в наихудших $(1-\alpha)$ процентах исходов), включённая в `Work Economics Engine` для защиты от штрафов, фрода и физических аварий. |
| **Evidence Bundle / Evidence Ledger** | Неизменяемый (WORM) криптографически сцеплённый пакет доказательств (`W3C Verifiable Credentials` + `Merkle Root` + `OTel GenAI` трейсы + выписки реестров/сенсоров), привязанный к конкретному `Work Unit`. |
| **Execution Assurance OS** | Категорийное позиционирование платформы (отстройка от командных досок «Work OS» `monday.com` и конструкторов чат-ботов): операционная система гарантированного и доказуемого исполнения работы. |
| **Hard Ruin Boundary** | Жёсткий порог недопустимого ущерба (финансового, регуляторного или физического), выше которого автономное исполнение запрещено политикой независимо от потенциальной экономии. |
| **Leased Autonomy Mandate** | Короткоживущий криптографический мандат для локального `Facility Edge Gateway`, позволяющий робофлотам безопасно завершать миссии в жёстких границах при потере связи с центральным ядром. |
| **MVK (Minimal Viable Kernel)** | Минимально жизнеспособное ядро «Проверо» из 6 модулей (модульный монолит, on-prem ready), реализуемое поверх открытого MIT-задела TRL 4 для запуска коммерческих аудитов и пилотов. |
| **OCEL 2.0** | Стандарт объектно-центричных журналов событий (*Object-Centric Event Log*, В. ван дер Аалст), сохраняющий связи многие-ко-многим между бизнес-объектами для нативного `Process Mining`. |
| **VAL 0–4 (Verification Assurance Level)** | 5-уровневая шкала строгости независимой верификации — от `VAL-0` (без проверки) до `VAL-3` (детерминированная кросс-системная сверка) и `VAL-4` (криптографическое/формальное доказательство). |
| **Verified Capability Graph** | Эмпирический граф реальных способностей исполнителей с 6 уровнями достоверности (`L1 Declared` $\dots$ `L6 Context-Validated`) и байесовской оценкой надёжности в конкретных условиях. |
| **WDL (Work Definition Language)** | Декларативный строго типизированный язык спецификации исполняемой работы, описывающий намерение, критерии `Outcome`, уровни доверия к данным (`CaMeL`), требования к `Capability`, `Autonomy`, `VAL`-проверку и саги компенсации. |
| **Work Kernel** | Детерминированное ядро системы (`Plane 1`), управляющее состояниями, зависимостями, идемпотентностью, обязательствами и инвариантами независимо от конкретных LLM, ERP и роботов. |
| **Work Network** | Целевой Уровень 3 развития (2030–2031+): межорганизационная федеративная сеть исполнения, проверки и клиринга результатов работы между разными юридическими лицами, агентами и физическими операторами. |

---

## 2. Каталог мировых научных публикаций и теоретических основ

### 2.1. Экономика, теория организаций и механизмов
1. **Coase, R. H. (1937).** *The Nature of the Firm.* Economica, 4(16), 386–405. — Фундаментальная теория транзакционных издержек, объясняющая границы корпорации и их трансформацию в `Work Network`.
2. **Williamson, O. E. (1981).** *The Economics of Organization: The Transaction Cost Approach.* American Journal of Sociology. — Анализ специфичности активов, оппортунизма и контрактного управления.
3. **Holmström, B., & Milgrom, P. (1991).** *Multitask Principal-Agent Analyses: Incentive Contracts, Asset Ownership, and Job Design.* Journal of Law, Economics, & Organization. — Формализация перекоса стимулов (моральный риск и искажение прокси-метрик), обосновывающая многокритериальную верификацию.
4. **Goodhart, C. A. E. (1975).** *Problems of Monetary Management: The U.K. Experience.* — Источник Закона Гудхарта (*«Когда метрика становится целью, она перестаёт быть хорошей метрикой»*).
5. **Helmer, H. (2016).** *7 Powers: The Foundations of Business Strategy.* — Базовая венчурная рамка оценки долгосрочной защищённости бизнеса (*Moat*).
6. **Kremer, M. (1993).** *The O-Ring Theory of Economic Development.* Quarterly Journal of Economics, 108(3), 551–575. — Мультипликативная теория отказов $P = \prod q_i$, математически объясняющая экспоненциальный провал длинных агентных цепочек.
7. **Brynjolfsson, E., Rock, D., & Syverson, C. (2021).** *The Productivity J-Curve: How Intangibles Complement General Purpose Technologies.* American Economic Journal: Macroeconomics, 13(1), 333–372. — Доказательство того, что ИИ не даёт роста P&L без комплементарной организационной и управленческой инфраструктуры.
8. **Kahneman, D., Sibony, O., & Sunstein, C. R. (2021).** *Noise: A Flaw in Human Judgment.* — Природа шума в человеческих решениях; обоснование структурированной верификации и `Evidence-Diff HITL`.
9. **Pacioli, L. (1494).** *Summa de arithmetica, geometria, proportioni et proportionalita.* — Кодификация двойной бухгалтерской записи; исторический прообраз нашей модели **Double-Entry Work**.
10. **Hayek, F. A. (1945).** *The Use of Knowledge in Society.* American Economic Review, 35(4), 519–530. — «Проблема распределённого знания», доказывающая невозможность монолитного центрального Госплана и необходимость конституционного протокольного ядра.
11. **Hurwicz, L., Maskin, E., & Myerson, R. (2007 Nobel Prize Lectures).** *Mechanism Design Theory.* — Формальные условия индивидуальной рациональности (IR) и совместимости стимулов (IC) в тарификации и `Work Network`.

### 2.2. Кибернетика, когнитивная эргономика и протоколы обязательств
1. **Ashby, W. R. (1956).** *An Introduction to Cybernetics.* — Закон необходимого разнообразия (*Law of Requisite Variety*).
2. **Beer, S. (1972).** *Brain of the Firm.* — Модель жизнеспособной системы (*Viable System Model, VSM*), включая принцип ортогональности канала независимого аудита **System 3\***.
3. **Bainbridge, L. (1983).** *Ironies of Automation.* Automatica, 19(6), 775–779. — Классическая работа о деградации внимания и квалификации операторов в высокоавтоматизированных системах; основа `Anti-Rubber-Stamp HITL`.
4. **Winograd, T., & Flores, F. (1986).** *Understanding Computers and Cognition: A New Foundation for Design.* — Перспектива «Язык/Действие» (*Language/Action Perspective*), координация через циклы речевых актов и обязательств.
5. **Singh, M. P. (1999, 2008).** *An Ontology for Commitments in Multiagent Systems* / *Semantical Considerations on Dialectical and Practical Commitments.* Artificial Intelligence and Law / AAMAS. — Формальная семантика социальных обязательств и *Interaction-Oriented Programming*.
6. **van der Aalst, W. M. P. (2019–2024).** *Object-Centric Process Mining: Dealing with Divergence and Convergence in Event Data* & **OCEL 2.0 Specification.** — Фундамент объектно-центричной аналитики процессов и цифровых двойников предприятий.
7. **von Neumann, J. (1956).** *Probabilistic Logics and the Synthesis of Reliable Organisms from Unreliable Components.* In *Automata Studies* (eds. C. E. Shannon & J. McCarthy), Princeton University Press. — Фундаментальная теорема построения сколь угодно надёжной системы из шумящих компонентов через контрольные шлюзы коррекции ошибок.
8. **Denning, D. E. (1976).** *A Lattice Model of Secure Information Flow.* Communications of the ACM, 19(5), 236–243. — Формальная решётка безопасности информационных потоков.
9. **Goguen, J. A., & Meseguer, J. (1982).** *Security Policies and Security Models.* IEEE Symposium on Security and Privacy. — Формальное определение информационной неинтерференции (*Non-Interference*), лежащее в основе теоремы 1 нашего ядра (`CaMeL`).
10. **Myers, A. C., & Liskov, B. (1997).** *A Decentralized Model for Information Flow Control.* ACM SOSP. — Децентрализованный контроль потоков данных и формальное повышение доверия (*Endorsement Gate*).
11. **Sha, L. (2001).** *Using Simplicity to Control Complexity (The Simplex Architecture).* IEEE Software, 18(4), 20–28. — Фундаментальная архитектура безопасного обёртывания вероятностных/ИИ-контроллеров в сертифицированный детерминированный контур (основа `Robot Execution Runtime`).
12. **Kleppmann, M. (2017).** *Designing Data-Intensive Applications.* O'Reilly Media. — Строгие гарантии распределённой согласованности (`Fencing Tokens`, `Transactional Outbox`, идемпотентность).
13. **IETF RFC 6962 / RFC 9162.** *Certificate Transparency (Merkle Transparency Logs).* — Криптографический стандарт журналов прозрачности с внешним якорением корней Меркла.

### 2.3. Искусственный интеллект, верификация, безопасность и бенчмарки агентов (2024–2026)
1. **Debenedetti, E., Shumailov, I., Carlini, N., Tramèr, F., et al. (2025).** *Defeating Prompt Injections by Design (CaMeL: Capabilities for Machine Learning).* Google / Google DeepMind / ETH Zurich (arXiv). — Архитектурное разделение Control Flow и Data Flow + Data Provenance.
2. **Wei, J. (2025).** *Asymmetry of Verification and Verifier's Law.* — Теоретический и практический закон зависимости автоматизируемости задач от стоимости и объективности их верификации ($C_V \ll C_G$).
3. **Xu, F. F., Song, Y., Li, B., Tang, Y., Jain, K., Bao, M., Wang, Z. Z., Zhou, X., Guo, Z., Cao, M., Yang, M., Lu, H. Y., Martin, A., Su, Z., Maben, L., Mehta, R., Chi, W., Jang, L., Xie, Y., Zhou, S., & Neubig, G. (2024–2025).** *TheAgentCompany: Benchmarking LLM Agents on Consequential Real World Tasks.* Carnegie Mellon University (CMU) & Duke University (arXiv). — Эмпирический бенчмарк корпоративных задач (потолок ~30% автономного завершения).
4. **Yao, S., Shinn, N., Razavi, P., & Narasimhan, K. (2024).** *$\tau$-bench (TAU-bench): A Benchmark for Tool-Agent-User Interaction in Real-World Domains.* — Оценка надёжности агентов в транзакционных бизнес-средах с политиками.
5. **Xie, T., et al. (2024–2025).** *OSWorld: Benchmarking Multimodal Agents for Open-Ended Tasks in Real Computer Environments.* — Бенчмарк компьютерного управления в реальных ОС.
6. **OWASP GenAI Security Project (2026).** *OWASP Top 10 for Agentic Applications (ASI01–ASI10).* — Индустриальная таксономия угроз агентных систем (Goal Hijack, Tool Misuse, Identity/Privilege Abuse, Agentic Supply Chain, Unexpected Code Execution).
7. **Anthropic (2025–2026).** *Building Effective Agents & Enterprise Production Case Studies (Coinbase, Tines, Gradient Labs).* — Инженерная практика приоритета компонуемых детерминированных потоков над неконтролируемыми автономными циклами.
8. **Physical Intelligence (2024–2025).** *$\pi_0$: A Vision-Language-Action Flow Model for General Robot Control.* — Прорыв в универсальных VLA-моделях Physical AI.
9. **NVIDIA (2025–2026).** *Project GR00T & Isaac ROS.* — Платформа фундаментальных моделей, симуляции и рантайма для гуманоидов и мобильных манипуляторов.

---

## 3. Отраслевые отчёты и реальные судебные / бизнес-прецеденты (2024–2026)

1. **MIT Project NANDA (2025).** *The GenAI Divide: State of AI in Business.* — 95% корпоративных пилотов GenAI не приносят измеримого влияния на P&L из-за разрыва интеграции и обучения.
2. **Gartner (2025–2026).** *Agentic AI Strategic Predictions.* — Прогноз отмены >40% проектов агентного ИИ к концу 2027 г. и отказа 70% предприятий от решений, построенных vendor FDE, к 2028 г.
3. **McKinsey & Company (2025–2026).** *The State of AI Global Survey.* — Доля AI High Performers (≥5% EBIT) стабилизировалась на уровне ~6% организаций.
4. ***Moffatt v. Air Canada*, 2024 BCCRT 149 (British Columbia Civil Resolution Tribunal, 2024).** — Ключевой юридический прецедент: корпорация несёт полную ответственность за ошибки и галлюцинации своих AI-агентов.
5. **Кейс Klarna (2024–2025).** — Публичный разворот от полной замены поддержки ИИ к гибридной модели с обязательным человеческим контуром.
6. **Кейсы Intercom Fin & Sierra AI (2024–2026).** — Рыночное утверждение модели outcome-based pricing (оплата за решённый бизнес-исход).
7. **RAND Corporation (2024).** *The Root Causes of Failure for Artificial Intelligence Projects.* — >80% ИИ-проектов проваливаются (вдвое чаще традиционных ИТ-проектов).
8. **Boston Consulting Group (BCG, 2025).** *Where's the Value in AI?* — Правило **10-20-70** (10% алгоритмы, 20% данные/ИТ, 70% процессы, управление и люди).
9. **Ardent Partners & APQC (2025–2026).** *State of ePayables / Accounts Payable Benchmarks.* — Средняя стоимость обработки счёта \$9.84–9.90 (Best-in-Class \$2.67), 18.4–19.9% исключений/ошибок.
10. **World Commerce & Contracting — WorldCC (2025).** *Contract Value Leakage Research.* — Средняя потеря ~9% (до 15%+) годовой стоимости контрактов после подписания.
11. **Siemens / Senseye (2024–2025).** *The True Cost of Downtime.* — \$1.4 трлн/год (11% выручки) потерь Fortune Global 500 от внеплановых простоев (до \$2.3M/час в автопроме).
12. **LexisNexis Risk Solutions (2025).** *True Cost of Financial Crime Compliance* & **CAQH Index (2025)** (\$20–21 млрд/год нереализованной экономии в здравоохранении).
13. **Sequoia Capital (2026)** (*Services: The New Software*, J. Bek) & **Andreessen Horowitz / a16z (2025–2026)** (*Systems of Action*). — Главные венчурные тезисы перехода от \$300B рынка SaaS-инструментов к \$6+ трлн рынку исполняемой работы.
14. **Armilla AI (Lloyd's) & Munich Re (*aiSure*) (2025–2026).** — Рынок специализированного страхования ответственности и метрик ИИ-агентов (лимиты до \$25M+, стандарт AIUC-1).
15. **Trimble / Document Crunch (апрель 2026), Trunk Tools (\$40M Series B, 2025) и Procore / Dodge Construction Network (2026 ROI Report).** — Глобальная валидация многодокументной ИИ-верификации строительных контрактов, спецификаций и актов (SOV/КС-2): >68% AEC-компаний получают прямую экономию, пропускная способность растёт на 20–30%, средняя цена крупного строительного спора в Северной Америке превышает \$60M.
16. **Group-IB (*Heist on Autopilot*, 2025–2026) & McKinsey / Evident Insights (Banking Agentic AI).** — Анализ инцидентов скомпрометированных «теневых» агентных контуров в финсекторе и требование real-time lineage-аудита.
17. **Официальные итоги 8-го, 9-го и 10-го потоков «Академии инноваторов» и Программы пилотного тестирования МИК (`mos.ru`, `i.moscow`, `moscow.vc`, май–декабрь 2026).** — Эмпирическая база отбора и награждений Московского венчурного фонда и грантов до 2–4 млн ₽ на пилотирование в Москве (см. [17](17_academy_cohorts_8_9_10_and_global_benchmarks.md)).

---

## 4. Открытые технологические стандарты, протоколы и регуляторика (2026–2028)

| Категория | Стандарт / Нормативный акт | Статус на конец 2026 г. |
| :--- | :--- | :--- |
| **Протоколы агентов** | **MCP** (Model Context Protocol) и **A2A** (Agent2Agent Protocol) | Переданы в **Linux Foundation (Agentic AI Foundation — AAIF)**; де-факто отраслевые стандарты |
| **Агентные платежи и клиринг** | **AP2** (Agent Payments Protocol, FIDO Alliance), **ACP** (Stripe/OpenAI), **x402** (HTTP 402) | Активное внедрение мандатов (`Intent/Cart/Payment Mandates`) и микрорасчётов |
| **Безопасность и идентичность** | **SPIFFE / SPIRE** (CNCF), **Cedar** (формально верифицируемые политики), **OPA (Rego)**, **W3C Verifiable Credentials**, **OWASP Top 10 for Agentic Applications (2026)** | Промышленные стандарты zero-trust идентичности, авторизации, защиты от агентных угроз (`ASI01–ASI05`) и криптографического происхождения |
| **Наблюдаемость и исполнение** | **OpenTelemetry GenAI Semantic Conventions (`gen_ai.*`)**, **Temporal** (Durable Execution), **OCEL 2.0** | Индустриальная основа трассировки, отказоустойчивости и process intelligence |
| **Робототехника и безопасность** | **ISO 10218-1 & -2:2025** (Application-Safety + кибербезопасность), **ISO 3691-4**, **IEC 61508**, **VDA 5050 v3.0**, **Open-RMF**, **ROS 2** | Новое поколение стандартов безопасности и интероперабельности гетерогенных флотов |
| **Глобальное регулирование ИИ** | **EU AI Act (Reg. 2024/1689)** (GPAI с авг. 2026; High-Risk Annex III с 2 дек. 2027; встроенный High-Risk с 2 авг. 2028), **EU Product Liability Directive (EU) 2024/2853** (дедлайн транспонирования **9 дек. 2026** — безвиновная ответственность за ПО/ИИ), **ISO/IEC 42001**, **NIST AI Agent Standards Initiative** (фев. 2026) | Прямые драйверы обязательного аудита, логирования, человеческого надзора, страхования и идентификации агентов |
| **Регулирование в РФ** | **63-ФЗ** (МЧД и УКЭП), **Положение ЦБ РФ № 716-П** (операционный риск и СОР), **152-ФЗ** (ПДн и локализация), **187-ФЗ** (КИИ), **Реестр отечественного ПО Минцифры** | Обязательные условия эксплуатации корпоративного ИИ в российских банках и крупном бизнесе |

---

### Связанные документы
* Главная страница и навигация: [README.md](../../README.md)
* Философия и теория: [01. Суть, смысл и теоретический фундамент](01_essence_and_philosophy.md)
* Дорожная карта: [10. Стратегия, GTM-клин и 5-летняя дорожная карта](10_strategy_wedge_and_roadmap_5y.md)
