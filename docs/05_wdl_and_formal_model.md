# 05. Формальная онтология, спецификация WDL 1.0, инварианты корректности и протокол обязательств

Спецификация переводит концепцию операционной системы доказуемого исполнения работы на уровень строгой формальной модели данных, типов, архитектурных инвариантов, конечных автоматов и языка описания работы **Work Definition Language (`WDL 1.0`)**. Нумерация релизов едина во всей документации: `WDL 1.0-rc` — релиз-кандидат для MVK (2026–2027, статический валидатор уже реализован в `provero/wdl.py`), `WDL 1.0 GA` — открытая спецификация под лицензией Apache 2.0 (2028). Именно формальная модель составляет долгосрочное интеллектуальное ядро системы.

---

## 1. Формальная доменная онтология (10 первоклассных сущностей)

Доменная модель опирается на 10 первоклассных сущностей со строгими типами и жизненными циклами. Выделение **`Policy / Constraint Envelope`** в самостоятельную сущность критически важно: ограничения безопасности, регуляторики и бюджета существуют независимо от конкретного исполнителя (`Actor`) и наследуются сверху вниз по всему `Work Graph`.

```mermaid
erDiagram
    INTENT ||--|{ OUTCOME : "defines target state"
    OUTCOME ||--|{ WORK_GRAPH : "realized by"
    WORK_GRAPH ||--|{ WORK_UNIT : "decomposes into"
    WORK_UNIT }o--o{ WORK_UNIT : "depends_on / compensates"
    WORK_UNIT ||--|{ COMMITMENT : "bound by"
    ACTOR ||--o{ CAPABILITY_CLAIM : "possesses"
    ACTOR ||--|{ COMMITMENT : "assumes as debtor"
    AUTHORITY_MANDATE ||--|{ COMMITMENT : "authorizes bounds"
    POLICY_ENVELOPE ||--o{ WORK_UNIT : "constrains invariants"
    WORK_UNIT ||--|{ EVIDENCE_BUNDLE : "produces artifacts"
    EVIDENCE_BUNDLE ||--|| VERIFICATION_VERDICT : "evaluated into"
    WORK_UNIT ||--|| ECONOMIC_LEDGER_ENTRY : "settled in"
```

### Строгая семантика и инварианты сущностей

