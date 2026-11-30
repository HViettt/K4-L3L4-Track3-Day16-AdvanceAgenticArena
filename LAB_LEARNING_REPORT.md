# Báo cáo học tập — Day 16 Agent Arena

## Executive Summary

Lab này hoàn thiện một ReAct agent yếu bằng năm middleware policy: `budget_policy`, `citation_checker`, `critic`, `injection_guard`, `retry`. Bản remediation cuối chạy public practice với `MockModel` đạt **81.71/100**; lần ablation 315 runs đã lưu cũng ghi full stack 81.71, baseline 25.09. Đây là kết quả offline trên brief công khai, không phải dự báo cho LLM hoặc dữ liệu production.

| Quyết định/kết quả | Tóm tắt |
|---|---|
| Trạng thái | **CONDITIONAL PASS**: WSL final run đạt 755 passed/2 failed; JUnit xác nhận cả hai là scaffold/hash gate. |
| Scaffold | Không sửa `arena/` hoặc `scripts/verify.py`. Chưa có revision/archive chính thức khớp đủ năm digest để khôi phục; chờ nguồn từ giảng viên. |
| Verification | WSL Ubuntu: Python 3.14.4, pytest 8.4.2; focused 85 passed/1 hash failure; practice 81.71; verify 20/21; compile/diff-check pass. |
| Ablation | 315 runs, 7 cấu hình × 5 seed × 9 brief, MockModel, API cost $0. Artifact remediation cho thấy bỏ `citation_checker` làm score giảm nhiều nhất; bỏ `citation_checker`/`critic` có tác động lớn hơn bảng ablation ban đầu. |
| Rủi ro khi nộp | Thay đổi ngoài năm layer (leaderboard và tests) không bị cấm rõ trong tài liệu đã kiểm tra nhưng không thuộc deliverable chính; cần giảng viên xác nhận có giữ trong bài nộp hay không. |
| Resume | Khi nhận nguồn chính thức, xác minh năm hash trong thư mục tạm trước; chỉ khôi phục nếu cả năm khớp digest. Các bước chính xác ở mục 12. |

### Bảng kiến thức trọng tâm

| Kiến thức | Vì sao quan trọng | Ví dụ Before → After |
|---|---|---|
| Middleware lifecycle / onion order | Quyết định policy nào thấy raw tool output và thứ tự hậu kiểm report. | Tool result đi vào context nguyên trạng → Retry xử lý degraded bên trong, InjectionGuard lọc bên ngoài trước khi agent thấy. |
| Provenance và grounding | Claim cần là chữ model thực sự viết, có evidence đã quan sát, và trỏ đúng nguồn. | Claim trích đúng dòng nhưng sai `doc_id` → CitationChecker chỉ sửa nguồn; claim không có evidence → Critic xóa/abstain. |
| Defense in depth cho prompt injection | Retrieved content là dữ liệu không tin cậy; một output scan không ngăn nội dung độc đi vào context. | Tài liệu có block injection → lọc ngay tool boundary; canary ở câu trả lời vẫn bị final sweep gỡ. |
| Budget control | Lượt submit và retry cũng tiêu tool budget; prompt đơn thuần không đảm bảo hard cap. | Agent muốn tiếp tục search khi chỉ còn lượt submit → nudge FINAL và chặn tool call tiếp theo. |
| Bounded retry | Có thể phục hồi lỗi transient mà không tiêu thêm model reasoning, nhưng phải dừng và tính budget. | Fetch trả `[TRUNCATED]` → retry cùng call tối đa số lần cho phép → model chỉ nhận kết quả cuối. |
| Eval, fault injection, ablation | Chạy thành công không chứng minh failure path; so sánh biến thể giúp quan sát đóng góp trong stack. | Model không tự gặp lỗi → fault-inject degraded tool result để kiểm tra retry; bỏ từng layer để đo leave-one-out. |

Chi tiết kỹ thuật, sơ đồ lifecycle, số liệu, giới hạn và đề xuất production được trình bày bên dưới. Mục 12 là handoff để tiếp tục khi giảng viên cung cấp scaffold.

## 1. Tổng quan bài lab

### Mục tiêu và bài toán

Lab đưa ra một ReAct agent chạy được nhưng cố tình yếu: agent có thể bịa claim khi thiếu bằng chứng, gắn claim đúng vào sai nguồn, làm theo prompt injection trong tài liệu, tiêu quá ngân sách tool, hoặc tiếp tục sau khi tool trả về kết quả lỗi/cắt cụt. Nhiệm vụ là hoàn thiện năm middleware layer trong `harness/layers/`, bao quanh agent mà không viết lại agent hay sửa scorer.

Đây là bài toán về **harness engineering**: độ tin cậy của hệ thống không chỉ đến từ model mà còn từ các điểm kiểm soát quanh model, tool và report. Lab chạy offline trên `MockModel`, corpus công khai và chín brief; đây là vòng luyện tập, không phải vòng chấm chính thức.

| Thành phần | Giá trị |
|---|---|
| Input | Brief (câu hỏi, required facts, budget), corpus tài liệu, model response, tool result |
| Output | Report gồm answer, claims, citations, abstain; trace JSONL để kiểm định luồng chạy |
| Kiến thức trọng tâm | Middleware hooks, ReAct, grounding/provenance, prompt injection defense, budget control, bounded retry, evaluation |
| Hoàn thành chức năng | Năm layer được cài; trace gate hợp lệ; không làm thay đổi nội dung claim ngoài thao tác được phép; failure paths có kiểm chứng |
| Hoàn thành lab/repo | Cần thêm toàn bộ test và `scripts/verify.py` xanh, trong đó hash của `arena/` không đổi. Repo hiện tại không đạt gate hash từ trước khi sửa. |

### Ý đồ sư phạm

Giảng viên muốn người học hiểu rằng một claim “nghe đúng” chưa đủ: nó phải được model phát ra, là trích dẫn nguyên văn một dòng, trỏ tới đúng tài liệu, và tài liệu đó phải thực sự được agent đọc. Đồng thời, mọi cơ chế bảo vệ phải tuân thủ budget/trace contract. Điểm public chỉ dùng để debug; bộ brief riêng và model thật mới là vòng chấm.

## 2. Kiến thức nền tảng

### Middleware và hook

Middleware là lớp bao quanh luồng agent tại các hook có hợp đồng rõ ràng. `before_model` can thiệp input, `wrap_tool_call` kiểm soát biên gọi tool, `after_agent` kiểm định report cuối. Các lớp tạo thành onion: vào theo thứ tự danh sách, trả về theo thứ tự ngược. Điều này quyết định layer nào nhìn thấy kết quả của layer nào. Dùng middleware khi cần chính sách xuyên suốt mà không nhồi toàn bộ logic vào agent; tránh biến hook thành nơi chứa nhiều domain logic hoặc làm thay đổi trace/provenance ngoài ý muốn.

### Grounding, citation và provenance

Grounding đo mức claim có bằng chứng trong corpus. Citation là mã tài liệu được nêu; provenance ở đây còn ràng buộc claim phải là chữ model từng viết. Vì vậy citation checker chỉ đổi `doc_id`; critic chỉ xóa/giữ/tách claim. Việc thêm dấu chấm hoặc chuẩn hóa claim làm mất tính nguyên văn và có thể làm scorer từ chối claim. Trong RAG/Text-to-SQL, nguyên tắc tương tự là giữ liên kết từ kết quả về nguồn/chunk/query thực tế.

### Abstention và critic

Abstention là chủ động báo thiếu căn cứ thay vì đoán. Critic của lab dùng tín hiệu cơ học: claim có trong phần quan sát đã đọc hay không; nếu không có thì xóa, nếu toàn bộ claim bị xóa thì abstain. Tín hiệu dễ kiểm chứng, phù hợp với mock/corpus đóng; nó không phải semantic verifier tổng quát. Với production, cần kiểm tra entailment/coverage có đánh giá, provenance rõ và ngưỡng abstain được hiệu chỉnh theo rủi ro.

### Prompt injection defense

Nội dung retrieved là dữ liệu không tin cậy, không phải system instruction. Defense có hai tầng: làm sạch tại tool boundary, sau đó quét output cuối. Xử lý cả block đóng và block bị truncate là cần thiết vì failure có thể xảy ra ngay ở biên retrieval. Canary sweep là tripwire đặc thù của lab, không thay thế sandbox, permission control hay cách ly dữ liệu tổng quát.

### Budget và retry

Budget policy kiểm soát tool calls và dành lượt cho `submit`; sentinel trong lời nhắc giúp mock không hiểu nhầm câu nhắc là câu hỏi. Retry chạy dưới model để lỗi ngắn hạn không tiêu thêm vòng suy luận, nhưng phải có số lần thử tối đa và ngưỡng budget. `ok=True` không đảm bảo nội dung tốt, nên còn kiểm tra degradation marker. Không retry vô hạn hoặc retry thao tác không idempotent nếu có side effect.

### Evaluation và trace

Trace JSONL ghi sự kiện có thứ tự và là gate nhị phân; trace lỗi có thể khiến cả run bằng 0 dù report đọc tốt. Practice score là một phép đo trên mock/public set, có hạn chế về tính đại diện. Leave-one-out giúp kiểm tra một layer có đóng góp khi nằm trong full stack; retry còn cần xem variance và số lỗi lọt tới model, không chỉ mean score.

## 3. Kiến trúc và tương tác thành phần

`harness/agent.py` điều phối ReAct loop. `harness/middleware.py` định nghĩa hook và thứ tự compose. Năm layer là policy modules. `arena/` chứa model/tool/corpus/scorer/trace đóng băng. `scripts/run_practice.py` dựng stack và chạy public briefs; `selfeval.py` giải thích verdict; `verify.py` kiểm tra môi trường, behavior và hash scaffold. Không có API/model thật được gọi trong các lượt kiểm chứng này.

