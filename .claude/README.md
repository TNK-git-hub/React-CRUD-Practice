# Base Harness

[Tiếng Việt](#tiếng-việt) · [English](#english)

## Tiếng Việt

Harness dùng lại được cho Spec-Driven Development (SDD) trong kỹ thuật phần mềm.

### 1. Lệnh, skill và rule

**Lệnh (`.claude/commands/`)**

| Lệnh | Chức năng |
| --- | --- |
| `/onboard` | Tạo constitution của dự án (mission, tech stack, roadmap) từ template, cho dự án mới (greenfield) hoặc dự án có sẵn (brownfield). |
| `/harness-mod <thay đổi>` | Sửa harness theo mô tả: hỏi một vòng Q&A, rồi một vòng kiểm tra mâu thuẫn (hỏi thêm một lần nếu cần), hiện kế hoạch từng bước để người dùng Duyệt/Sửa lại/Huỷ, rồi áp dụng bằng skill `harness-update`. |
| `/drift` | Tìm những chỗ bị sót khi harness vừa được sửa (đường dẫn, tên, quy tắc cũ), hỏi chỗ nào cần sửa, kiểm tra mâu thuẫn, hiện kế hoạch để Duyệt/Sửa lại/Huỷ, rồi sửa bằng skill `harness-update`. |

**Skill (`.claude/skills/`)**

| Skill | Chức năng |
| --- | --- |
| `harness-update` | Dùng cho mọi thay đổi harness: thực hiện thay đổi, kiểm tra lại toàn bộ harness để đồng bộ các chỗ liên quan, rồi ghi một harness log trong `.claude/archive/log/harness/` và thêm một dòng tóm tắt vào `.claude/change-summary/harness.jsonl`. |

**Rule (`.claude/rules/`)**

| Rule | Khi nào được nạp | Nội dung |
| --- | --- | --- |
| `naming.md` | Luôn nạp | Nơi duy nhất định nghĩa cách đặt tên: tên có thời gian, short-name, thư mục feature, file harness log. |
| `change-summary.md` | Khi đụng tới `.claude/change-summary/**` | Định dạng các file `.jsonl`, JSON viết gọn, chỉ thêm dòng mới, bảng `act`/`path`/`cmd` của `event.jsonl`. |
| `templates.md` | Khi đụng tới `.claude/template/**` | Quy tắc mirror `template/X`; phần chưa quyết định là file rỗng hoặc chỉ có `.gitkeep`; bảng cần điền là bảng trống (chỉ dòng tiêu đề) nằm ngoài comment. |
| `constitution.md` | Khi đụng tới `.claude/context/constitution/**` | Constitution ưu tiên hơn mọi thứ; chỉ sửa khi người dùng yêu cầu rõ. |

### 2. Luồng làm việc hiện tại

```mermaid
flowchart TD
    G["Greenfield: yêu cầu trong docs/requirements/"] --> O["/onboard"]
    B["Brownfield: repo có sẵn của khách"] --> O
    O --> C["Constitution: mission.md, techstack.md, roadmap.md"]
    C --> F["Feature: spec.md trong context/features/<br/>(lệnh chưa quyết định)"]
    F -->|xác nhận xong| A["Chuyển nguyên thư mục sang archive/features/<br/>(cách kiểm định và lệnh chưa quyết định)"]

    H["Sửa harness"] --> M["/harness-mod &lt;thay đổi&gt;"]
    H --> D["/drift"]
    M --> P["Q&amp;A, kiểm tra mâu thuẫn, kế hoạch:<br/>Duyệt / Sửa lại / Huỷ"]
    D --> P
    P -->|Duyệt| U["Skill harness-update"]
    U --> L["Harness log trong archive/log/harness/<br/>+ một dòng trong change-summary/harness.jsonl"]

    classDef undecided stroke-dasharray: 5 5
    class F,A undecided
```

### 3. Cấu trúc thư mục

```
.claude/
├── CLAUDE.md           # hướng dẫn chung cho Claude, cấu trúc và quy tắc của harness
├── README.md           # file này: tổng quan harness
├── .gitignore          # bỏ qua change-summary/event.jsonl (mỗi máy tự ghi)
├── settings.json       # quyền của dự án: chặn đọc file .env, chặn Edit/Write change-summary/event.jsonl; chạy hooks/protect-env.sh và hooks/log-event.sh (PostToolUse, SessionStart, InstructionsLoaded)
├── hooks/
│   ├── protect-env.sh  # chặn đọc .env và mọi .env.* trừ .env.example
│   └── log-event.sh    # ghi một dòng cho mỗi action của agent (và mỗi lần mở phiên, mỗi file hướng dẫn được nạp: CLAUDE.md, rules, @import) vào change-summary/event.jsonl
├── rules/              # rule của Claude Code: quy ước chỉ định nghĩa một lần, lệnh và skill trỏ tới đây
│   ├── naming.md       # luôn nạp: cách đặt tên
│   ├── change-summary.md  # định dạng change-summary/*.jsonl
│   ├── templates.md    # quy tắc mirror của template/
│   └── constitution.md # constitution ưu tiên hơn mọi thứ, chỉ sửa khi được yêu cầu
├── context/
│   ├── constitution/   # sinh ra bởi /onboard: mission.md, techstack.md, roadmap.md
│   └── features/       # một thư mục cho mỗi feature chưa archive (YYYYMMDD_HHMMPGGMM_featureName/): spec.md, sau này plan.md
├── change-summary/     # lịch sử tóm tắt, đọc trước; mỗi dòng một JSON
│   ├── harness.jsonl   # một dòng cho mỗi lần sửa harness: ts (timestamp), name, changed
│   ├── features.jsonl  # rỗng (định dạng chưa quyết định)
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
│   │           └── spec.md # template spec của feature
│   ├── change-summary/
│   │   ├── harness.jsonl   # một dòng mẫu theo định dạng của change-summary/harness.jsonl
│   │   ├── features.jsonl  # rỗng (định dạng chưa quyết định)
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
│   ├── drift.md        # /drift
│   └── harness-mod.md  # /harness-mod
└── skills/
    └── harness-update/
        └── SKILL.md    # skill harness-update
docs/
└── requirements/       # dev đặt yêu cầu của khách vào đây
```

Cách đặt tên (kể cả tên có thời gian `YYYYMMDD_HHMMPGGMM_`) chỉ được định nghĩa trong `.claude/rules/naming.md`.

## English

A reusable harness for Spec-Driven Development (SDD) in software engineering.

### 1. Commands, skills and rules

**Commands (`.claude/commands/`)**

| Command | What it does |
| --- | --- |
| `/onboard` | Creates the project constitution (mission, tech stack, roadmap) from the templates, for a new (greenfield) or an existing (brownfield) project. |
| `/harness-mod <changes>` | Changes the harness as described: a Q&A round, then a conflict-check round (one follow-up if needed), shows a step-by-step plan to Approve/Revise/Cancel, then applies it with the `harness-update` skill. |
| `/drift` | Finds spots missed when the harness was last changed (stale paths, names, rules), asks which to fix, checks for conflicts, shows a plan to Approve/Revise/Cancel, then fixes them with the `harness-update` skill. |

**Skills (`.claude/skills/`)**

| Skill | What it does |
| --- | --- |
| `harness-update` | Used on every harness change: makes the change, re-checks the whole harness to sync related spots, then writes one harness log in `.claude/archive/log/harness/` and appends a summary line to `.claude/change-summary/harness.jsonl`. |

**Rules (`.claude/rules/`)**

| Rule | When it is loaded | What it holds |
| --- | --- | --- |
| `naming.md` | Always | The only definition of names: time-stamped names, short names, feature folders, harness log files. |
| `change-summary.md` | When `.claude/change-summary/**` is touched | Format of the `.jsonl` files, compact JSON, append-only, the `act`/`path`/`cmd` table of `event.jsonl`. |
| `templates.md` | When `.claude/template/**` is touched | The `template/X` mirror rule; undecided parts are an empty file or `.gitkeep` only; a table to fill is an empty table (header row only) outside comments. |
| `constitution.md` | When `.claude/context/constitution/**` is touched | The constitution overrides everything; change it only when the user explicitly asks. |

### 2. Current flow

```mermaid
flowchart TD
    G["Greenfield: requirements in docs/requirements/"] --> O["/onboard"]
    B["Brownfield: the customer's existing repo"] --> O
    O --> C["Constitution: mission.md, techstack.md, roadmap.md"]
    C --> F["Feature: spec.md in context/features/<br/>(command not decided yet)"]
    F -->|confirmed done| A["Folder moved whole to archive/features/<br/>(done check and command not decided yet)"]

    H["Change the harness"] --> M["/harness-mod &lt;changes&gt;"]
    H --> D["/drift"]
    M --> P["Q&amp;A, conflict check, plan:<br/>Approve / Revise / Cancel"]
    D --> P
    P -->|Approve| U["harness-update skill"]
    U --> L["Harness log in archive/log/harness/<br/>+ one line in change-summary/harness.jsonl"]

    classDef undecided stroke-dasharray: 5 5
    class F,A undecided
```

### 3. Folder structure

```
.claude/
├── CLAUDE.md           # main instructions for Claude: harness layout and rules
├── README.md           # this file: harness overview
├── .gitignore          # ignores change-summary/event.jsonl (each machine writes its own)
├── settings.json       # project permissions: denies reading .env files and Edit/Write of change-summary/event.jsonl; runs hooks/protect-env.sh and hooks/log-event.sh (PostToolUse, SessionStart, InstructionsLoaded)
├── hooks/
│   ├── protect-env.sh  # blocks reading .env and every .env.* except .env.example
│   └── log-event.sh    # appends one line per agent action (and per session start and per loaded instruction file: CLAUDE.md, rules, @ imports) to change-summary/event.jsonl
├── rules/              # Claude Code rules: conventions defined once; commands and skills point here
│   ├── naming.md       # always loaded: how things are named
│   ├── change-summary.md  # format of change-summary/*.jsonl
│   ├── templates.md    # the template/ mirror rule
│   └── constitution.md # the constitution overrides everything; change it only when asked
├── context/
│   ├── constitution/   # generated by /onboard: mission.md, techstack.md, roadmap.md
│   └── features/       # one folder per feature not yet archived (YYYYMMDD_HHMMPGGMM_featureName/): spec.md, later plan.md
├── change-summary/     # short history, read first; one JSON object per line
│   ├── harness.jsonl   # one line per harness change: ts (timestamp), name, changed
│   ├── features.jsonl  # empty (format not decided yet)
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
│   │           └── spec.md # feature spec template
│   ├── change-summary/
│   │   ├── harness.jsonl   # one placeholder line in the format of change-summary/harness.jsonl
│   │   ├── features.jsonl  # empty (format not decided yet)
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
│   ├── drift.md        # /drift
│   └── harness-mod.md  # /harness-mod
└── skills/
    └── harness-update/
        └── SKILL.md    # harness-update skill
docs/
└── requirements/       # the developer puts the customer's requirements here
```

Names (including time-stamped names `YYYYMMDD_HHMMPGGMM_`) are defined only in `.claude/rules/naming.md`.