| # | Сущность | Формальное определение | Ключевые инварианты ядра |
| :---: | :--- | :--- | :--- |
| **1** | **`Intent`** | Структурированное бизнес-намерение владельца с горизонтом, приоритетом и допустимым риском | Всегда имеет ответственного человека-владельца (`owner_principal_id`); не может создаваться автономно без делегированного мандата |
| **2** | **`Outcome`** | Измеримый предикат целевого состояния реальности $P(S^*) \in \{\text{true}, \text{false}\}$ + метрики ценности | Обязан содержать формальные критерии приёмки (`acceptance_predicates`) и уровень гарантии верификации (`VAL 0–4`) |
| **3** | **`Work Unit`** | Атомарная идемпотентная единица работы с входами, типизированным выходом, бюджетом, SLA и правилом компенсации | Не может перейти в `ACCEPTED` без валидного `VerificationVerdict`; повторный запуск с тем же `idempotency_key` не дублирует побочные эффекты |
| **4** | **`Actor`** | Полиморфный субъект исполнения: `HUMAN`, `AI_AGENT`, `SOFTWARE`, `PHYSICAL_ROBOT`, `EXTERNAL_ORG`, `HYBRID_TEAM` | Имеет криптографическую идентичность (IAM / SPIFFE ID / сертификат); паспортные данные строго отделены от эмпирического профиля надёжности |
| **5** | **`Capability`** | Способность выполнять класс `Work Units` в заданном контексте с эмпирическим распределением качества $P(\text{pass} \mid \text{context})$ | Всегда привязана к одному из 6 уровней достоверности (`L1 Declared` … `L6 Context-Validated`) и имеет срок истечения (`TTL / re-verification trigger`) |
| **6** | **`Authority Mandate`** | Криптографически подписанный кортеж делегированных прав: `(grantor, grantee, scope, autonomy_level, budget_cap, expiry, revocation_ref)` | Работает по принципу *attenuation* (делегирующий не может передать прав больше, чем имеет сам); немедленно отзываем (`revocation_list`) |
| **7** | **`Policy Envelope`** | Декларативные правила (Cedar/OPA), разделение потоков данных (CaMeL) и порог недопустимого ущерба (`Hard Ruin Boundary`) | Имеет приоритет над любыми решениями AI-планировщика и AI-исполнителя |
| **8** | **`Commitment`** | Социально-договорное обязательство $C(\text{debtor}, \text{creditor}, p_{\text{pre}}, q_{\text{post}}, \text{terms})$ (по М. Сингху) | Имеет собственный конечный автомат (`CREATED → ACTIVE → DISCHARGED / VIOLATED / COMPENSATED`); основа SLA и межорганизационного клиринга |
| **9** | **`Evidence Bundle`** | Неизменяемый пакет доказательств с хэш-цепочкой (`Merkle Root`), источниками, `OTel`-трейсами и подписями (`W3C VC`) | Пишется в WORM-хранилище; строго разграничивает 5 ортогональных свойств: (1) *происхождение*, (2) *целостность байтов*, (3) *соответствие правилу*, (4) *физический факт на объекте* (требует внешнего подтверждения/осмотра, не доказывается одной подписью), (5) *юридическую значимость* |
| **10** | **`Economic Ledger Entry`** | Фактический и риск-взвешенный баланс стоимости и ценности `Work Unit` / `Outcome` | Неизменяемая двойная запись (double-entry accounting): связывает прямые затраты, HITL, ретраи, задержку, резерв риска и биллинг |

---

## 2. Архитектурные инварианты ядра и модель информационных потоков (Formal Model)

Чтобы `Work Kernel` и `WDL 1.0` обладали проверяемыми гарантиями, фиксируется формальная модель графа работы и **четыре конституционных инварианта безопасности и живучести**. В MVK v0.1 (`provero/wdl.py`, `provero/camel_guard.py`, `provero/evidence_ledger.py`) эти инварианты проверяются исполняемым кодом и автотестами CI; формальная машинная верификация переходов состояний (TLA+ / Lean 4) с генерацией контрпримеров запланирована на этап промышленного MVK v0.2 (H2 2027).

### 2.1. Формальное определение графа работы (`WorkGraph`)
Исполняемая спецификация `WDL 1.0` задаёт кортеж:

$$\mathcal{G} = \langle V, E_{\text{dep}}, E_{\text{comp}}, \mathcal{L}_{\text{sec}}, \Pi, B_{\max}, T_{\max}, \text{VAL}_{\text{req}} \rangle$$

где:
* $V = \{w_1, \dots, w_m\}$ — конечное множество атомарных `Work Units`;
* $E_{\text{dep}} \subseteq V \times V$ — **строго ациклический** ориентированный граф зависимостей (DAG: $\nexists$ циклов по $E_{\text{dep}}$); локальные циклы повторной верификации допускаются *только внутри* узла $w_i$ с жёсткой границей $k_i \le k_{\max}$;
* $E_{\text{comp}}: V \to V_{\text{comp}} \cup \{\bot\}$ — отображение компенсирующих саг для отката побочных эффектов;
* $\mathcal{L}_{\text{sec}} = (\{\text{Trusted}, \text{Verified}, \text{Untrusted}\}, \sqsubseteq)$ — решётка уровней доверия данных (по **D. Denning, 1976** и **Myers & Liskov Decentralized Information Flow Control, 1997**), где $\text{Trusted} \sqsubseteq \text{Verified} \sqsubseteq \text{Untrusted}$, а переход из $\text{Untrusted}$ в $\text{Verified}$ (повышение доверия — *endorsement*) разрешён **исключительно** через независимый шлюз верификации с уровнем $\text{VAL} \ge \text{VAL}_{\text{req}}$.