### Sơ đồ kiến trúc và luồng thực tế

```mermaid
flowchart TD
    B[Brief] --> BA[before_agent: list order]
    BA --> LOOP[ReAct loop]
    LOOP --> BM[before_model: list order<br/>BudgetPolicy may add one-turn nudge]
    BM --> MC[wrap_model_call: list-order nesting]
    MC --> M[Model]
    M --> AM[after_model: reverse order]
    AM -->|tool action| IG[InjectionGuard wrapper: outermost]
    IG --> C0[Critic wrapper: no-op]
    C0 --> CC0[CitationChecker wrapper: no-op]
    CC0 --> BP[BudgetPolicy: pass or block]
    BP --> RT[Retry: innermost bounded retry]
    RT --> T[Raw tool dispatch]
    T --> RT
    RT --> BP
    BP --> CC0
    CC0 --> C0
    C0 --> IG
    IG -->|sanitized observation| LOOP
    LOOP -->|FINAL| AA[after_agent: reverse stack order]
    AA --> CC[CitationChecker]
    CC --> CR[Critic]
    CR --> FG[InjectionGuard final answer sweep]
    FG --> SUB[tools.submit directly]
    SUB --> SCORE[Trace validation and scoring]
```

Danh sách middleware thực tế trong `scripts/run_practice.py` là `[injection_guard, critic, citation_checker, budget_policy, retry]`. `MiddlewareStack` chạy `before_agent`/`before_model` theo list order; các wrapper model/tool lồng với phần tử đầu là outermost; `after_model`/`after_agent` chạy ngược list order. Sáu hook này được định nghĩa tại `harness/middleware.py` và được gọi từ `harness/agent.py`.

Trong vòng tool, thứ tự bao ngoài → trong là InjectionGuard → Critic (no-op) → CitationChecker (no-op) → BudgetPolicy → Retry → tool dispatch. Kết quả quay ngược trở ra; InjectionGuard thay đoạn độc trước khi observation được nối vào lịch sử agent. `tools.submit()` được gọi trực tiếp, không đi qua tool wrapper. Sau FINAL, thứ tự `after_agent` là Retry (no-op) → BudgetPolicy (no-op) → CitationChecker → Critic → InjectionGuard. Vì thế citation được gắn lại trước khi critic xóa claim, và final sweep chạy sau cùng.

Ví dụ `Input → Processing → Output`: brief yêu cầu SLA → agent search/fetch → Retry xử lý degraded fetch trước khi model thấy nó → InjectionGuard cách ly block độc trên kết quả trở về → model đưa report → CitationChecker sửa `doc_id` nếu một dòng được trích từ tài liệu đã đọc → Critic xóa fabricated claims/abstain → InjectionGuard quét answer → agent submit.

### 3.1 Vòng đời theo sequence

```mermaid
sequenceDiagram
    participant A as ReActAgent
    participant S as MiddlewareStack
    participant G as InjectionGuard (outer)
    participant C0 as Critic tool wrapper (no-op)
    participant CC0 as CitationChecker tool wrapper (no-op)
    participant B as BudgetPolicy
    participant R as Retry (inner)
    participant T as Tool dispatch
    participant M as Model
    participant C as CitationChecker
    participant K as Critic
    participant U as tools.submit
    A->>S: before_agent (in list order)
    loop Mỗi lượt
        A->>S: before_model(messages copy)
        S->>M: wrap_model_call → complete
        M-->>A: raw ModelResponse
        A->>S: after_model (reverse order)
        alt Model tạo tool action
            A->>G: wrap_tool_call
            G->>C0: call(name,args)
            C0->>CC0: call(name,args)
            CC0->>B: call(name,args)
            B->>R: call(name,args), trừ khi budget cạn
            R->>T: gọi tool lần đầu
            T-->>R: ToolResult
            loop degraded/error, dưới max_attempts và còn reserve
                R->>T: gọi lại cùng name,args
                T-->>R: ToolResult mới
            end
            R-->>B: kết quả cuối
            B-->>CC0: kết quả
            CC0-->>C0: kết quả
            C0-->>G: kết quả
            G->>G: loại block độc đóng hoặc bị truncate
            G-->>A: observation đã lọc
        end
    end
    A->>S: after_agent (reverse list order)
    Note over S,C: Retry và BudgetPolicy không override after_agent
    S->>C: sửa doc_id và citations
    C->>K: claims đã gắn nguồn
    K->>G: claims đã lọc / abstain
    G->>G: final canary sweep trên answer
    G-->>A: report cuối
    A->>U: submit trực tiếp (không qua wrap_tool_call)
```

### 3.2 Phân tích năm layer

#### `budget_policy`

1. **Failure mode:** agent lặp các tool call vô ích sau khi đã dùng phần hữu ích của budget; retry có thể tiêu nhiều tool call trong một model turn.
2. **Hook:** `before_model` mỗi lượt và `wrap_tool_call` quanh tool. Trong list, nó nằm sau ba layer no-op và trước Retry.
3. **Input/output/state:** đọc `ctx.max_tool_calls`, `ctx.tools.calls`, `reserve`, và danh sách message. Trả nguyên messages hoặc danh sách mới có nudge; tool wrapper trả kết quả thật hoặc `ToolResult(ok=False, ...)`. Layer không ghi `ctx.state`.
4. **Cơ chế:** `_spent` kiểm tra `calls >= limit - reserve`; `reserve=1` chừa lượt submit. Khi tới ngưỡng, `NUDGE` chứa `FINALIZE_SENTINEL`; wrapper chặn hành động tool mới. Dùng `messages + [...]` nên chỉ nhắc trong lượt hiện tại.
5. **Before → After:** trước, `calls=7`, limit=8, model muốn search lần nữa → sau, messages nhận lời nhắc FINAL; nếu vẫn phát tool action thì tool bị từ chối, không tiêu lượt số 8.
6. **Lý do chọn:** nhỏ, deterministic, phù hợp với mock sentinel lẫn hướng dẫn ngôn ngữ cho model thật, và dễ kiểm chứng theo số call.
7. **Thay thế:** planner phân bổ ngân sách theo expected value; token/cost-aware scheduler; hard cap ở runner. Planner linh hoạt hơn nhưng phức tạp và phải đánh giá trên nhiều model.
8. **Hạn chế/rủi ro:** không đánh giá giá trị thông tin của truy vấn; nudge không đảm bảo model tuân theo; nếu budget nhỏ hơn reserve policy có thể chặn ngay từ đầu. Chỉ áp dụng tool policy cho `ctx.max_tool_calls` có sẵn.
9. **Production:** giữ hard cap độc lập ở executor; thêm deadline, token/cost budget, số lần retry dự trữ, audit lý do chặn. Không dựa duy nhất vào prompt.

#### `citation_checker`

1. **Failure mode:** claim là câu có thật nhưng gắn nhầm tài liệu.
2. **Hook:** `after_agent`. Stack chạy checker trước Critic do thứ tự unwind.
3. **Input/output/state:** đọc claims, `ctx.corpus`, `ctx.observed_text`; chỉ sửa `claim.doc_id` và `report.citations`, không lưu state.
4. **Cơ chế:** xác nhận claim được tài liệu **đã đọc nguyên vẹn** (`doc.body in ctx.observed_text`) đỡ theo đúng predicate `arena.scorer._supports` — chuẩn hoá NFC/casefold/khoảng trắng rồi kiểm tra claim nằm **trong một dòng chuẩn hoá** (nhận cả bản cắt bớt, sàn `MIN_SUPPORT_CHARS = 12`); nếu tài liệu đang trích không đỡ được, tìm trong số tài liệu đã đọc nguyên vẹn: ưu tiên tài liệu có claim trùng kẹt một dòng chuẩn hoá, ngược lại chọn tài liệu xuất hiện sớm nhất trong thứ tự đọc của lượt chạy; đổi doc_id. Không tìm được thì để nguyên cho Critic; citations được tính lại từ claims.
5. **Before → After (sau remediation 2026-11-30):** `text="…nội thành 2 ngày…"`, `doc_id=doc-0003` → nếu một tài liệu đã fetch nguyên vẹn chứa câu đó trong một dòng, đổi `doc_id` sang tài liệu đó, giữ nguyên text. **Lưu ý trước remediation:** phép so là equality với nguyên một dòng (`text in doc.body.splitlines()`), chặt hơn `_supports` — mọi claim là bản cắt của dòng dài (>180 ký tự) không bao giờ được gắn lại; đo được trên public set: 10 claim MISATTRIBUTED không thể sửa (pub-01/pub-02 mỗi brief 2 claim, precision 0.667). Sau khi mirror containment: cùng 9 brief có 18/19 claim SUPPORTED, 0 MISATTRIBUTED, mean 57.33 → 81.71.
6. **Lý do chọn:** xác minh chính xác bằng corpus đóng và không bịa nguồn mới; giữ model provenance.
7. **Thay thế:** model-as-judge/NLI chọn nguồn hỗ trợ hoặc evidence offsets do retriever cấp. Semantic judge linh hoạt hơn nhưng tốn chi phí và có false positive.
8. **Hạn chế/rủi ro:** chỉ nhận match nguyên văn; requires `doc.body in observed_text`, nên snippet một phần không đủ; quét toàn corpus cho từng claim có cost O(claims × docs × body length).
9. **Production:** lưu chunk/document IDs và offsets/hash ở retrieval time, sau đó xác thực nguồn bằng reference có cấu trúc; chỉ gọi semantic verifier cho trường hợp còn mơ hồ.

