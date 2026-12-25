# Base Harness

[Tiếng Việt](#tiếng-việt) · [English](#english)

## Tiếng Việt

Harness dùng lại được cho Spec-Driven Development (SDD) trong kỹ thuật phần mềm.

### 1. Lệnh, agent, skill và rule

**Lệnh (`.claude/commands/`)**

| Lệnh | Chức năng |
| --- | --- |
| `/onboard` | Tạo constitution của dự án (mission, tech stack, roadmap) từ template, cho dự án mới (greenfield) hoặc dự án có sẵn (brownfield). |
| `/feature <mô tả>` | Viết spec cho một feature mới: hỏi Q&A (tên feature, không trùng feature nào khác kể cả đã archive; Owner; chỗ còn thiếu), viết `context/features/<ts>_<featureName>/spec.md` từ template, nhờ subagent `spec-reviewer` kiểm tra, sửa theo kết quả, rồi để người dùng Duyệt/Sửa lại/Huỷ (Huỷ thì xoá thư mục). Cần có constitution trước. |
| `/feature-plan [featureName]` | Viết plan cho một feature có spec đã `Approved`: hỏi các OQ còn Open (trả lời thì cập nhật spec, để mở thì ghi vào Assumptions), hỏi Q&A (Owner lấy từ spec, các chỗ kỹ thuật còn thiếu), với brownfield thì quét code liên quan bằng `codebase-scan`, viết `plan.md` và `tasks.md` (TDD chặt) từ template, nhờ subagent `plan-reviewer` kiểm tra, sửa, rồi Duyệt/Sửa lại/Huỷ (Huỷ thì xoá plan mới hoặc khôi phục plan cũ). Sau `/feature-change` thì cập nhật delta: chỉ sửa phần mà các ID bị đổi cần, task mới hoặc bị đổi về `Todo` với Version mới, task khác giữ nguyên (kể cả task `Done`). |
| `/feature-change <featureName> <thay đổi>` | Sửa một feature có spec đã `Approved` hoặc `Implemented`, bắt đầu từ spec. Với feature `Implemented`: AI đề xuất lên major hay minor và note của version, người dùng xác nhận; chép `spec.md`, `plan.md`, `tasks.md`, `verify.md` cũ vào `versions/v<version cũ>/`. Với spec `Approved`: version giữ nguyên. Hỏi Q&A, sửa `spec.md` (Draft, Version mới, thêm dòng Version history), nhờ `spec-reviewer` kiểm tra, rồi Duyệt (spec `Approved`, `plan.md` về Draft để `/feature-plan` cập nhật delta)/Sửa lại/Huỷ (khôi phục bản cũ). Thay đổi bị ngắt giữa chừng (spec còn Draft hoặc In review) thì chạy lại lệnh để làm tiếp từ bước kiểm tra; khi đó Huỷ không khôi phục gì. |
| `/feature-implement <featureName>` | Triển khai các task của một feature có spec và plan đã `Approved`. Tên feature là bắt buộc (sai chính tả một chút thì hỏi lại với các tên gần giống, không có thì liệt kê feature rồi dừng). Lần đầu của mỗi Version tạo `verify.md` từ template với Baseline (`git status`); chạy lần lượt từng task `Todo` theo `Depends` bằng subagent `test-writer` hoặc `coder`, kiểm kết quả và file bị đổi (ngoài Files của task và `.claude/` là lỗi), rồi đánh `Done`; gặp lỗi thì hỏi Thử lại/Dừng (chạy lại lệnh để làm tiếp). Cuối cùng subagent `verifier` kiểm tra, báo cáo ghi vào `verify.md`: PASS thì Chấp nhận (spec và plan thành `Implemented`)/Dừng; FAIL thì Sửa (đưa task liên quan về `Todo`, chạy lại `coder`, kiểm lại)/Dừng. Không commit. |
| `/harness-mod <thay đổi>` | Sửa harness theo mô tả: hỏi một vòng Q&A, rồi một vòng kiểm tra mâu thuẫn (hỏi thêm một lần nếu cần), hiện kế hoạch từng bước để người dùng Duyệt/Sửa lại/Huỷ, rồi áp dụng bằng skill `harness-update`. |
| `/drift` | Tìm những chỗ bị sót khi harness vừa được sửa (đường dẫn, tên, quy tắc cũ), hỏi chỗ nào cần sửa, kiểm tra mâu thuẫn, hiện kế hoạch để Duyệt/Sửa lại/Huỷ, rồi sửa bằng skill `harness-update`. |

**Agent (`.claude/agents/`)**

| Agent | Chức năng |
| --- | --- |
| `spec-reviewer` | Subagent của `/feature` và `/feature-change`, chỉ đọc: đọc một `spec.md` và constitution, trả về danh sách lỗi (trái constitution, FR thiếu AC, AC/NFR không đo được, chỗ mơ hồ → gợi ý OQ-n, ID sai, mục còn trống, Version và dòng Version history của nó). |
| `plan-reviewer` | Subagent của `/feature-plan`, chỉ đọc: đọc `spec.md`, `plan.md`, `tasks.md` của một feature và constitution, trả về danh sách lỗi (trái constitution, lỗ hổng truy vết từ skill `trace-check` ở chế độ before-code, NFR chưa có cách đo, sai thứ tự TDD, task song song sửa chung file, contract mơ hồ, OQ Open chưa có trong Assumptions, Version của plan khác spec hoặc Changed ID chưa có task (từ version trên 1.0), ID sai, mục còn trống). |
| `test-writer` | Subagent của `/feature-implement`: viết test cho một task `test-writer` (chỉ trong Files của task, tên mỗi test bắt đầu bằng ID của AC) từ mục Interfaces and contracts của plan; dùng `run-checks` để thấy test mới hoặc bị đổi FAIL đúng lý do (test cũ được PASS; task chỉ xoá test thì các test còn lại phải PASS; tự sửa test tối đa 3 lần; test mới PASS ngay thì báo lại); trả về READY / PASSED-EARLY / STUCK; không đổi Status của task. |
| `coder` | Subagent của `/feature-implement`: viết code cho một task `coder` (chỉ trong Files, không bao giờ sửa file test) đến khi `run-checks` cho test PASS (file test đã bị xoá hết thì chạy toàn bộ test), hoặc làm task `setup` đến khi đạt Done when; tối đa 3 lần, sau đó giữ nguyên thay đổi và báo STUCK; trả về DONE / STUCK; không đổi Status của task. |
| `verifier` | Subagent của `/feature-implement`, không sửa file: chạy `run-checks` (test/lint/build toàn dự án), `trace-check` chế độ after-code, kiểm Definition of Done, và file bị đổi so với Baseline trong `verify.md` mà không thuộc Files của task nào (ngoài `.claude/`); trả báo cáo theo format `verify.md` với Result PASS / FAIL. |

**Skill (`.claude/skills/`)**

| Skill | Chức năng |
| --- | --- |
| `codebase-scan` | Dùng bởi `/onboard` (brownfield, toàn bộ dự án) và `/feature-plan` (brownfield, chỉ phần liên quan: từ khoá/module cộng file import một cấp): đọc code trong phạm vi (bỏ file sinh ra, file của bên thứ ba và `.env`), trả về stack, lệnh build/test/lint/format (kể cả lệnh test một file, lint/format ở chế độ chỉ kiểm tra; không chạy), module chính và entry point theo một format cố định; không ghi file; không hiện trong menu `/`. |
| `run-checks` | Dùng bởi các agent `test-writer`, `coder`, `verifier`: chạy đúng lệnh test/lint/build/format ghi trong `techstack.md` → Tooling (một file test nếu có phạm vi; không đoán lệnh, không thêm `--write`/`--fix`), báo file bị đổi sau khi chạy, trả kết quả theo format cố định (PASS / FAIL / NO-COMMAND, số lượng, tối đa 20 lỗi, không kèm log đầy đủ); không hiện trong menu `/`. |
| `trace-check` | Dùng bởi `plan-reviewer` (chế độ before-code) và agent `verifier` (chế độ after-code): chỉ đọc `spec.md`, `plan.md`, `tasks.md` của một feature (bỏ qua ID trong spec đã đánh dấu `Removed in <version>`); kiểm AC → Test strategy, US/FR/NFR → task và file test trong Traceability, task có tồn tại, Refs của task trỏ đúng ID trong spec (hoặc `setup`), file test ↔ Files của task `test-writer`; after-code kiểm thêm file test có tồn tại và task đã `Done`; trả về chế độ, số liên kết OK và danh sách GAPS; không chạy lệnh; không hiện trong menu `/`. |
| `harness-update` | Dùng cho mọi thay đổi harness: thực hiện thay đổi, kiểm tra lại toàn bộ harness để đồng bộ các chỗ liên quan, rồi ghi một harness log trong `.claude/archive/log/harness/` và thêm một dòng tóm tắt vào `.claude/change-summary/harness.jsonl`; không hiện trong menu `/`. |

Chỉ tách một quy trình thành skill khi nó được dùng lại từ 2 nơi trở lên (kể cả nơi đã lên kế hoạch) hoặc cần kèm script. `run-checks` được dùng bởi `test-writer`, `coder`, `verifier`; `trace-check` bởi `plan-reviewer` và `verifier`.

**Rule (`.claude/rules/`)**

| Rule | Khi nào được nạp | Nội dung |
| --- | --- | --- |
| `naming.md` | Luôn nạp | Nơi duy nhất định nghĩa cách đặt tên: tên có thời gian, short-name, version của feature (major.minor), thư mục feature, thư mục snapshot version, file harness log. |
| `change-summary.md` | Khi đụng tới `.claude/change-summary/**` | Định dạng các file `.jsonl`, JSON viết gọn, chỉ thêm dòng mới, bảng `act`/`path`/`cmd` của `event.jsonl`, bảng hành động → `phase`/`status` của `features.jsonl`. |
| `templates.md` | Khi đụng tới `.claude/template/**` | Quy tắc mirror `template/X`; phần chưa quyết định là file rỗng hoặc chỉ có `.gitkeep`; bảng cần điền là bảng trống (chỉ dòng tiêu đề) nằm ngoài comment. |
| `constitution.md` | Khi đụng tới `.claude/context/constitution/**` | Constitution ưu tiên hơn mọi thứ; chỉ sửa khi người dùng yêu cầu rõ. |

### 2. Luồng làm việc hiện tại

```mermaid
%%{init: {"flowchart": {"htmlLabels": false, "wrappingWidth": 500}, "themeVariables": {"fontFamily": "arial"}} }%%
flowchart TD
    ON(["/onboard"]) --> T{"Brownfield hay greenfield?"}
    T -->|Brownfield| CS["Skill codebase-scan:<br/>stack, lệnh, module, entry point"]
    T -->|Greenfield| RQ["Nạp docs/requirements/<br/>+ README.md gốc (nếu có)"]
    CS -->|+ requirements nếu có| RQ
    RQ --> C["Sinh ra / cập nhật context/constitution/:<br/>mission.md, techstack.md, roadmap.md<br/>(hỏi người dùng khi thiếu thông tin)"]
    C --> GC{"👤 HUMAN Gate<br/>Đọc, Q&amp;A với AI"}
    GC -->|"Sửa: chạy lại /onboard (cập nhật)"| ON
    GC -->|OK| FE(["/feature &lt;mô tả&gt;"])

    FE --> FQ["Q&amp;A, sinh ra thư mục<br/>context/features/YYYYMMDD_HHMMPGGMM_featureName/"]
    FQ --> SP["Sinh ra / sửa spec.md,<br/>subagent spec-reviewer kiểm tra"]
    SP --> GS{"👤 HUMAN Gate<br/>Duyệt spec"}
    GS -->|Chưa được: Sửa lại| SP
    GS -->|Huỷ| XS["Xoá thư mục feature"]
    GS -->|OK: Duyệt| FP(["/feature-plan [featureName]"])

    FP --> PQ["OQ còn Open, Q&amp;A,<br/>codebase-scan nếu brownfield"]
    PQ --> PT["Sinh ra / sửa plan.md + tasks.md (TDD chặt;<br/>cập nhật delta sau /feature-change),<br/>subagent plan-reviewer kiểm tra"]
    PT --> GP{"👤 HUMAN Gate<br/>Duyệt plan"}
    GP -->|Chưa được: Sửa lại| PT
    GP -->|Huỷ| XP["Xoá plan mới / khôi phục plan cũ"]
    GP -->|OK: Duyệt| FI(["/feature-implement &lt;featureName&gt;"])

    FI --> VB["Sinh ra verify.md cho mỗi Version<br/>(Baseline: git status)"]
    VB --> TK["Từng task Todo theo Depends:<br/>subagent test-writer → coder<br/>(lỗi: hỏi Thử lại / Dừng)"]
    TK --> VF["Subagent verifier kiểm tra<br/>→ báo cáo vào verify.md"]
    VF --> GI{"👤 HUMAN Gate<br/>PASS: Chấp nhận / Dừng<br/>FAIL: Sửa / Dừng"}
    GI -->|"FAIL, Sửa: task về Todo"| TK
    GI -->|PASS, Chấp nhận| IM["spec.md + plan.md: Implemented"]
    IM -.->|xác nhận xong<br/>chưa quyết định| A["Chuyển nguyên thư mục sang archive/features/<br/>(cách kiểm định và lệnh chưa quyết định)"]

    IM -->|Cần sửa| FC(["/feature-change &lt;featureName&gt; &lt;thay đổi&gt;<br/>(spec Approved hoặc Implemented)"])
    FC --> CQ["Q&amp;A; nếu Implemented: AI đề xuất major/minor + note,<br/>chép bản cũ vào versions/v&lt;version cũ&gt;/"]
    CQ --> CE["Sửa spec.md (Draft, Version mới,<br/>dòng Version history),<br/>subagent spec-reviewer kiểm tra"]
    CE --> GV{"👤 HUMAN Gate<br/>Duyệt thay đổi"}
    GV -->|Chưa được: Sửa lại| CE
    GV -->|Huỷ| XV["Khôi phục bản cũ"]
    GV -->|"OK: Duyệt, plan.md về Draft"| FP

    HM(["/harness-mod &lt;thay đổi&gt;"]) --> HP["Q&amp;A, kiểm tra mâu thuẫn,<br/>lập kế hoạch"]
    DR(["/drift"]) --> HP
    HP --> GH{"👤 HUMAN Gate<br/>Duyệt kế hoạch"}
    GH -->|Sửa lại| HP
    GH -->|Duyệt| U["Skill harness-update: sửa, đồng bộ harness"]
    U --> L["Harness log trong archive/log/harness/<br/>+ một dòng trong change-summary/harness.jsonl"]

    classDef human fill:#fff2cc,stroke:#d6b656,color:#000
    classDef ai fill:#EEF4FF,stroke:#9DB8F2,color:#000
    classDef aidecision fill:#dae8fc,stroke:#6c8ebf,color:#000
    classDef undecided fill:#EEF4FF,stroke:#9DB8F2,color:#000,stroke-dasharray: 5 5
    class ON,FE,FP,FI,FC,HM,DR,GC,GS,GP,GI,GV,GH human
    class CS,RQ,C,FQ,SP,XS,PQ,PT,XP,VB,TK,VF,IM,CQ,CE,XV,HP,U,L ai
    class T aidecision
    class A undecided
```

Quy ước vẽ lấy từ bản vẽ tay [`docs/diagram/ai-native-workflow.drawio`](../docs/diagram/ai-native-workflow.drawio); nội dung luồng theo các lệnh.

| Ký hiệu | Ý nghĩa |
| --- | --- |
| Khối bo góc | Con người tác động: gõ lệnh slash |
| Khối góc vuông | Tiến trình tự chạy |
| Hình thoi | Quyết định |
| Nền vàng | Việc do con người làm |
| Nền xanh | Việc do AI agent làm (hình thoi xanh: AI tự quyết định) |
| 👤 HUMAN Gate | Bước người dùng phải quyết định trước khi đi tiếp |
| Viền nét đứt | Chưa quyết định |

### 3. Cấu trúc thư mục

```
.claude/
├── CLAUDE.md           # hướng dẫn chung cho Claude, cấu trúc và quy tắc của harness
├── README.md           # file này: tổng quan harness
├── .gitignore          # bỏ qua change-summary/event.jsonl (mỗi máy tự ghi)
├── settings.json       # quyền của dự án: chặn đọc file .env, chặn Edit/Write change-summary/event.jsonl và change-summary/features.jsonl; chạy hooks/protect-env.sh, hooks/log-event.sh (PostToolUse, SessionStart, InstructionsLoaded) và hooks/log-feature.sh (PostToolUse)
├── hooks/
│   ├── protect-env.sh  # chặn đọc .env và mọi .env.* trừ .env.example
│   ├── log-event.sh    # ghi một dòng cho mỗi action của agent (và mỗi lần mở phiên, mỗi file hướng dẫn được nạp: CLAUDE.md, rules, @import) vào change-summary/event.jsonl
│   └── log-feature.sh  # ghi một dòng vào change-summary/features.jsonl mỗi khi một feature sang phase hoặc status mới, kèm Version của spec.md (đọc Status và Version của spec.md/plan.md, verify.md đầu tiên của mỗi version, hoặc lệnh rm khi Huỷ)
├── rules/              # rule của Claude Code: quy ước chỉ định nghĩa một lần, lệnh và skill trỏ tới đây
│   ├── naming.md       # luôn nạp: cách đặt tên
│   ├── change-summary.md  # định dạng change-summary/*.jsonl
│   ├── templates.md    # quy tắc mirror của template/
│   └── constitution.md # constitution ưu tiên hơn mọi thứ, chỉ sửa khi được yêu cầu
├── context/
│   ├── constitution/   # sinh ra bởi /onboard: mission.md, techstack.md, roadmap.md
│   └── features/       # một thư mục cho mỗi feature chưa archive (YYYYMMDD_HHMMPGGMM_featureName/): spec.md, plan.md, tasks.md, verify.md, versions/v<version>/ (bản cũ trước mỗi lần /feature-change một feature Implemented)
├── change-summary/     # lịch sử tóm tắt, đọc trước; mỗi dòng một JSON
│   ├── harness.jsonl   # một dòng cho mỗi lần sửa harness: ts (timestamp), name, changed
│   ├── features.jsonl  # một dòng mỗi khi một feature sang phase (open, change, spec, plan, implement) hoặc status (in-progress, done, cancelled) mới: ts, name (featureName), ver (Version của spec), phase, status; chỉ hook ghi; có commit
│   └── event.jsonl     # một dòng cho mỗi action của agent và mỗi file hướng dẫn được nạp: ts (timestamp), ss (session), ag (agent), act (action), path, cmd (command); chỉ hook ghi; không commit
├── archive/            # lịch sử chi tiết: chỉ mở đúng mục cần xem, không đọc hết
│   ├── features/       # thư mục feature đã xác nhận xong, chuyển nguyên từ context/features/, giữ nguyên tên
│   └── log/
│       ├── harness/    # một file cho mỗi lần sửa harness (YYYYMMDD_HHMMPGGMM_<short-name>.md)
│       └── event/      # ghi lại công việc đang làm (định dạng chưa quyết định)
├── template/           # mirror đường dẫn của những gì harness sinh ra: file ở X có template ở template/X
│   ├── context/
│   │   ├── constitution/   # template: mission.md, techstack.md, roadmap.md
│   │   └── features/
│   │       └── YYYYMMDD_HHMMPGGMM_featureName/
│   │           ├── spec.md # template spec của feature
│   │           ├── plan.md # template plan của feature
│   │           ├── tasks.md # template danh sách task (TDD chặt, task setup)
│   │           ├── verify.md # template báo cáo kiểm cuối của verifier
│   │           └── versions/ # chỉ có .gitkeep: snapshot là bản chép của các file trên
│   ├── change-summary/
│   │   ├── harness.jsonl   # một dòng mẫu theo định dạng của change-summary/harness.jsonl
│   │   ├── features.jsonl  # một dòng mẫu theo định dạng của change-summary/features.jsonl
│   │   └── event.jsonl     # một dòng mẫu theo định dạng của change-summary/event.jsonl
│   └── archive/
│       ├── features/
│       │   └── YYYYMMDD_HHMMPGGMM_featureName/  # chỉ có .gitkeep
│       └── log/
│           ├── harness/
│           │   └── YYYYMMDD_HHMMPGGMM_short-name.md  # template harness log
│           └── event/      # chỉ có .gitkeep (định dạng chưa quyết định)
├── commands/
│   ├── onboard.md      # /onboard
│   ├── feature.md      # /feature
│   ├── feature-plan.md # /feature-plan
│   ├── feature-change.md # /feature-change
│   ├── feature-implement.md # /feature-implement
│   ├── drift.md        # /drift
│   └── harness-mod.md  # /harness-mod
├── agents/
│   ├── spec-reviewer.md  # subagent spec-reviewer
│   ├── plan-reviewer.md  # subagent plan-reviewer
│   ├── test-writer.md    # subagent test-writer
│   ├── coder.md          # subagent coder
│   └── verifier.md       # subagent verifier
└── skills/
    ├── codebase-scan/
    │   └── SKILL.md    # skill codebase-scan: quét code brownfield cho /onboard và /feature-plan
    ├── run-checks/
    │   └── SKILL.md    # skill run-checks: chạy test/lint/build/format từ Tooling, trả kết quả gọn
    ├── trace-check/
    │   └── SKILL.md    # skill trace-check: kiểm truy vết spec ↔ plan ↔ task ↔ file test
    └── harness-update/
        └── SKILL.md    # skill harness-update
docs/
├── diagram/
│   └── ai-native-workflow.drawio  # bản vẽ tay của workflow: sơ đồ Mermaid ở trên dùng quy ước vẽ của nó, nội dung theo các lệnh
└── requirements/       # dev đặt yêu cầu của khách vào đây
```

Cách đặt tên (kể cả tên có thời gian `YYYYMMDD_HHMMPGGMM_`) chỉ được định nghĩa trong `.claude/rules/naming.md`.

## English

A reusable harness for Spec-Driven Development (SDD) in software engineering.

### 1. Commands, agents, skills and rules

**Commands (`.claude/commands/`)**

| Command | What it does |
| --- | --- |
| `/onboard` | Creates the project constitution (mission, tech stack, roadmap) from the templates, for a new (greenfield) or an existing (brownfield) project. |
| `/feature <description>` | Writes the spec of a new feature: Q&A (feature name, not used by any other feature, archived ones included; Owner; missing points), writes `context/features/<ts>_<featureName>/spec.md` from the template, has the `spec-reviewer` subagent review it, fixes the findings, then lets the user Approve/Revise/Cancel (Cancel deletes the folder). Needs the constitution first. |
| `/feature-plan [featureName]` | Writes the plan of a feature whose spec is `Approved`: asks the spec's Open OQs (answered → spec updated, left open → Assumptions), Q&A (Owner proposed from the spec, missing technical points), scans the related code with `codebase-scan` for a brownfield project, writes `plan.md` and `tasks.md` (strict TDD) from the templates, has the `plan-reviewer` subagent review them, fixes the findings, then Approve/Revise/Cancel (Cancel deletes a new plan or restores the earlier one). After `/feature-change`, a delta update: only what the changed IDs need, new or changed tasks `Todo` with the new Version, other tasks kept (`Done` ones included). |
| `/feature-change <featureName> <change>` | Changes a feature whose spec is `Approved` or `Implemented`, starting from the spec. For an `Implemented` feature: the AI proposes a major or minor version and its note, the user confirms; the earlier `spec.md`, `plan.md`, `tasks.md`, `verify.md` are copied to `versions/v<earlier version>/`. For an `Approved` spec: the version stays. Q&A, edits `spec.md` (Draft, new Version, a Version history row), has `spec-reviewer` review it, then Approve (spec `Approved`, `plan.md` back to Draft for a delta update by `/feature-plan`)/Revise/Cancel (restores the earlier files). An interrupted change (spec still Draft or In review) is resumed from the review by running the command again; Cancel then restores nothing. |
| `/feature-implement <featureName>` | Implements the tasks of a feature whose spec and plan are `Approved`. The feature name is required (a near miss → asks among close names; none → lists the features and stops). On the first run of each Version writes `verify.md` from the template with the Baseline (`git status`); runs the `Todo` tasks one at a time by `Depends` with the `test-writer` or `coder` subagent, checks the result and the files changed (outside the task's Files and `.claude/` = error), then sets `Done`; on an error asks Retry/Stop (running it again resumes). Then the `verifier` subagent checks the feature and its report goes into `verify.md`: PASS → Accept (spec and plan become `Implemented`)/Stop; FAIL → Fix (related tasks back to `Todo`, `coder` rerun, verify again)/Stop. Never commits. |
| `/harness-mod <changes>` | Changes the harness as described: a Q&A round, then a conflict-check round (one follow-up if needed), shows a step-by-step plan to Approve/Revise/Cancel, then applies it with the `harness-update` skill. |
| `/drift` | Finds spots missed when the harness was last changed (stale paths, names, rules), asks which to fix, checks for conflicts, shows a plan to Approve/Revise/Cancel, then fixes them with the `harness-update` skill. |

**Agents (`.claude/agents/`)**

| Agent | What it does |
| --- | --- |
| `spec-reviewer` | Read-only subagent of `/feature` and `/feature-change`: reads one `spec.md` and the constitution, returns findings (constitution conflicts, FR without AC, untestable AC/NFR, ambiguity → suggested OQ-n, wrong IDs, empty sections, Version and its Version history row). |
| `plan-reviewer` | Read-only subagent of `/feature-plan`: reads one feature's `spec.md`, `plan.md`, `tasks.md` and the constitution, returns findings (constitution conflicts, traceability gaps from the `trace-check` skill in before-code mode, NFR without a measure, wrong TDD order, parallel tasks sharing files, vague contracts, Open OQs missing from Assumptions, plan Version not the spec's or a Changed ID with no task (above version 1.0), wrong IDs, empty sections). |
| `test-writer` | Subagent of `/feature-implement`: writes the tests of one `test-writer` task (only in the task's Files; each test name starts with its AC ID) from the plan's Interfaces and contracts; uses `run-checks` to see the new or changed ones FAIL for the expected reason (older tests may PASS; for a task that only removes tests, the tests left must PASS; fixes its tests at most 3 times; reports back if a new test PASSes at once); returns READY / PASSED-EARLY / STUCK; never changes a task's Status. |
| `coder` | Subagent of `/feature-implement`: writes the code of one `coder` task (only in its Files, never a test file) until `run-checks` shows the tests PASS (the whole test suite when those test files were removed), or does a `setup` task until its Done when; at most 3 tries, then keeps its changes and reports STUCK; returns DONE / STUCK; never changes a task's Status. |
| `verifier` | Subagent of `/feature-implement`, edits no file: `run-checks` (test/lint/build on the whole project), `trace-check` in after-code mode, the Definition of Done, and files changed since the `verify.md` Baseline that are in no task's Files (outside `.claude/`); returns a report in the `verify.md` format with Result PASS / FAIL. |

**Skills (`.claude/skills/`)**

| Skill | What it does |
| --- | --- |
| `codebase-scan` | Used by `/onboard` (brownfield, whole project) and `/feature-plan` (brownfield, a scope: keywords/modules plus files one import level away): reads the project code in scope (skipping generated and third-party files and `.env`), returns the stack, build/test/lint/format commands (also test one file, lint/format check-only; never run), main modules and entry points in a fixed format; writes no file; hidden from the `/` menu. |
| `run-checks` | Used by the `test-writer`, `coder` and `verifier` agents: runs the exact test/lint/build/format command from `techstack.md` → Tooling (one test file for a scope; never guesses a command, never adds `--write`/`--fix`), reports files changed by the run, returns a fixed-format result (PASS / FAIL / NO-COMMAND, counts, at most 20 failures, no full log); hidden from the `/` menu. |
| `trace-check` | Used by `plan-reviewer` (before-code mode) and the `verifier` agent (after-code mode): reads only one feature's `spec.md`, `plan.md`, `tasks.md` (skipping spec IDs marked `Removed in <version>`); checks AC → Test strategy, US/FR/NFR → tasks and test files in Traceability, tasks exist, task Refs → spec IDs (or `setup`), test files ↔ `test-writer` task Files; after-code also checks test files exist and tasks are `Done`; returns the mode, the OK link count and a GAPS list; runs no command; hidden from the `/` menu. |
| `harness-update` | Used on every harness change: makes the change, re-checks the whole harness to sync related spots, then writes one harness log in `.claude/archive/log/harness/` and appends a summary line to `.claude/change-summary/harness.jsonl`; hidden from the `/` menu. |

A procedure becomes a skill only when it is reused from two or more places (planned ones count) or needs a bundled script. `run-checks` is used by `test-writer`, `coder` and `verifier`; `trace-check` by `plan-reviewer` and `verifier`.

**Rules (`.claude/rules/`)**

| Rule | When it is loaded | What it holds |
| --- | --- | --- |
| `naming.md` | Always | The only definition of names: time-stamped names, short names, feature versions (major.minor), feature folders, version snapshot folders, harness log files. |
| `change-summary.md` | When `.claude/change-summary/**` is touched | Format of the `.jsonl` files, compact JSON, append-only, the `act`/`path`/`cmd` table of `event.jsonl`, the action → `phase`/`status` table of `features.jsonl`. |
| `templates.md` | When `.claude/template/**` is touched | The `template/X` mirror rule; undecided parts are an empty file or `.gitkeep` only; a table to fill is an empty table (header row only) outside comments. |
| `constitution.md` | When `.claude/context/constitution/**` is touched | The constitution overrides everything; change it only when the user explicitly asks. |

### 2. Current flow

```mermaid
%%{init: {"flowchart": {"htmlLabels": false, "wrappingWidth": 500}, "themeVariables": {"fontFamily": "arial"}} }%%
flowchart TD
    ON(["/onboard"]) --> T{"Brownfield or greenfield?"}
    T -->|Brownfield| CS["codebase-scan skill:<br/>stack, commands, modules, entry points"]
    T -->|Greenfield| RQ["Load docs/requirements/<br/>+ root README.md (if any)"]
    CS -->|+ requirements if any| RQ
    RQ --> C["Write / update context/constitution/:<br/>mission.md, techstack.md, roadmap.md<br/>(asks the user when information is missing)"]
    C --> GC{"👤 HUMAN Gate<br/>Read, Q&amp;A with AI"}
    GC -->|"Fix: rerun /onboard (update)"| ON
    GC -->|OK| FE(["/feature &lt;description&gt;"])

    FE --> FQ["Q&amp;A, create the folder<br/>context/features/YYYYMMDD_HHMMPGGMM_featureName/"]
    FQ --> SP["Write / fix spec.md,<br/>spec-reviewer subagent review"]
    SP --> GS{"👤 HUMAN Gate<br/>Approve spec"}
    GS -->|Not yet: Revise| SP
    GS -->|Cancel| XS["Delete the feature folder"]
    GS -->|OK: Approve| FP(["/feature-plan [featureName]"])

    FP --> PQ["Open OQs, Q&amp;A,<br/>codebase-scan for brownfield"]
    PQ --> PT["Write / fix plan.md + tasks.md (strict TDD;<br/>delta update after /feature-change),<br/>plan-reviewer subagent review"]
    PT --> GP{"👤 HUMAN Gate<br/>Approve plan"}
    GP -->|Not yet: Revise| PT
    GP -->|Cancel| XP["Delete the new plan / restore the earlier one"]
    GP -->|OK: Approve| FI(["/feature-implement &lt;featureName&gt;"])

    FI --> VB["Write verify.md for each Version<br/>(Baseline: git status)"]
    VB --> TK["Each Todo task by Depends:<br/>test-writer → coder subagents<br/>(on error: asks Retry / Stop)"]
    TK --> VF["verifier subagent check<br/>→ report in verify.md"]
    VF --> GI{"👤 HUMAN Gate<br/>PASS: Accept / Stop<br/>FAIL: Fix / Stop"}
    GI -->|"FAIL, Fix: tasks back to Todo"| TK
    GI -->|PASS, Accept| IM["spec.md + plan.md: Implemented"]
    IM -.->|confirmed done<br/>not decided yet| A["Folder moved whole to archive/features/<br/>(done check and command not decided yet)"]

    IM -->|Needs a change| FC(["/feature-change &lt;featureName&gt; &lt;change&gt;<br/>(spec Approved or Implemented)"])
    FC --> CQ["Q&amp;A; if Implemented: AI proposes major/minor + note,<br/>copies the earlier files to versions/v&lt;earlier version&gt;/"]
    CQ --> CE["Edit spec.md (Draft, new Version,<br/>Version history row),<br/>spec-reviewer subagent review"]
    CE --> GV{"👤 HUMAN Gate<br/>Approve change"}
    GV -->|Not yet: Revise| CE
    GV -->|Cancel| XV["Restore the earlier files"]
    GV -->|"OK: Approve, plan.md back to Draft"| FP

    HM(["/harness-mod &lt;changes&gt;"]) --> HP["Q&amp;A, conflict check,<br/>plan"]
    DR(["/drift"]) --> HP
    HP --> GH{"👤 HUMAN Gate<br/>Approve plan"}
    GH -->|Revise| HP
    GH -->|Approve| U["harness-update skill: change, sync the harness"]
    U --> L["Harness log in archive/log/harness/<br/>+ one line in change-summary/harness.jsonl"]

    classDef human fill:#fff2cc,stroke:#d6b656,color:#000
    classDef ai fill:#EEF4FF,stroke:#9DB8F2,color:#000
    classDef aidecision fill:#dae8fc,stroke:#6c8ebf,color:#000
    classDef undecided fill:#EEF4FF,stroke:#9DB8F2,color:#000,stroke-dasharray: 5 5
    class ON,FE,FP,FI,FC,HM,DR,GC,GS,GP,GI,GV,GH human
    class CS,RQ,C,FQ,SP,XS,PQ,PT,XP,VB,TK,VF,IM,CQ,CE,XV,HP,U,L ai
    class T aidecision
    class A undecided
```

The drawing conventions come from the hand drawing [`docs/diagram/ai-native-workflow.drawio`](../docs/diagram/ai-native-workflow.drawio); the content of the flow follows the commands.

| Mark | Meaning |
| --- | --- |
| Rounded block | A person acts: types a slash command |
| Sharp-cornered block | A step that runs on its own |
| Rhombus | A decision |
| Yellow fill | Done by a person |
| Blue fill | Done by an AI agent (blue rhombus: the AI decides) |
| 👤 HUMAN Gate | A step where the user must decide before the flow goes on |
| Dashed border | Not decided yet |

### 3. Folder structure

```
.claude/
├── CLAUDE.md           # main instructions for Claude: harness layout and rules
├── README.md           # this file: harness overview
├── .gitignore          # ignores change-summary/event.jsonl (each machine writes its own)
├── settings.json       # project permissions: denies reading .env files and Edit/Write of change-summary/event.jsonl and change-summary/features.jsonl; runs hooks/protect-env.sh, hooks/log-event.sh (PostToolUse, SessionStart, InstructionsLoaded) and hooks/log-feature.sh (PostToolUse)
├── hooks/
│   ├── protect-env.sh  # blocks reading .env and every .env.* except .env.example
│   ├── log-event.sh    # appends one line per agent action (and per session start and per loaded instruction file: CLAUDE.md, rules, @ imports) to change-summary/event.jsonl
│   └── log-feature.sh  # appends one line to change-summary/features.jsonl each time a feature reaches a new phase or status, with the spec.md Version (from the Status and Version of spec.md/plan.md, the first verify.md of each version, or rm on Cancel)
├── rules/              # Claude Code rules: conventions defined once; commands and skills point here
│   ├── naming.md       # always loaded: how things are named
│   ├── change-summary.md  # format of change-summary/*.jsonl
│   ├── templates.md    # the template/ mirror rule
│   └── constitution.md # the constitution overrides everything; change it only when asked
├── context/
│   ├── constitution/   # generated by /onboard: mission.md, techstack.md, roadmap.md
│   └── features/       # one folder per feature not yet archived (YYYYMMDD_HHMMPGGMM_featureName/): spec.md, plan.md, tasks.md, verify.md, versions/v<version>/ (the earlier files before each /feature-change of an Implemented feature)
├── change-summary/     # short history, read first; one JSON object per line
│   ├── harness.jsonl   # one line per harness change: ts (timestamp), name, changed
│   ├── features.jsonl  # one line each time a feature reaches a new phase (open, change, spec, plan, implement) or status (in-progress, done, cancelled): ts, name (featureName), ver (spec Version), phase, status; written only by the hook; committed
│   └── event.jsonl     # one line per agent action and per loaded instruction file: ts (timestamp), ss (session), ag (agent), act (action), path, cmd (command); written only by the hook; not committed
├── archive/            # detailed history: open only the entry you need, never read it all
│   ├── features/       # feature folders confirmed done, moved whole from context/features/ with the same name
│   └── log/
│       ├── harness/    # one file per harness change (YYYYMMDD_HHMMPGGMM_<short-name>.md)
│       └── event/      # record of the work being done (format not decided yet)
├── template/           # mirrors the paths of what the harness generates: a file at X has its template at template/X
│   ├── context/
│   │   ├── constitution/   # templates: mission.md, techstack.md, roadmap.md
│   │   └── features/
│   │       └── YYYYMMDD_HHMMPGGMM_featureName/
│   │           ├── spec.md # feature spec template
│   │           ├── plan.md # feature plan template
│   │           ├── tasks.md # feature task list template (strict TDD, setup tasks)
│   │           ├── verify.md # template of the verifier's final report
│   │           └── versions/ # .gitkeep only: a snapshot holds copies of the files above
│   ├── change-summary/
│   │   ├── harness.jsonl   # one placeholder line in the format of change-summary/harness.jsonl
│   │   ├── features.jsonl  # one placeholder line in the format of change-summary/features.jsonl
│   │   └── event.jsonl     # one placeholder line in the format of change-summary/event.jsonl
│   └── archive/
│       ├── features/
│       │   └── YYYYMMDD_HHMMPGGMM_featureName/  # .gitkeep only
│       └── log/
│           ├── harness/
│           │   └── YYYYMMDD_HHMMPGGMM_short-name.md  # harness log template
│           └── event/      # .gitkeep only (format not decided yet)
├── commands/
│   ├── onboard.md      # /onboard
│   ├── feature.md      # /feature
│   ├── feature-plan.md # /feature-plan
│   ├── feature-change.md # /feature-change
│   ├── feature-implement.md # /feature-implement
│   ├── drift.md        # /drift
│   └── harness-mod.md  # /harness-mod
├── agents/
│   ├── spec-reviewer.md  # subagent spec-reviewer
│   ├── plan-reviewer.md  # subagent plan-reviewer
│   ├── test-writer.md    # subagent test-writer
│   ├── coder.md          # subagent coder
│   └── verifier.md       # subagent verifier
└── skills/
    ├── codebase-scan/
    │   └── SKILL.md    # codebase-scan skill: scans brownfield code for /onboard and /feature-plan
    ├── run-checks/
    │   └── SKILL.md    # run-checks skill: runs test/lint/build/format from Tooling, returns a compact result
    ├── trace-check/
    │   └── SKILL.md    # trace-check skill: checks spec ↔ plan ↔ task ↔ test file traceability
    └── harness-update/
        └── SKILL.md    # harness-update skill
docs/
├── diagram/
│   └── ai-native-workflow.drawio  # hand drawing of the workflow: the Mermaid flow above uses its drawing conventions, its content follows the commands
└── requirements/       # the developer puts the customer's requirements here
```

Names (including time-stamped names `YYYYMMDD_HHMMPGGMM_`) are defined only in `.claude/rules/naming.md`.