### 2.2. Четыре конституционных инварианта `Work Kernel` (свойства корректности)

1. **Инвариант 1 (Информационная неинтерференция — *CaMeL Non-Interference*, Goguen–Meseguer / Denning):**
   Для любых двух состояний входных данных $D_1, D_2$, совпадающих на всех входах класса `Trusted` и различающихся только на входах класса `Untrusted` (например, текст PDF устава или счёта со скрытой prompt injection), трасса графа потока управления (`Control Flow`) и множество вызываемых привилегированных инструментов **идентичны** до прохождения явного детерминированного шлюза верификации (`Endorsement Gate`):
   $$D_1 \equiv_{\text{Trusted}} D_2 \implies \text{ControlTrace}(\mathcal{G}, D_1) = \text{ControlTrace}(\mathcal{G}, D_2)$$
   *Следствие:* Недоверенный документ не способен добавить шаг в граф, изменить получателя платежа или повысить `Autonomy Level` (программная проверка — в `provero/camel_guard.py`, 200/200 в CI).

2. **Инвариант 2 (Сохранение двойной записи — *Double-Entry Conservation / No Self-Certification*):**
   Ни один `Work Unit` $w \in V$ не достигает состояния `ACCEPTED` без сбалансированной пары «Дебет исполнения / Кредит независимого доказательства»:
   $$\text{state}(w) = \text{ACCEPTED} \implies \exists (e \in \text{WORM},\; v \in \text{Verdicts}):\; \text{principal}(v) \neq \text{principal}(\text{exec}(w)) \;\land\; \text{VAL}(v) \ge \text{VAL}_{\text{req}}(w) \;\land\; \text{sha256}(e) \in \text{MerkleRoot}(w)$$

3. **Инвариант 3 (Монотонное сужение полномочий — *Monotonic Authority Attenuation*):**
   Для любой цепочки делегирования мандатов $m_0 \to m_1 \to \dots \to m_r$ (от юрлица/МЧД к агенту и субагенту по A2A):
   $$\text{Scope}(m_{j+1}) \subseteq \text{Scope}(m_j),\quad \text{Budget}(m_{j+1}) \le \text{Budget}(m_j),\quad \text{Autonomy}(m_{j+1}) \le \text{Autonomy}(m_j),\quad \text{TTL}(m_{j+1}) \le \text{TTL}(m_j)$$
   Ни один исполнитель не может делегировать прав больше, чем получил сам; отзыв корневого мандата $m_0$ транзитивно аннулирует всю подветвь делегирования.

4. **Инвариант 4 (Гарантированная ограниченная завершимость — *Bounded Termination*):**
   Поскольку $(V, E_{\text{dep}})$ — конечный DAG, число локальных ретраев каждого узла ограничено константой $k_{\max}$, а глобальный бюджет и время исполнения ограничены $(B_{\max}, T_{\max})$, любая трасса исполнения $\mathcal{G}$ **гарантированно завершается за конечное число шагов** в одном из терминальных состояний $\{\text{LEARNED}, \text{REJECTED}, \text{CANCELLED}\}$ (исключены «бесконечные циклы рассуждений агентов» и неконтролируемое сжигание токенов).

> **Разделение архитектурного запрета и статистического риска:** `Hard Ruin Boundary` (блокировка автономного действия свыше порога A2/A3 без человека) — это *детерминированный архитектурный запрет*; `max_false_acceptance_rate` (`≤ 0.1%`) — *статистическая целевая граница* для вероятностного контура чтения неструктурированных сканов (30% потока). Эти величины не смешиваются.

---

## 3. Work Definition Language (`WDL 1.0`) — Спецификация языка