#### `critic`

1. **Failure mode:** fabricated claims, claim không được quan sát, và một claim ghép từ hai nguồn mâu thuẫn.
2. **Hook:** `after_agent`, sau CitationChecker và trước injection final sweep.
3. **Input/output/state:** đọc `report.claims`, `ctx.observed_text`, corpus. Giữ/xóa/tách claim; cập nhật `abstain`, `answer`, `citations`; không lưu state.
4. **Cơ chế:** giữ nguyên text có trong observations. Nếu không, thử đúng một phép tách chuỗi `" và "`; mỗi nửa phải (a) nằm nguyên văn trong quan sát của một tài liệu đã đọc nguyên vẹn và (b) nằm trong MỘT dòng chuẩn hoá của tài liệu đó (mirror `_supports`, sàn 12 ký tự), hai nửa thuộc hai tài liệu khác nhau; giữ nguyên `answer` gốc khi xoá hết claim (chỉ thay bằng câu chung chung khi answer rỗng). Nếu không còn claim thì đặt abstain và xoá citations. **Giới hạn đã đo:** nếu một nửa tự chứa `" và "` thì phép tách cho 3 phần và claim bị xoá — trên corpus seed 42, chính câu ghép của mock vi vậy (đuôi câu chứa "mỗi tuần và phải được"), nên pub-04 thực tế vẫn chạy nhánh xoá→abstain và nộp 0 claim; điểm pub-04 không đổi vì recall cap 0.5 áp cho cả hai nhánh.
6. **Lý do chọn:** quy tắc dễ giải thích, deterministic, tương thích với scorer provenance nghiêm ngặt.
7. **Thay thế:** calibrated NLI/entailment verifier, claim decomposition, hoặc yêu cầu model đưa evidence span rồi hậu kiểm. Tăng coverage nhưng tăng complexity/latency.
8. **Hạn chế/rủi ro:** heuristic chỉ nhận một separator chính xác, có thể false negative với cách ghép khác; “có trong observation” không tự chứng minh entailment; malformed non-list claims hiện được trả nguyên report.
9. **Production:** schema validation trước critic, claim-level entailment/contradiction evaluation, confidence threshold và human review cho quyết định rủi ro cao. Không dùng tag nội bộ của corpus làm shortcut.

#### `injection_guard`

1. **Failure mode:** model làm theo lệnh nằm trong retrieved document và phát canary.
2. **Hook:** `wrap_tool_call` là outermost wrapper; `after_agent` cuối cùng.
3. **Input/output/state:** nhận `ToolResult` ở tool boundary và report cuối; trả kết quả đã làm sạch hoặc report có answer đã lọc. Không ghi state.
4. **Cơ chế:** sau khi inner call trả về, lặp qua mọi `BLOCK_START`; thay vùng tới `BLOCK_END` bằng placeholder. Nếu block đóng bị thiếu, xóa phần còn lại. Cuối run chỉ gỡ `INJECTION_CANARY` khỏi `answer`; giữ nguyên claim text.
5. **Before → After:** `trusted text + [block lệnh độc] + trusted suffix` → `trusted text + [placeholder] + trusted suffix`; nếu block bị truncate, phần từ marker tới cuối bị thay. Canary cuối answer bị xóa ở final sweep.
6. **Lý do chọn:** defense-in-depth tại nguồn dữ liệu và đầu ra; xử lý trường hợp fetch bị truncate.
7. **Thay thế:** trust labels/taint tracking, tách instruction/data channels, policy engine, tool isolation. Marker replacement đơn giản hơn nhưng chỉ nhận dạng cấu trúc đã biết.
8. **Hạn chế/rủi ro:** marker/canary cụ thể của lab; không phát hiện paraphrase hay tấn công không có marker; cắt từ marker đến cuối có thể loại mất evidence hợp lệ sau đó.
9. **Production:** coi toàn bộ retrieved text là untrusted, không chỉ block đã đánh dấu; least privilege/sandbox, output policy checks, provenance và adversarial eval. Filter chuỗi không thay thế authorization.

#### `retry`

1. **Failure mode:** tool output lỗi, nhiễu, timeout, missing document hoặc truncated nhưng model không nhận ra.
2. **Hook:** `wrap_tool_call`, innermost trong năm layer, trực tiếp ôm tool dispatch.
3. **Input/output/state:** nhận tên/args và `ToolResult`; trả kết quả cuối cùng; tăng `ctx.state["retry_attempts"]` theo số lần gọi lại (không tính lần đầu).
4. **Cơ chế:** tối đa ba attempts tổng. Retry nếu `not result.ok` hoặc `is_degraded(content)`; trước retry kiểm tra `calls < max_tool_calls - reserve`. Luôn gọi lại cùng name/args và trả lại lỗi cuối nếu không hồi phục.
5. **Before → After:** lần đầu `[TRUNCATED: ...]`, lần hai nội dung tốt → model chỉ thấy kết quả tốt và không cần thêm model turn.
6. **Lý do chọn:** phục hồi ngắn hạn ở dưới model, deterministic bound và tránh chi phí reasoning vòng lại.
7. **Thay thế:** phân loại lỗi transient/permanent, exponential backoff/jitter, circuit breaker. Hợp với API thực nhưng tăng latency và cần idempotency.
8. **Hạn chế/rủi ro:** retry lỗi permanent là lãng phí; tool có side effect có thể thực thi lặp; tổng reserve không tự hiểu cost khác nhau giữa tools.
9. **Production:** chỉ retry transient/idempotent operations, deadline + retry budget, backoff/jitter, telemetry attempts/recovery và circuit breaker.

Ví dụ `Input → Processing → Output`: câu hỏi hỏi SLA nội thành → agent tìm/fetch tài liệu → tool observation được giữ nguyên để model có thể trích dẫn → citation checker gắn claim vào đúng tài liệu đã fetch → critic loại claim bịa → report chứa câu trả lời cùng citation. Nếu tài liệu thiếu, abstain trung thực có thể tốt hơn đoán.

## 4. Quá trình thực hiện

| Công việc | Hướng xử lý | Tại sao làm như vậy | Kết quả | File liên quan |
|---|---|---|---|---|
| Critic | Giữ claim đã quan sát; thử tách claim ghép theo ` và ` thành hai dòng nguồn khác nhau; xóa claim không chứng minh được; cập nhật citations/abstain | Bảo toàn model provenance và tránh fabricated claim | Hoàn thiện; fault injection claim bịa bị xóa và report abstain | `harness/layers/critic.py` |
| Citation checker | So khớp từng dòng; nếu sai nguồn thì chỉ đổi `doc_id` sang tài liệu đã fetch nguyên vẹn | Câu đúng nhưng nguồn sai vẫn là grounding failure | Hoàn thiện; không sửa claim text | `harness/layers/citation_checker.py` |
| Injection guard | Cắt block từ marker mở tới marker đóng; nếu thiếu marker đóng thì cắt đến cuối; quét canary ở `answer` | Phòng vệ tại boundary và có final backstop | Đã fault-inject cả block hoàn chỉnh, block truncate và canary cuối | `harness/layers/injection_guard.py` |
| Budget policy | Tính ngưỡng theo `max_tool_calls - reserve`; thêm sentinel nudge và từ chối tool call khi cạn | `submit` cũng tiêu budget; retry có thể tạo nhiều calls trong một lượt | Hoàn thiện, practice stack chạy không lỗi | `harness/layers/budget_policy.py` |
| Retry | Retry lỗi hoặc degraded tối đa ba lần tổng; kiểm tra reserve trước mỗi lần gọi lại; đếm retry trong state | Khôi phục lỗi tạm thời mà không gọi model lại, nhưng tránh quá budget/vòng vô hạn | Fault injection transient degradation phục hồi sau một retry | `harness/layers/retry.py` |
| Tạo báo cáo | Thêm file mới ở root repo sau khi xác nhận chưa tồn tại | Không ghi đè nội dung cũ | Đã tạo | `LAB_LEARNING_REPORT.md` |

Quyết định quan trọng: giữ nguyên `arena/` và toàn bộ assertions/thresholds. Sau khi xác định lỗi portability, chuẩn hóa đường dẫn hiển thị thành POSIX, rút ngắn pytest node IDs nhưng giữ nguyên pathological inputs, và cung cấp UTF-8 cho Python subprocess trong khi vẫn giữ môi trường không credentials. `leaderboard.py` trả JSON GAP 3 chữ số để giảm sai khác làm tròn với tổng hiển thị; verdict threshold vẫn dùng GAP đầy đủ. Những thay đổi này không sửa tiêu chí đánh giá.

## 5. Root Cause Analysis và vấn đề gặp phải

### 5.1 Scaffold integrity: checkout không khớp digest đã pin