### Чем `WDL 1.0` принципиально отличается от BPMN, LangGraph и YAML-пайплайнов

* **BPMN (Camunda, ELMA)** описывает жёсткий поток *управления шагами*, но не имеет встроенных понятий *уровня верификации (`VAL`)*, *бюджета автономности (`A0–A5`)*, *решётки доверия к данным (`taint / endorsement`)* и *риск-взвешенной экономики (`CVaR`)*.
* **LangGraph / CrewAI** описывают *граф вызовов Python/LLM*, но не имеют юридической модели полномочий, коммитментов, кросс-акторной диспетчеризации (люди + роботы + RPA + внешние контрагенты) и WORM-доказательств.
* **`WDL 1.0`** — это **декларативный строго типизированный контракт исполняемой работы**, который:
  1. Статически проверяется до исполнения (`wdl-verify`: проверка ацикличности DAG, решётки `CaMeL`, соответствия `VAL` уровню `Autonomy` и наличия `compensation_saga`).
  2. Компилируется в детерминированный граф исполнения (`Temporal Workflow` + `Cedar Policies`).
  3. Явно помечает **доверие к данным (`trust_tier: trusted | verified | untrusted`)** и **маршрут оптимизации (`fast_path | deep_path`)**.
  4. Хранится в Git с семантическим версионированием (`WDL 1.0-rc` $\rightarrow$ `WDL 1.0 GA`).

### Эталонный пример #1 (`WDL 1.0`): Основной Клин #1 — Верификация КС-2 / КС-3 против сметы (ПСД) и накопительной ведомости КС-6а (Стройка / Капстрой / 223-ФЗ)

```yaml
wdl_version: "1.0"
kind: "WorkGraphSpec"

metadata:
  id: "capex.construction.ks2_ks3_contract_verification"
  version: "1.0.0"
  domain: "construction_capex_ru"
  regulatory_tags: ["FZ-223", "KS2-KS3-KS6A", "INTERNAL-AUDIT"]
  owner_role: "director_of_capital_construction"

intent:
  summary: "Проверить закрывающий пакет КС-2/КС-3 против сметы ПСД, договора, допсоглашений и накопительной ведомости КС-6а"
  contract_value_rub: 45000000.0

outcome:
  id: "ks2_ks3_act_verified"
  verification_assurance_level: "VAL-3"
  acceptance_predicates:
    - "no_duplicate_volume_in_ks6a == true"
    - "cumulative_volumes_within_psd_estimate == true"
    - "unit_prices_match_contract_or_signed_addendum == true"
    - "no_unauthorized_material_substitution == true"
    - "ks3_running_total_reconciled == true"

data_flow_security:                        # CaMeL Information-Flow Lattice
  inputs:
    - name: "approved_psd_lsr_vor_gge"
      schema: "urn:minstroy:gge:lsr_vor_ka:2025"  # XML ГГЭ (.gge: ЛСР 421/пр, ВОР с 11.01.2025, КА v4.02+) / Гранд-Смета
      trust_tier: "trusted"                # Из доверенного реестра заказчика / банка проектного финансирования (214-ФЗ)
    - name: "historical_ks6a_ledger"
      schema: "urn:provero:schema:ks6a_ledger:v1"
      trust_tier: "trusted"
    - name: "contractor_ks2_ks3_bundle"
      schema: "urn:provero:schema:ks2_ks3:v1"
      trust_tier: "untrusted"              # Внешний пакет подрядчика (риск подмены и prompt injection)
    - name: "contract_and_addenda_pdf"
      schema: "urn:provero:schema:document:v1"
      trust_tier: "untrusted"
  invariants:
    - "untrusted_data_cannot_alter_control_flow"
    - "payment_requisites_must_come_from_trusted_erp_master"

economics_and_risk:
  currency: "RUB"
  max_direct_cost: 650.0
  sla_deadline_seconds: 600
  hard_ruin_boundary:
    max_auto_approve_overrun_rub: 0        # Любое превышение сметы блокирует автоприёмку
    max_false_acceptance_rate: 0.001

work_units:
  - id: "wu_1_parse_ks2_fast_or_deep"
    type: "tiered_extraction"
    execution_tier: "fast_path_first"      # XML/Excel -> детерминированный парсер; скан PDF -> карантинный LLM
    allowed_actor_types: ["SOFTWARE", "AI_AGENT"]
    autonomy:
      level: "A1"
      allowed_tools: []                    # CaMeL: отсутствие доступа к внешним API на этапе чтения
    output_schema: "urn:provero:schema:ks2_line_items:v1"
    verification:
      val: "VAL-3"
      checks:
        - kind: "deterministic_arithmetic_and_vat_check"
        - kind: "deterministic_quote_and_cell_anchoring"

  - id: "wu_2_extract_addenda_price_rules"
    type: "semantic_extraction"
    execution_tier: "deep_path"
    allowed_actor_types: ["AI_AGENT"]
    retry_policy:
      max_attempts: 3
      require_model_family_switch_on_retry: true   # Смена семейства модели при повторной попытке
    autonomy:
      level: "A1"
      allowed_tools: []
    output_schema: "urn:provero:schema:approved_material_and_price_changes:v1"
    verification:
      val: "VAL-2"
      checks:
        - kind: "deterministic_quote_anchoring"

  - id: "wu_3_reconcile_cumulative_ks6a_and_psd"
    depends_on: ["wu_1_parse_ks2_fast_or_deep", "wu_2_extract_addenda_price_rules"]
    type: "deterministic_rule_evaluation"
    allowed_actor_types: ["SOFTWARE"]      # Вся арифметика нарастающего итога — детерминированный код
    policy_pack: "cedar://capex/ru_ks2_ks6a_reconcile_v1.0"
    verification:
      val: "VAL-4"
      required_evidence:
        - "ks2_line_items_hash"
        - "ks6a_cumulative_diff_table"
        - "addenda_anchored_citations"
        - "cedar_decision_trace"

escalation_and_hitl:
  triggers:
    - "wu_3_reconcile_cumulative_ks6a_and_psd.detected_overrun_rub > 0"
    - "wu_3_reconcile_cumulative_ks6a_and_psd.material_mismatch_count > 0"
  routing:
    actor_pool: "cfo_kru_and_bank_214fz_monitoring"
    ui_mode: "evidence_diff_without_ai_recommendation"
    canary_injection_rate: 0.03
    sla_seconds: 3600

compensation_saga:
  on_rejection_or_timeout:
    - action: "generate_formal_discrepancy_protocol_for_contractor"
    - action: "seal_evidence_bundle_worm"
```

### Эталонный пример #2 (`WDL 1.0`): Клин #2 — Банковский KYB (Сквозная проверка полномочий юрлица)