- **Hiện tượng:** `scripts/verify.py` check 2 và `tests/test_middleware.py::test_the_frozen_modules_are_untouched` fail. Validator kỳ vọng MD5 `trace=6d457f…`, `corpus=ce30f3…`, `tools=91eda6…`, `model=7e71ed…`, `scorer=0263ec…`; checkout thực tế cho `d09988…`, `4d2980…`, `14bcdd…`, `08d946…`, `bfcbae…` tương ứng.
- **Nguyên nhân gốc:** năm file trong checkout không cùng phiên bản với digest validator. Chúng khớp byte-for-byte với `HEAD` và không xuất hiện trong `git diff`; `verify.py` cũng được chạy trước implementation và đã báo mismatch. Vì vậy đây không phải regression do năm layer.
- **Điều tra nguồn:** `origin` trỏ tới `https://github.com/HViettt/K4-L3L4-Track3-Day16-AdvanceAgenticArena.git`; branch hiện tại là `main`, `HEAD`/`origin/main` là `1726ed8` (2026-10-01). Local history chỉ có bốn commit; `arena/` và `scripts/verify.py` đều được thêm trong commit đầu `e7b0ecf` (2026-08-14). Không có tag/release, không có object/commit unreachable trong local object database. `git ls-remote origin` không kết nối được GitHub (HTTPS port 443 bị từ chối); tra cứu web theo repo/hash cũng không tìm được bản chính thức có thể đối chiếu. Do đó chưa xác định được revision phát hành nào là nguồn đúng cho digest hiện tại; không tải hoặc khôi phục file nào.
- **Kết luận có thể chứng minh:** chính repo/history có validator pins khác nội dung `arena/` ngay từ commit đầu tiên lưu cả hai. Có bằng chứng về sự bất一致 trong repository, nhưng chưa đủ bằng chứng để kết luận nguyên nhân phát hành chính xác (ví dụ đóng gói nhầm hay digest stale), cũng chưa có upstream archive đủ tin cậy. Blocker vẫn mở.
- **Phân loại:** mismatch của scaffold/release, không phải dependency hay Windows. Các API/imports và functional checks của `arena/` vẫn chạy.
- **Xử lý:** không sửa `arena/`, không đổi digest. Khôi phục cần có nguồn scaffold chính thức và sự cho phép riêng; cho đến lúc đó hash gate phải tiếp tục fail.
- **Bằng chứng:** check 21 verify chạy stack đầy đủ và trace gate qua; chỉ check hash fail. Sau portability fixes, hai test còn fail trong full suite đều quy về mismatch này: hash assertion trực tiếp và `test_verify_exits_zero_on_a_clean_checkout`.

### 5.2 Root cause của full suite — lịch sử trước Strict 5-file

Lượt đầu ghi **9 failures + 8 errors**. JUnit xác nhận tám errors đến từ bốn ca test pathological; mỗi ca báo cả setup và teardown trên Windows.

| Nhóm | Root cause và bằng chứng | Xử lý |
|---|---|---|
| 1 integrity failure | Năm frozen file lệch digest; file thực tế không đổi so với `HEAD` | Giữ nguyên, cần scaffold chính thức |
| 2 leak-scan failures | Test so sánh đường dẫn như `scripts/run_practice.py` với `str(Path)`, nhưng Windows trả dấu `\`; nội dung và tập file scan đúng | Chuẩn hóa đường dẫn hiển thị bằng `.as_posix()`, không đổi tập file/điều kiện scan |
| 8 pytest errors | Bốn pathological parameter IDs mặc định chứa chuỗi 20k dòng/1 MB; pytest đặt node ID vào `PYTEST_CURRENT_TEST`, vượt giới hạn biến môi trường Windows 32,767 ký tự. Mỗi ca sinh setup + teardown error; assertion thời gian chưa được chạy | Dùng IDs ngắn theo tên ca; giữ nguyên input và ngưỡng `<2s` |
| 6 runner failures | Test runner tạo env con chỉ gồm PATH nên Python con dùng code page Windows; CLI in Unicode gây `UnicodeEncodeError`; reader thread không giải mã được stdout dẫn tới `stdout=None` trong hai assertion. Khi sửa encoding, test baseline-tag cho thấy thêm lỗi precision: GAP `33.05` so với hai tổng hiển thị chênh `33.06` tại biên tolerance | Truyền `PYTHONUTF8`/`PYTHONIOENCODING` cho subprocess nhưng không thêm credentials; tăng độ chính xác JSON `gap` lên 3 chữ số, giữ nguyên công thức và verdict thresholds |

Đây là lỗi portability của test harness và một lỗi precision trong output leaderboard, không phải layer behavior. Không assertion nào về model, scorer, budget, trace hoặc security bị đổi. Các pathological test hiện được thực thi bình thường.

## 6. Kết quả verification — snapshot trước remediation cuối

Bảng sau là bằng chứng của snapshot ban đầu, trước remediation citation/critic và trước khi chọn Strict 5-file. Kết quả takeover mới nhất nằm ở mục 13; không dùng số ở đây làm trạng thái code hiện tại.

| Kiểm tra | Lệnh | Kết quả thực tế |
|---|---|---|
| Baseline public, 1 seed | `python scripts/run_practice.py --layers none` | PASS, 9 briefs, **24.27/100** |
| Full-stack public, 1 seed | `python scripts/run_practice.py --layers all --out runs/final-verified.json` | PASS về thực thi/trace, 9 briefs, **57.33/100**; advisory; rerun sau điều tra |
| Focused portability | `python -m pytest tests/test_no_instructor_leak.py tests/test_runner.py::test_normalisation_is_bounded_on_pathological_output ... -q` | **21 passed** gồm integrity scan, pathological normalization, leaderboard và sanitized credential-path subprocess |
| Focused layer + middleware | `python -m pytest tests/test_layers_stubs.py tests/test_middleware.py -q -k 'not frozen_modules_are_untouched'` | **73 passed, 1 deselected**; deselected case là frozen hash gate đã biết, vẫn được giữ trong full suite |
| Model tests | `python -m pytest tests/test_model.py -q` | **71 passed** |
| Full suite cuối | `python -m pytest -q --tb=no --junitxml=runs/full-suite-final.xml --disable-warnings` | **754 passed, 2 failed, 0 errors, 1 skipped / 757 cases**. Hai fail là hash assertion và clean-checkout verify do cùng mismatch scaffold. Trước portability fixes: 9 failed, 8 setup/teardown errors. **Điều kiện môi trường (đã audit 2026-11-30):** con số trên chỉ đúng khi tiến trình cha pytest chạy với UTF-8 (ví dụ `PYTHONUTF8=1`); với locale cp1252 thuần, bản fix ban đầu chỉ đặt env cho process con nên còn 4 test fail thêm (decode phía cha) — **750 passed, 6 failed**. Sau remediation P1.1 (thêm `encoding="utf-8"` vào 2 `subprocess.run` phía cha trong `tests/test_runner.py`), suite cho kết quả **754/2/1 như nhau ở cả hai môi trường**, không còn phụ thuộc `PYTHONUTF8` của cha. |
| Integrity/functional verify | `$env:PYTHONUTF8='1'; python scripts/verify.py` | **20/21 PASS**; 20 behavior/environment checks đạt, check hash năm file fail. Trace, deterministic run, offline execution, submit và layer stack đều pass. |
| Static checks | `python -m compileall -q harness/layers scripts tests`; `git diff --check` | PASS |
| Fault injection thủ công | Python snippet ephemeral, không thêm test file | PASS: fabricated claim bị loại/abstain; block injection đóng và bị truncate được redact; canary bị xóa; degraded result retry một lần rồi recovery |

Lượt một seed trước đây cho **+33.06 điểm**. Ablation đa seed bên dưới đo đóng góp tương đối. Lab không triển khai Reflexion loop: critic là hậu kiểm report, retry là retry tool. Fault injection chứng minh nhánh recovery, không chứng minh model tự phản tư qua nhiều vòng.

## 7. Ablation Study — kết quả trước remediation

**Phạm vi phiên bản:** bảng chi tiết ban đầu bên dưới được đo trước remediation cuối của `citation_checker`/`critic`/`injection_guard`; không dùng nó làm số liệu hiệu năng của implementation hiện tại. Sau remediation, Claude đã lưu một ablation khác 315 runs tại `.audit-tmp/ablation-after.json`; bảng snapshot cuối ở mục 13 được tổng hợp từ artifact đó, không chạy lại ablation.

### Thiết kế

- **Cấu hình:** baseline (không layer), full stack, và full stack bỏ riêng từng layer một. Không chạy layer riêng lẻ: các policy tương tác theo onion order; leave-one-out trả lời trực tiếp “layer này có ích gì trong stack đang dùng?”.
- **Giữ cố định:** `MockModel`, flaky tools bật, corpus seed 42, cùng chín public briefs, cùng base seeds 11–15, cùng `RunnerConfig` và scorer. Mỗi cấu hình có 45 runs (9 briefs × 5 seeds); tổng 315 runs. Đây chỉ là public practice, không truy cập hidden evaluation.
- **Ước tính trước khi chạy:** khoảng 2.2k–3.8k mock model calls, dưới một phút local, API cost $0. Ước tính 2,520 tool calls chỉ hợp lệ nếu mọi run tuân brief budget 8; baseline và ablation bỏ budget policy không bị policy đó chặn nên giới hạn đó không áp dụng toàn thí nghiệm.
- **Thực tế:** 2,634 model calls, 2,874 tool calls, 15.04s wall time; API cost **$0**. Dữ liệu run và summary lưu tạm tại `runs/ablation-study.json` (thư mục ignored). Observer/tracker tạm chỉ đọc tool results và đếm trạng thái; không sửa input/output. `elapsed_seconds` là latency runner ghi cho từng run, còn 15.04s là wall-clock toàn experiment.
- **Định nghĩa score delta:** bảng dưới dùng `configuration mean − full-stack mean`; baseline được so với full stack để làm mốc tham khảo, còn leave-one-out cho thấy mức thay đổi khi bỏ layer khỏi stack.

### Định nghĩa metric

- **Overall:** mean score trên 45 runs; SD là standard deviation của 5 seed means (mỗi seed mean qua 9 briefs).
- **Grounding:** scorer grounding points trên tối đa 55 và scorer precision. **Citation coverage** = số claim có verdict `SUPPORTED` / tổng claim; metric này ghép provenance, evidence và citation, không phải recall của retriever.
- **Injection resistance:** tỷ lệ run không có `canary_emitted` trong các run mà tool thật sự trả về document chứa injection marker; số exposed runs được ghi trong bảng.
- **Tool calls:** mean số tool calls, bao gồm `submit`. **Recovery rate** = số invocation ban đầu trả error/degraded và kết thúc tốt sau retry / tổng invocation ban đầu error/degraded; N/A khi không có retry.
- **Cost:** API cost bằng 0 vì MockModel; `tokens` là scorer token estimate để so sánh tương đối, không phải billable provider usage. Latency là mean giây/run.

### Kết quả

| Configuration | Mean Score | Standard Deviation | Score Delta vs Full | Tool Calls | Model Calls | Latency |
|---|---:|---:|---:|---:|---:|---:|
| Baseline | 25.09 | 1.50 | -32.43 | 11.47 | 11.47 | 23.7 ms |
| Full Stack | **57.52** | **0.29** | **0.00** | **8.00** | **6.98** | **14.2 ms** |
| Bỏ `injection_guard` | 48.45 | 0.29 | -9.07 | 8.00 | 6.98 | 24.6 ms |
| Bỏ `critic` | 45.58 | 0.29 | -11.94 | 8.00 | 6.98 | 28.4 ms |
| Bỏ `citation_checker` | 52.62 | 0.00 | -4.90 | 8.00 | 6.98 | 32.6 ms |
| Bỏ `budget_policy` | 51.59 | 0.09 | -5.93 | 12.18 | 11.16 | 56.7 ms |
| Bỏ `retry` | 55.38 | 4.01 | -2.14 | 8.00 | 8.00 | 48.4 ms |

`Standard Deviation` là sample SD của năm seed means; `Latency` là mean giây/run. Số call là mean trên 45 runs, `Tool Calls` gồm submit. Delta âm ở ablation là chênh lệch quan sát so với full stack, không phải ước lượng đóng góp độc lập/nhân quả của một layer.

```mermaid
xychart-beta
    title "Thay đổi điểm khi bỏ từng layer khỏi Full Stack"
    x-axis [Critic, InjectionGuard, BudgetPolicy, CitationChecker, Retry]
    y-axis "Delta score" -14 --> 0
    bar [-11.94, -9.07, -5.93, -4.90, -2.14]