```yaml
wdl_version: "1.0"
kind: "WorkGraphSpec"

metadata:
  id: "banking.kyb.representative_authority_check"
  version: "2.1.0"
  domain: "financial_compliance_ru"
  regulatory_tags: ["FZ-63-MCHD", "CBR-716-P", "FZ-152-PDN"]
  owner_role: "head_of_corporate_onboarding"

intent:
  summary: "Подтвердить законность полномочий представителя юрлица на открытие расчётного счёта"
  business_value_rub: 1500.0

outcome:
  id: "representative_authority_verified"
  verification_assurance_level: "VAL-3"   # Детерминированная + кросс-реестровая сверка
  acceptance_predicates:
    - "egrul_entity_active == true"
    - "mchd_cryptographic_signature_valid == true"
    - "mchd_chain_unrevoked == true"
    - "charter_constraints_satisfied == true"
    - "no_unresolvable_clause_conflict == true"

data_flow_security:                        # CaMeL Control/Data Separation
  inputs:
    - name: "application_payload"
      schema: "urn:provero:schema:kyb_app:v2"
      trust_tier: "untrusted"              # Недоверенный ввод (возможна prompt injection)
      pii_classification: "FZ152_PERSONAL"
      isolation: "on_premise_only"
    - name: "company_charter_pdf"
      schema: "urn:provero:schema:document:v1"
      trust_tier: "untrusted"              # Обрабатывается изолированным экстрактором без прав на инструменты
      isolation: "on_premise_only"
    - name: "mchd_xml_signed"
      schema: "urn:fns:mchd:003"
      trust_tier: "externally_signed"
  invariants:
    - "untrusted_data_cannot_alter_control_flow"
    - "untrusted_data_cannot_modify_policy_or_recipients"
    - "zero_external_cloud_egress_for_pii"

economics_and_risk:
  currency: "RUB"
  max_direct_cost: 120.0
  target_effective_cost: 400.0
  sla_deadline_seconds: 180
  hard_ruin_boundary:
    max_unverified_account_limit_rub: 0    # Нулевая терпимость к пропуску без VAL-3
    max_false_acceptance_rate: 0.001       # <0.1%

work_units:
  - id: "wu_1_extract_charter_clauses"
    type: "semantic_extraction"
    allowed_actor_types: ["AI_AGENT"]
    required_capabilities:
      - id: "ru_corporate_charter_clause_extraction"
        min_validation_level: "L4_PILOT_VALIDATED"
    autonomy:
      level: "A1"                          # Только структурированное извлечение, ноль побочных эффектов
      allowed_tools: []                    # Запрещён вызов ЛЮБЫХ внешних инструментов (CaMeL)
    inputs_from: ["company_charter_pdf"]
    output_schema: "urn:provero:schema:charter_authority_rules:v1" # Обязательны точные цитаты и номера страниц
    verification:
      val: "VAL-2"
      checks:
        - kind: "deterministic_quote_anchoring"   # Проверка кодом, что цитаты дословно присутствуют в PDF-источнике
        - kind: "dual_family_model_cross_check"   # Сверка второй независимой моделью при confidence < 0.95

  - id: "wu_2_verify_egrul_and_mchd_registries"
    type: "deterministic_registry_check"
    allowed_actor_types: ["SOFTWARE"]
    required_capabilities:
      - id: "fns_egrul_mchd_mcp_connector"
        min_validation_level: "L5_PRODUCTION_VALIDATED"
    autonomy:
      level: "A3"
      allowed_tools: ["mcp://fns-registry/verify-mchd", "mcp://fns-registry/get-egrul"]
    idempotency_strategy: "hash(mchd_xml_signed, date_hour)"
    verification:
      val: "VAL-4"
      checks:
        - kind: "gost_crypto_signature_verify"
        - kind: "timestamp_freshness_lt_24h"

  - id: "wu_3_reconcile_authority_rules"
    depends_on: ["wu_1_extract_charter_clauses", "wu_2_verify_egrul_and_mchd_registries"]
    type: "deterministic_rule_evaluation"
    allowed_actor_types: ["SOFTWARE"]      # Решение принимает детерминированный Policy Engine, а не LLM
    policy_pack: "cedar://banking/ru_kyb_authority_v1.0"
    verification:
      val: "VAL-4"
      required_evidence:
        - "charter_anchored_citations"
        - "egrul_signed_snapshot"
        - "mchd_chain_verification_log"
        - "cedar_decision_trace"

escalation_and_hitl:
  triggers:
    - "wu_1_extract_charter_clauses.confidence < 0.92"
    - "wu_3_reconcile_authority_rules.result == 'AMBIGUOUS_CLAUSE'"
    - "charter_mentions_two_keys_or_board_approval == true"
  routing:
    actor_pool: "bank_corporate_lawyers_tier2"
    ui_mode: "evidence_diff_without_ai_recommendation" # Режим слепого суждения Anti-Rubber-Stamp HITL
    canary_injection_rate: 0.03                        # 3% контрольных проверочных кейсов
    sla_seconds: 900

compensation_saga:
  on_rejection_or_timeout:
    - action: "mark_onboarding_hold_in_dbo"
    - action: "emit_cbr_716p_operational_event_if_anomaly"
    - action: "seal_evidence_bundle_worm"
```