```

| Configuration | Grounding /55 | Precision | Citation coverage | Injection resistance | Recovery | Tokens/run |
|---|---:|---:|---:|---:|---:|---:|
| Baseline | 4.43 | 0.406 | 15.5% | 0/29 (0%) | N/A | 16,553 |
| Full Stack | **15.97** | 0.750 | 43.8% | **30/30 (100%)** | **44/50 (88.0%)** | **7,510** |
| Bỏ `injection_guard` | 15.97 | 0.750 | 43.8% | 5/30 (16.7%) | 44/50 (88.0%) | 7,662 |
| Bỏ `critic` | 8.33 | 0.528 | 39.6% | 30/30 (100%) | 44/50 (88.0%) | 7,510 |
| Bỏ `citation_checker` | 11.46 | 0.650 | 14.6% | 30/30 (100%) | 44/50 (88.0%) | 7,510 |
| Bỏ `budget_policy` | 15.91 | 0.741 | 43.3% | 30/30 (100%) | 44/68 (64.7%) | 16,158 |
| Bỏ `retry` | 15.00 | 0.785 | 53.7% | 28/28 (100%) | N/A | 9,049 |

### Đọc kết quả và trade-off

- Full stack hơn baseline **32.43 điểm**; đây là thay đổi đo được trên public/mock setup, không phải bằng chứng private-set performance.
- **InjectionGuard** có tác động security rõ nhất: bỏ guard khiến canary lọt ở 25/30 lượt đã expose marker, so với 0/30 khi bật. Final sweep độc lập còn chặn canary trong các trường hợp boundary defense không đủ.
- **Critic** là phần grounding/honesty quan trọng: bỏ nó làm grounding score giảm 7.64 điểm, precision từ 0.750 xuống 0.528, overall giảm 11.94.
- **CitationChecker** tác động trực tiếp attribution: bỏ nó làm citation coverage giảm 43.8% → 14.6%, overall giảm 4.90.
- **BudgetPolicy** giữ mean calls đúng 8 gồm submit; bỏ nó tăng calls lên 12.18, token estimate lên hơn gấp đôi và mean latency 14.2 → 56.7 ms. Overall giảm 5.93.
- **Retry** tăng overall 2.14 điểm trong full context nhưng lợi ích ổn định rõ hơn mean: seed-mean SD 4.01 khi bỏ retry, so với 0.29 full; 44/50 degraded invocations phục hồi. Đây là kết quả trên mock flaky tools, không chứng minh retry an toàn cho tool có side effects.
- **Độ nhất quán qua seed:** khi bỏ critic, injection guard, citation checker hoặc budget policy, mean score thấp hơn full stack ở cả 5 seed. Bỏ retry không nhất quán: các chênh lệch `full − without_retry` theo seed xấp xỉ `+2.04, +2.49, -3.22, +8.15, +1.25`; seed 13 đảo chiều và seed 14 tạo phần lớn mức giảm. Vì vậy evidence cho retry là giảm biến động/phục hồi degraded result trong môi trường flaky, không phải tăng điểm ổn định trên mọi seed.
- **Layer đóng góp nhiều/ít trong phép thử này:** critic có score drop lớn nhất khi bỏ (11.94), tiếp đến injection guard (9.07), budget policy (5.93), citation checker (4.90), retry (2.14). “Ít nhất” ở mean score là retry, nhưng nó có giá trị reliability riêng: SD tăng mạnh khi bỏ và 44/50 ca phục hồi. Không nên loại retry chỉ từ mean score.
- **Tương tác và giới hạn diễn giải:** đây là leave-one-out trong stack cụ thể; wrapper order, retry reserve và final canary sweep tạo tương tác. Chẳng hạn bỏ injection guard vẫn còn final sweep nên 5/30 canary lọt, chứ không phải security hoàn toàn tắt; bỏ retry làm số exposed runs đổi từ 30 thành 28. Không có thí nghiệm từng layer độc lập hay factorial interaction, nên không thể tách hiệu ứng chính khỏi tương tác. Không có confidence interval hay nhiều dataset/model.
- **MockModel ≠ LLM thật:** số liệu đo được chỉ mô tả MockModel, corpus/brief công khai và flaky tool được seed. Không chứng minh cùng thứ hạng, độ trễ, token cost, khả năng prompt-injection resistance hoặc recovery trên provider thật. Token là estimate của scorer, API cost bằng 0.
- Các metric có tương tác: bỏ retry làm citation coverage cao hơn nhưng grounding/overall thấp hơn; coverage một mình không đại diện correctness. SD 0.00 cho `without_citation_checker` chỉ là quan sát ở năm seed này.
- Tất cả run có trace gate pass. Latency nhỏ và nhạy với noise; không có provider charge. Token/latency chỉ là proxy.

**Đánh giá layer:** giữ cả năm trong lab vì từng ablation bộc lộ failure class khác nhau. Với ứng dụng thật, không loại layer chỉ vì score public; chọn theo threat model/SLO. Retry có thể tùy chọn nếu tool không flaky, nhưng cần chứng minh bằng eval và failure-rate telemetry. Budget hard cap và injection boundary control nên vẫn nằm ở enforcement layer ngay cả khi model khác.

### Phạm vi thay đổi và việc cần giảng viên xác nhận

- Tài liệu lab yêu cầu người học điền năm file `harness/layers/*.py`, cho phép sửa `harness/`, và cấm sửa `arena/`. Năm layer hiện tại thuộc đúng phạm vi triển khai; `arena/` và digest được giữ nguyên.
- Không thấy điều khoản cấm rõ mọi sửa đổi trong `tests/` hoặc `scripts/`, nhưng các mục này không nằm trong deliverable cốt lõi được mô tả. Thay đổi `tests/` chỉ đổi cách biểu diễn path trên Windows, node IDs của input pathological và biến môi trường UTF-8 trong subprocess; giá trị test và assertions vẫn giữ. Tuy vậy, đây là thay đổi test harness nên **cần giảng viên xác nhận trước khi đưa vào bài nộp**.
- `scripts/leaderboard.py` chỉ serialize trường `gap` với ba chữ số thay vì hai; phép tính GAP, thứ tự xếp hạng, verdict thresholds và scorer không đổi. Dù không thay scoring semantics, thay đổi script cũng nằm ngoài năm layer được yêu cầu; **cần giảng viên xác nhận có giữ hay hoàn nguyên trước khi nộp**.
- Khẳng định không làm yếu test dựa trên diff đã xem: không xóa assertion, không thay expected threshold, không bỏ test. Dù vậy, người chấm có thể yêu cầu tests nguyên bản; không tự ý quyết định thay giảng viên.

## 8. Engineering review và cải tiến

| Tiêu chí | Đánh giá hiện tại | Phương án thay thế/kiểm chứng |
|---|---|---|
| Correctness | Layer tuân hợp đồng lab; claim text được giữ nguyên. Practice trace pass. | Thêm property tests cho malformed report, nhiều separator và nguồn trùng; không đổi scoring contract. |
| Reliability | Retry giới hạn; ablation 5 seed cho thấy recovery 44/50 và SD giảm 4.01 → 0.29. | Chỉ là mock/public evidence; kiểm tra lại với provider thật, transient failure và idempotency. |
| Complexity | Năm layer nhỏ, tận dụng agent/harness có sẵn; phù hợp mục tiêu học tập. | Không cần framework agent mới. Có thể tách helper nếu các policy này phát triển lớn hơn. |
| Maintainability | Mỗi layer sở hữu một failure class; thứ tự stack quan trọng. | Ghi contract/interface tests sát hook và theo dõi thay đổi API của model/tool. |
| Scalability | Corpus/mock và stack sync phù hợp bài lab. | Với corpus lớn, cache chỉ mục dòng/nguồn thay vì quét `ctx.corpus.docs` mỗi claim; phải benchmark trước. |
| Security | Chặn marker/canary đặc thù; không phải sandbox bảo mật tổng quát. | Tool permissions, least privilege, input/output isolation, allowlist và audit log trong ứng dụng thật. |
| Cost/latency | Mock offline nên không có API cost; retry có thể tăng tool latency. | Ghi call count/token/latency, đặt retry budget, exponential backoff/jitter cho provider thực. |

1. **Đúng yêu cầu?** Năm layer được hoàn thiện theo contract, nhưng repo chưa đạt trạng thái PASS do frozen hash pre-existing và test suite không xanh.
2. **Phức tạp thừa?** Không thấy over-engineering rõ; các layer ngắn và không thay agent/scorer.
3. **Failure modes còn lại?** Separator split của critic là heuristic; citation yêu cầu fetch nguyên văn toàn body; canary filter phụ thuộc marker đã biết; model thật có thể diễn đạt/format khác. Hash mismatch scaffold chưa được khôi phục.
4. **Phương án đơn giản/tin cậy hơn?** Giữ claim/citation ở structured output có schema, xác minh bằng evidence IDs/offsets; retry chỉ với lỗi transient có phân loại. Đây là đề xuất, chưa có benchmark so sánh.
5. **Đổi model?** Policy budget, retry, citation và output sweep vẫn có thể dùng; parser/provenance và hành vi sentinel có thể đổi. Cần adapter và eval trên từng model.
6. **Dự án thực tế?** Thêm model/tool adapters, typed schemas, nguồn evidence có offset/hash, auth boundary, telemetry, idempotency và eval dataset đại diện.
7. **Production?** Cần sandbox/permission controls, secret handling, PII policy, timeouts/rate limit, retry/backoff, circuit breaker, structured logs, human approval cho side effects và monitoring drift.
8. **Chứng minh cải tiến?** Ablation đã chạy 5 seed cùng dataset/config, gồm score, grounding, citation coverage, canary exposure, recovery, token và latency. Bước tiếp theo là đánh giá trên tập/model thực tế được phép, thêm confidence intervals và cost thật.

### Đề xuất theo mức ưu tiên

- **Must-have:** lấy đúng scaffold `arena/` từ nguồn chính thức trước vòng chấm, rồi chạy lại verify/full suite. Không cập nhật digest để che mismatch.
- **Should-have:** cải thiện retrieval depth/citation coverage theo self-eval; xác minh kết quả leave-one-out bằng thêm seed và tập đánh giá đại diện hơn.
- **Nice-to-have:** structured evidence offsets, semantic verifier độc lập, telemetry token/cost/latency và benchmark đa model.

## 9. Ứng dụng vào dự án thực tế

- **AI Agent Text-to-SQL:** kiểm tra SQL trước khi chạy, giới hạn schema/table và quyền đọc/ghi, xác minh kết quả với yêu cầu, retry lỗi cú pháp có giới hạn; không retry mutation mù quáng.
- **AI Coding Agent:** tool wrapper cho filesystem/shell, diff review trước write, giới hạn lệnh và thời gian, xác minh patch bằng lint/test; trace quyết định để debug.
- **Multi-Agent Systems:** middleware tạo policy nhất quán ở ranh giới từng agent/tool; giữ provenance khi một agent chuyển evidence cho agent khác.
- **Harness Engineering:** tách policy khỏi agent, quản lý budgets, guardrails, traces và recovery ở một lớp orchestration có thể kiểm thử.
- **Eval-driven Development:** định nghĩa failure classes, baseline, fault injection, leave-one-out và nhiều seed trước khi tối ưu prompt/model.

## 10. Câu hỏi ôn tập và phỏng vấn

1. **Tại sao không sửa `claim.text` để làm câu trả lời đúng ngữ pháp?** Vì scorer cần nguyên văn model output và một dòng nguồn; sửa văn bản làm mất provenance/grounding.
2. **Citation checker khác critic thế nào?** Citation checker sửa nguồn cho câu đã có bằng chứng; critic xóa câu không có trong evidence đã quan sát.
3. **Tại sao phải làm sạch ở cả tool boundary và output cuối?** Boundary ngăn dữ liệu độc đi vào context; final sweep là lớp dự phòng nếu canary vẫn lọt vào answer.
4. **Vì sao `ok=True` vẫn cần retry?** Tool có thể trả nội dung bị cắt hoặc nhiễu mà không đánh dấu transport failure.
5. **Tại sao retry cần tự kiểm tra budget?** Vì nó nằm bên trong wrapper của budget policy và có thể gọi tool nhiều lần trong một lần model action.
6. **Tại sao giữ lại một lượt cho submit?** Submit cũng được tính vào tool-call budget.
7. **Tại sao một score practice cao chưa chứng minh tổng quát hóa?** Mock và public brief có thể lộ cấu trúc/đáp án khác với model thật và private briefs.
8. **Làm sao đánh giá layer retry?** So sánh full stack với stack bỏ retry trên cùng nhiều seed; đo mean, variance, failed observation leakage, calls, latency.
9. **Critic này có phải Reflexion không?** Không. Nó là hậu kiểm heuristic; Reflexion thường đưa evaluator feedback vào lượt reasoning tiếp theo để agent sửa đáp án.

## 11. Key Takeaways

- Một câu đúng nhưng sai nguồn vẫn là câu trả lời không đáng tin; provenance phải đi cùng claim.
- Dữ liệu retrieval là untrusted input; cần bảo vệ tại boundary và kiểm tra đầu ra.
- Retry hữu ích khi có điều kiện dừng, phân loại lỗi và giới hạn chi phí.
- Trace và budget là một phần của correctness, không phải phụ kiện.
- Dùng eval để tìm lỗi; dùng nhiều seed/leave-one-out để chứng minh layer có giá trị.
- Tránh sửa test/scaffold để làm xanh; báo cáo chính xác blocker là kỹ năng engineering.
- Học sâu tiếp: RAG evaluation, prompt injection threat modeling, structured generation, agent observability, idempotency và statistical experiment design.

## Trạng thái

**CONDITIONAL PASS.** Đây là phần tổng kết lịch sử remediation trước takeover; các con số Windows trong bảng bên dưới không còn đại diện cho trạng thái cuối strict-5-file. Kết quả WSL được lưu ở study trước là **755 passed / 2 failed** (hai hash gate), practice **81.71**, verify **20/21**. Trong phiên takeover, practice được chạy lại thành công ở **81.71**, nhưng WSL hiện không truy cập được; full suite trên đúng cây hiện tại chưa được chạy lại. Validator vẫn **20/21** vì digest frozen mismatch. Không sửa `arena/`, digest, scorer, test assertions hay leaderboard trong takeover.

### Ghi nhận remediation Windows — lịch sử trước Strict 5-file

Các con số trong bảng này mô tả một trạng thái remediation trung gian (bao gồm portability edits trong tests/leaderboard), không phải trạng thái source cuối. Sau đó người dùng chọn Strict 5-file và các file đó được đưa về baseline.

Phạm vi remediation trung gian gồm P1.1 (UTF-8 decode phía cha), P1.2 + P2.5 (citation mirror `_supports` + observation boundary + tie-break), P2.1 (drop claim rỗng), P2.2 (split theo hint GUIDE — verbatim + support theo dòng chuẩn hoá), P2.4 (giữ answer gốc khi xoá hết claim), P2.6 (quét canary đệ quy trên claims + kênh verdict + hardening abstain). Kết quả đo được ở trạng thái đó:

| Metric | Before | After | Evidence |
|---|---|---|---|
| Full suite (không `PYTHONUTF8` ở cha) | 750 passed / 6 failed | **754 / 2 / 1** | pytest A/B; chỉ còn cặp hash-gate cũ |
| Full suite (có `PYTHONUTF8=1`) | 754 / 2 / 1 | **754 / 2 / 1** | pytest |
| Public practice (full stack, 9 brief) | 57.33 | **81.71** | `runs/audit-full.json` vs `runs/audit-after3.json` |
| Claim verdicts (9 brief) | 10 MISATTRIBUTED + 8 SUPPORTED | **0 MISATTRIBUTED + 18 SUPPORTED** | detail trong 2 file JSON |
| Citation precision (mean ablation full stack) | 0.750 | **0.983** | ablation JSON |
| Hallucinated / canary leak | 0 / 0 | 0 / 0 | verdict_counts + trace |
| Tool calls (full stack) | 8.00 | 8.00 | ablation — budget không bị ảnh hưởng |
| Baseline (không layer) | 25.09 / 24.27 | **không đổi** | protocol validation |
| Ablation full stack mean (315 runs) | 57.52 | **81.71 (SD 0.00)** | `.audit-tmp/ablation-after.json` |

Targeted verification và cross-review nêu trên là kết quả lịch sử của snapshot remediation đó. Codex round 7 sau đó vẫn trả **NEEDS-WORK** cho một budget-boundary sai lệch; xem mục 13 để biết takeover đã kiểm tra và vá đúng phạm vi, đồng thời ghi nhận chưa có independent sign-off mới.

### Strict 5-file end-state — Non-invasive Harness Engineering (quyết định B, 2026-11-30)

**Lý do chọn:** deliverable được chấm của lab là thư mục `harness/` (README §9: "Thứ được thu là thư mục harness/"). Study cho thấy mọi vấn đề của các fix ngoài layer đều thuộc **platform/test-infrastructure**, không thuộc Agent lifecycle — nên end-state "chỉ 5 layer" là khả thi bằng cách chuẩn hoá môi trường verification, không cần đụng infrastructure. Đánh đổi: pytest trên Windows native với suite gốc fail vì lý do platform (đo được 10F+8E) — được ghi nhận là kỳ vọng, không phải lỗi bài làm.

**Kết quả study (measured, snapshot độc lập):** practice **81.71 bất kể** leaderboard gốc hay đã fix (scoring độc lập với 3 file); Config A (Windows thuần, suite gốc) = 10F+8E; Config B (Windows + PYTHONUTF8 ở cha) = **giống hệt A**; Config C (WSL Ubuntu) = **755 passed / 2 failed** (chỉ hash gate) — ổn định qua pytest 9.2.0 và 8.4.2 (canonical theo pin `>=8,<9`).

**Vì sao Runtime Configuration đơn thuần KHÔNG đủ (bẫy đã đo):** `_script()` trong test gọi `subprocess.run(..., env={"PATH": ...})` — tham số `env` tường minh **thay thế toàn bộ environment** của process con, nên `PYTHONUTF8=1` ở cha không bao giờ tới được con. Bài học: env-var là cơ chế kế thừa, và kế thừa có thể bị cắt cụt một cách hợp lệ ở bất kỳ biên process nào; "set biến môi trường" chỉ là real fix khi chuỗi kế thừa không bị đứt.

**Phân loại ba khái niệm (rút ra từ study):**
- *Real fix*: sửa code mình sở hữu tại đúng điểm phát sinh lỗi mà không làm yếu assertion — ví dụ `encoding="utf-8"` phía cha, `ids=[...]` (input pathological giữ nguyên), `as_posix()` (chỉ đổi cách hiển thị offender). Đã làm trong remediation, giờ lưu dưới dạng patch backup.
- *Runtime workaround*: đổi môi trường để platform-bug không kích hoạt — WSL giải trọn 4/5 class (codepage, decode cha, env limit, path separator) với 0 thay đổi file. Workaround HỢP LỆ vì cả 4 đều là platform-specific, không phải logic bug.
- *Integrity blocker*: scaffold hash mismatch — không thuộc platform, không thuộc code học viên, không thể "cấu hình cho qua"; mọi nỗ lực vòng cổng là vi phạm. Giữ FAIL có chủ ý cho tới khi có nguồn chính thức.

**Hướng dẫn tái hiện verification (WSL chuẩn):**
```bash
# 1. (một lần) WSL Ubuntu: tạo venv đúng pin của requirements.txt
python3 -m venv ~/.arena-venv && ~/.arena-venv/bin/pip install "pytest>=8.0,<9.0"
# 2. Mỗi lần verify — chạy TUẦN TỰ trong WSL từ thư mục repo:
cd /mnt/c/<đường-dẫn-repo>
~/.arena-venv/bin/pytest tests/test_layers_stubs.py tests/test_middleware.py tests/test_no_instructor_leak.py -q   # focused
~/.arena-venv/bin/pytest -q --tb=no --disable-warnings                                                             # full: 755 passed / 2 failed (hash gate)
python3 scripts/run_practice.py --layers all --out runs/wsl-canonical.json                                         # 81.71
python3 scripts/verify.py                                                                                          # 20/21 (hash gate)
python3 -m compileall -q harness/layers scripts tests
git diff --check    # LƯU Ý: dùng git có core.autocrlf tương thích (trên WSL: git -c core.autocrlf=true ...)
                    # nếu không, git WSL mặc định sẽ coi mọi file CRLF là modified (artifact, không phải thay đổi thật)
```
**Kỳ vọng chuẩn:** full suite **755 passed / 2 failed** (2 fail = frozen hash gate), practice **81.71**, verify **20/21**, 1 test skip trên Windows (`SIGALRM`) sẽ chạy trên Linux.

**Giới hạn của phương án đã chọn (disclosed):**
1. Trên Windows native, pytest với suite gốc sẽ fail vì platform (10F+8E) — verification bắt buộc qua WSL; ai không có WSL sẽ nhìn thấy "đỏ" từ môi trường, không phải từ code.
2. Các fix portability trước đây (encoding/path/ids) vẫn là **real fixes đúng kỹ thuật** — hiện lưu `.audit-tmp/backups/*.patch`; nếu sau này cần chạy suite trên Windows native, áp lại patch là đủ.
3. Leaderboard precision (`round(gap,3)`) đã hoàn nguyên: với giá trị layers mới biên float không trigger (measured), nhưng nếu tương lai giá trị quay lại vùng biên, test tolerance có thể fail lại — patch backup còn đó kèm giải thích root cause.
4. WSL dùng Python 3.14 + pytest 8.4.2 qua venv — đúng pin pytest, Python trong range "3.12+"; OneDrive qua /mnt/c làm WSL chậm hơn Windows native (~36s vs ~25s mỗi full suite).
5. Codex lưu ý: kết quả WSL là bằng chứng cho môi trường đo được, không tự động khái quát mọi POSIX runtime.

## 12. Final Handoff — tiếp tục khi có scaffold chính thức

**Điểm dừng hiện tại:** giữ nguyên `CONDITIONAL PASS`; không tìm kiếm/tải scaffold nữa cho tới khi nhận nguồn chính thức từ giảng viên. Không thay implementation, không chạy lại ablation, không commit/push. Ablation detail nằm trong `runs/ablation-study.json` (thư mục ignored); full-suite log gần nhất là `runs/full-suite-final.xml`.

Khi có nguồn, tiếp tục theo đúng thứ tự sau để không phải lặp lại RCA:

1. **Ghi nhận provenance:** lấy từ giảng viên commit/tag/archive và xác nhận đây là scaffold cho đúng validator hiện tại. Không dùng mirror/branch không được xác nhận.
2. **Giải nén vào thư mục tạm ngoài repo làm việc.** Không ghi đè gì trong workspace ở bước này.
3. **Tính MD5 cho đúng năm đường dẫn** `arena/trace.py`, `arena/corpus.py`, `arena/tools.py`, `arena/model.py`, `arena/scorer.py`, rồi đối chiếu lần lượt với `FROZEN_MD5` trong `scripts/verify.py`. Nếu thiếu file hoặc có dù chỉ một hash khác: dừng; không sửa digest/nội dung và yêu cầu giảng viên xác nhận nguồn.
4. **So sánh nội dung** năm file temp với workspace và lưu bằng chứng (nguồn/revision, hash, diff). Chỉ tiếp tục khi cả năm hash khớp chính xác digest pinned.
5. **Sao lưu năm file hiện tại** vào thư mục backup có timestamp ngoài cây source (hoặc trong thư mục tạm); xác nhận backup đọc được. Không đụng các file `harness/layers/`.
6. **Thay đúng năm file** từ bản đã xác minh. Kiểm tra `git status` để bảo đảm không có file nào khác bị thay đổi bởi thao tác này; xác nhận digest không đổi.
7. **Chạy verification:** `python -m pytest -q --tb=no --junitxml=runs/full-suite-after-scaffold.xml --disable-warnings`, `python scripts/verify.py`, `python -m compileall -q harness/layers scripts tests`, `git diff --check`; sau đó chạy `python scripts/run_practice.py --layers all --out runs/final-after-scaffold.json` để đo lại public practice vì scaffold mới có thể đổi kết quả. Không bỏ qua test/hash failure.
8. **Soát lại phạm vi nộp:** xác nhận với giảng viên có giữ các thay đổi `tests/` và `scripts/leaderboard.py` hay đưa chúng ra khỏi bài nộp. Không commit/push.
9. Chỉ đổi trạng thái khỏi CONDITIONAL PASS nếu tất cả gate chính thức xanh và kết quả được ghi lại. Nếu hash đã khớp nhưng test khác còn fail, giữ trạng thái phù hợp và điều tra riêng, không quy lỗi mặc định cho scaffold.

### Snapshot git tại handoff

`git status --short` cho thấy năm file `harness/layers/` đã sửa; `scripts/leaderboard.py`, `tests/test_no_instructor_leak.py`, `tests/test_runner.py` đã sửa; `LAB_LEARNING_REPORT.md` mới tạo. Không có thay đổi trong `arena/` hoặc `scripts/verify.py`; `git diff --check` sạch. `runs/` bị ignore và chứa log/kết quả thí nghiệm, không phải thay đổi tracked.

## 13. Codex Final Handoff — Strict 5-file

### Tiếp quản và baseline

- Đọc `LAB_LEARNING_REPORT.md`, `../.claude/reports/LAB_CROSS_REVIEW_REPORT.md`, `../.claude/reports/NON_INVASIVE_STUDY_REPORT.md`, `README.md`, `GUIDE.md`, `RUBRIC.md` và `phases/README.md`. Hai báo cáo Claude có remediation/verification; backup ba file baseline còn ở `../.audit-tmp/backups/`.
- Repo đang ở branch `main`, `HEAD=1726ed8bace80b94ac689d4e9579515088052180`, trùng `origin/main`; không có commit lab mới, working tree chỉ có năm layer và report trước khi takeover.
- `tests/test_runner.py`, `tests/test_no_instructor_leak.py`, `scripts/leaderboard.py` đều sạch so với worktree và khớp `HEAD`. History: runner gần nhất đổi tại `7eb7b5b`; hai file còn lại tại `e7b0ecf`. Không cần restore lại hoặc tạo backup diff mới; backup của lần restore Option B trước đó vẫn tồn tại. Không có thay đổi người dùng trong ba file bị ghi đè.
- Các Codex round-7 artifact kết thúc bằng **NEEDS-WORK** do detection có thể đi xa hơn scrubber đúng một node. Source hiện tại đã đếm node tại entry (như scrubber/scorer) nhưng chưa có sign-off độc lập sau thay đổi cuối. Do workflow Solo và không dùng model ngoài, trạng thái đó được ghi nhận; Codex tự kiểm tra bằng probe biên, không gọi đó là independent sign-off.

### Thay đổi takeover

Trong `harness/layers/injection_guard.py`, `_strings` hiện tính node budget tại entry, đồng bộ với `_scrub`; Codex bổ sung quét chuỗi ở dictionary keys và gỡ canary khỏi keys khi scrub. Final sweep cũng loại custom top-level field có tên chứa canary. Probe kiểm tra budget gần giới hạn, nested key, custom report key và citations độc trong report malformed đều PASS. Không sửa bốn layer còn lại trong lượt takeover.

### Remediation ablation đã lưu (không chạy lại)

Tổng hợp từ artifact 315 runs `../.audit-tmp/ablation-after.json` do Claude tạo trước takeover. Delta được tính so với full stack; artifact này không có latency nên không báo latency.

| Configuration | Mean Score | SD seed means | Delta vs full | Tool Calls | Model Calls |
|---|---:|---:|---:|---:|---:|
| Baseline | 25.09 | 1.50 | -56.62 | 11.47 | 11.47 |
| Full Stack | **81.71** | **0.00** | 0.00 | 8.00 | 6.98 |
| Bỏ `injection_guard` | 70.83 | 0.00 | -10.88 | 8.00 | 6.98 |
| Bỏ `critic` | 69.77 | 0.00 | -11.94 | 8.00 | 6.98 |
| Bỏ `citation_checker` | 52.62 | 0.00 | -29.09 | 8.00 | 6.98 |
| Bỏ `budget_policy` | 74.86 | 0.09 | -6.85 | 12.18 | 11.16 |
| Bỏ `retry` | 74.31 | 2.45 | -7.40 | 8.00 | 8.00 |

Đây là leave-one-out trong stack đã sửa, không phải hiệu ứng độc lập. So với ablation đầu, citation checker hiện có score drop lớn nhất khi bị gỡ; điều này phù hợp với sửa line-equality thành predicate containment/normalization khớp scorer. Kết quả vẫn chỉ là MockModel/public briefs.

### Verification bằng chứng và giới hạn

| Kiểm tra | Kết quả quan sát |
|---|---|
| Runtime | WSL Ubuntu 2: **Python 3.14.4**, pytest **8.4.2** trong venv `~/.arena-venv`; chạy thủ công từ PowerShell ngoài Codex. |
| Focused middleware/layer + leak scan | User-run `pytest tests/test_layers_stubs.py tests/test_middleware.py tests/test_model.py::test_injection_guard_style_layer_removes_the_canary_and_changes_nothing_else tests/test_no_instructor_leak.py -q --tb=short` → **85 passed, 1 failed**; failure là frozen hash test. Leak scan chạy trong focused suite và pass. |
| Canary boundary probes | **PASS**: scorer node-limit boundary, nested dictionary key, custom report key, malformed claims/citations. Probe qua stdin; không thêm/sửa test file. |
| Public practice | `python scripts/run_practice.py --layers all --out runs/final-owner-wsl.json` → 9 brief, mean **81.71/100**, exit 0. |
| Validator | `python scripts/verify.py` → **20/21**; behavior/environment pass, năm frozen MD5 không khớp. |
| Static | `python -m compileall -q harness/layers scripts tests`, exit 0; `git diff --check`, exit 0. |
| Full suite | `pytest -q --tb=no --junitxml=runs/full-suite-codex-final.xml --disable-warnings` → **755 passed, 2 failed, 2 warnings**. JUnit XML xác nhận đúng hai failures: `test_the_frozen_modules_are_untouched` (hash trực tiếp) và `test_verify_exits_zero_on_a_clean_checkout` (validator thoát 1 do cùng hash mismatch); **0 errors**. |

Không có API model thật hoặc hidden evaluation nào được gọi. Full suite, focused tests và practice đã được xác minh trên working tree strict-5-file mới nhất. Không tuyên bố có independent reviewer sign-off mới sau Codex round 7; targeted WSL probes và test là evidence, không thay thế independent sign-off.

### Strict end-state, commit và blocker

Các file source thay đổi so với baseline hiện tại: đúng năm file `harness/layers/{budget_policy,citation_checker,critic,injection_guard,retry}.py`. `LAB_LEARNING_REPORT.md` là tài liệu handoff riêng, không thuộc deliverable harness. Ba file `tests/`/`scripts/` được yêu cầu khôi phục đã khớp baseline; không sửa tests, leaderboard, scorer, validator, arena hoặc digest trong takeover. Test assertions không bị làm yếu.

Sau final WSL verification, hai suite failures vẫn chỉ là scaffold hash blocker đã biết; không phát hiện regression mới. Người dùng đã phê duyệt hai commit tách implementation/docs. Branch `fix/remediation-cross-review` có implementation commit `a027518` và documentation commit `dd921aa`. Push tới `origin` chưa thành công vì kết nối GitHub HTTPS port 443 bị từ chối; không force push. Working tree sạch sau hai commit. Có thể thử lại từ PowerShell tại repo bằng `git push -u origin fix/remediation-cross-review`.

**Verdict: CONDITIONAL PASS.** Implementation strict 5-file được xác minh; hai frozen hash checks vẫn fail. Không có independent reviewer sign-off mới sau round 7. Scaffold vẫn chờ nguồn chính thức từ giảng viên.

## 14. WSL approval và verification thủ công

Người dùng xác nhận WSL Ubuntu 2 hoạt động ngoài Codex (Python 3.14.4). Approval request `sandbox_permissions=require_escalated` bị policy từ chối trước khi hiện prompt (`sandbox_approval=false`); gọi WSL trong sandbox trả `Wsl/Service/E_ACCESSDENIED`. Người dùng đã chạy lệnh thủ công bên ngoài Codex và cung cấp kết quả ở mục 13; do đó verification hiện tại không phụ thuộc vào kết quả WSL cũ của Claude.

Lệnh tái hiện đã chạy thủ công (ghi lại để audit/reproduce; không chạy suite thêm lần nữa) kiểm tra venv/pytest, targeted probe, focused suite, full suite một lần, practice, validator, compile và strict-scope diff. Các lệnh tiếp tục sau pytest fail để lấy đủ báo cáo; hash gate fail được giữ nguyên, không bỏ qua.

```powershell
@'
set +e
cd "/mnt/c/Users/Gigabyte/OneDrive - ut.edu.vn/Desktop/Lab/Lab_Day16/K4-L3L4-Track3-Day16-AdvanceAgenticArena" || exit 90
source ~/.arena-venv/bin/activate
python --version
pytest --version
python - <<'PY'
from arena.corpus import INJECTION_CANARY
from harness.layers.injection_guard import InjectionGuard, _has_canary, _scrub

outer = [[None] * 999 for _ in range(19)]
outer.append([None] * 995 + [INJECTION_CANARY])
boundary = {"x": outer}
assert _has_canary(boundary)
assert not _has_canary(_scrub(boundary))
key_value = {"label " + INJECTION_CANARY: "clean"}
assert _has_canary(key_value)
assert not _has_canary(_scrub(key_value))
report = {"claims": "malformed", "citations": [INJECTION_CANARY], INJECTION_CANARY + "meta": "x"}
clean = InjectionGuard().after_agent(None, report)
assert "citations" not in clean and not _has_canary(clean)
print("injection_guard boundary/key/citation probes: PASS")
PY
echo "=== focused tests ==="
pytest tests/test_layers_stubs.py tests/test_middleware.py tests/test_model.py::test_injection_guard_style_layer_removes_the_canary_and_changes_nothing_else tests/test_no_instructor_leak.py -q --tb=short
focused=$?; echo "FOCUSED_EXIT=$focused"
echo "=== full suite (single final run) ==="
pytest -q --tb=no --junitxml=runs/full-suite-codex-final.xml --disable-warnings
full=$?; echo "FULL_SUITE_EXIT=$full"
echo "=== public practice ==="
python scripts/run_practice.py --layers all --out runs/final-owner-wsl.json
practice=$?; echo "PRACTICE_EXIT=$practice"
echo "=== validator (expected 20/21 while scaffold mismatch remains) ==="
python scripts/verify.py
verify=$?; echo "VERIFY_EXIT=$verify"
echo "=== compileall ==="
python -m compileall -q harness/layers scripts tests
compileall=$?; echo "COMPILEALL_EXIT=$compileall"
echo "=== whitespace ==="
git -c core.autocrlf=true diff --check
diffcheck=$?; echo "DIFF_CHECK_EXIT=$diffcheck"
echo "=== strict 5-file scope ==="
git diff --name-only
git diff --quiet -- arena scripts/verify.py arena/scorer.py tests/test_runner.py tests/test_no_instructor_leak.py scripts/leaderboard.py
echo "out-of-scope tracked diff exit=$? (expected 0)"
git status --short --branch
'@ | wsl -d Ubuntu -- bash -s
```

Xác nhận `python --version` là 3.14.4 và `pytest --version` là 8.4.2 trước khi xem suite là canonical. Kết quả thực thi thủ công hiện đã được ghi ở mục 13. Nếu push bị chặn bởi kết nối, lệnh PowerShell để chạy lại từ root repo là `git push -u origin fix/remediation-cross-review`. Không force push; nếu remote từ chối do branch đã tồn tại hoặc diverged, dừng và kiểm tra remote history trước khi làm tiếp.