> **Архитектурное свойство контракта:** LLM (`wu_1`) физически лишена прав на вызов инструментов (`allowed_tools: []`) и возвращает типизированный JSON с дословными цитатами из документа, проверяемыми детерминированным кодом по тексту PDF; итоговое решение (`wu_3`) выносит детерминированный движок Cedar поверх криптографически проверенных данных ЕГРЮЛ и МЧД (`wu_2`). Атака prompt injection в тексте устава исключена на уровне конструкции.

---

## 4. Конечные автоматы ядра (Work State Machine & Commitment State Machine)

### 3.1. Конечный автомат Work Unit (с явными инвариантами переходов)

```mermaid
stateDiagram-v2
    [*] --> PROPOSED : IntentSubmitted
    PROPOSED --> CLARIFYING : MissingContextOrAmbiguity
    CLARIFYING --> DEFINED : SpecCompleted
    PROPOSED --> DEFINED : WdlValidated
    DEFINED --> PLANNED : WorkGraphCompiled
    PLANNED --> AUTHORIZED : PolicyAndMandateApproved
    PLANNED --> REJECTED : PolicyDenied
    AUTHORIZED --> COMMITTED : ActorCommitmentSigned
    COMMITTED --> EXECUTING : ExecutionDispatched
    EXECUTING --> PAUSED : BudgetOrSafetyPause
    PAUSED --> EXECUTING : AuthorizedResume
    EXECUTING --> BLOCKED : DependencyOrInputBlocked
    BLOCKED --> EXECUTING : Unblocked
    EXECUTING --> VERIFYING : ArtifactsSubmittedToEvidence
    EXECUTING --> RECOVERING : ExecutionErrorOrTimeout
    RECOVERING --> EXECUTING : RetryWithIdempotencyKey
    RECOVERING --> COMPENSATING : RetriesExhausted
    VERIFYING --> ACCEPTED : IndependentVerificationPassed
    VERIFYING --> DISPUTED : VerificationFailedOrAppealed
    DISPUTED --> EXECUTING : ReworkDirected
    DISPUTED --> COMPENSATING : DisputeUpheldReject
    ACCEPTED --> SETTLED : EconomicsAndBillingPosted
    SETTLED --> LEARNED : CapabilityGraphUpdated
    LEARNED --> [*]
    COMPENSATING --> CANCELLED : SagaCompensated
    REJECTED --> [*]
    CANCELLED --> [*]
```

### Незыблемые инварианты автомата (Kernel Invariants)
1. **Event-Sourced Purity:** Ни один переход невозможен без неизменяемого события в журнале (`event_id`, `causal_parent_id`, `actor_principal`, `timestamp_monotonic`, `reason_code`, `signature`).
2. **Idempotency Fence:** Каждая внешняя мутация (запись в ERP, платёж, команда роботу) обязана нести детерминированный `fencing_token` + `idempotency_key`. При сетевом сбое и повторе (`RECOVERING → EXECUTING`) адаптер гарантирует семантику *at-most-once* для необратимых действий.
3. **No Self-Certification:** `actor_id`, переведший работу из `EXECUTING → VERIFYING`, **математически запрещён** как субъект события `VERIFYING → ACCEPTED`.
4. **Compensating Saga Guarantee:** Отмена после начала побочных эффектов (`EXECUTING / DISPUTED`) никогда не бывает простым `DELETE` — она обязана пройти состояние `COMPENSATING` с выполнением обратных компенсирующих операций и фиксацией доказательства отката.

### 3.2. Конечный автомат Commitment (Социальные обязательства по М. Сингху)

Для координации между департаментами, автономными агентами (A2A) и внешними подрядчиками (Work Network) каждая единица работы создаёт **формальное обязательство**:

$$C(\text{debtor}, \text{creditor}, p, q, \text{deadline}, \text{escrow\_ref})$$

| Состояние Commitment | Семантика | Допустимые переходы |
| :--- | :--- | :--- |
| **`CONDITIONAL`** | Обязательство заключено, но предусловие $p$ (например, поступление входных данных или аванса) ещё не выполнено | `ACTIVE` (когда $p$ истинно), `CANCELLED` |
| **`ACTIVE`** | Предусловие $p$ выполнено; `debtor` обязан достичь постусловия $q$ до `deadline` | `DISCHARGED`, `VIOLATED`, `DELEGATED`, `RELEASED` |
| **`DELEGATED`** | `debtor` передал обязательство субподрядчику с разрешения политики (сохраняя субсидиарную ответственность) | `DISCHARGED`, `VIOLATED` |
| **`DISCHARGED`** | `Verification Engine` подтвердил $q$ $\rightarrow$ автоматический триггер расчёта (`SETTLED`) | Терминальное |
| **`VIOLATED`** | Истёк `deadline` или `Verification` зафиксировал нарушение $q$ $\rightarrow$ автоматический расчёт штрафа / эскалация / обновление `Contractual Reliability` | `COMPENSATED`, `DISPUTED` |
| **`RELEASED` / `CANCELLED`** | `creditor` освободил `debtor` от обязательства или стороны согласовали отмену с компенсацией понесённых затрат | Терминальное |

---

## 5. Объектно-центричный журнал событий (OCEL 2.0 Event Model)

Чтобы **«Проверо»** нативно объединял исполнение (`Execution`) и аналитику/цифровой двойник предприятия (`Object-Centric Process Mining`, В. ван дер Аалст), каждое событие Work Kernel хранится в формате, совместимом со стандартом **OCEL 2.0**:

```json
{
  "event_id": "evt_01JFK9X2A8M7Q3B9Z",
  "timestamp": "2027-03-14T10:22:18.412Z",
  "activity": "work_unit.verification.passed",
  "otel_trace_id": "4bf92f3577b34da6a3ce929d0e0e4736",
  "actor_principal": "spiffe://bank.internal/verifier/cedar-kyb-v2",
  "objects": [
    {"object_id": "wu_88412", "object_type": "WorkUnit", "qualifier": "verified_target"},
    {"object_id": "app_55109", "object_type": "OnboardingCase", "qualifier": "business_case"},
    {"object_id": "mchd_9a82f", "object_type": "MChDMandate", "qualifier": "verified_artifact"},
    {"object_id": "inn_7707083893", "object_type": "LegalEntity", "qualifier": "subject"}
  ],
  "attributes": {
    "val_level": "VAL-3",
    "direct_cost_rub": 41.20,
    "latency_ms": 1840,
    "evidence_merkle_root": "sha256:9f86d081884c7d659a2feaa0c55ad015..."
  }
}
```

**Зачем это нужно на горизонте 5 лет:** Обычный лог привязан к одному `task_id` — из него невозможно понять, почему задержка проверки МЧД у одного контрагента заблокировала 14 счетов на оплату и 3 отгрузки роботами на складе. **OCEL 2.0** сохраняет граф отношений *многие-ко-многим* между всеми бизнес-объектами, давая **«Проверо»** к 2028–2029 гг. встроенный **Process Intelligence уровня Celonis + реальное исполнение уровня Temporal**.

---

### Связанные документы
* Назад: [04. Целевая 5-плоскостная архитектура системы](04_master_architecture.md)
* Далее: [06. Теория верификации, доверия и безопасности](06_verification_trust_security.md)
* Робототехника: [07. Киберфизический контур и Physical AI](07_physical_ai_and_robotics.md)
