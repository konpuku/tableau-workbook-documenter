# twbdoc のアーキテクチャ

twbdoc (tableau-workbook-documenter) は、Tableau のワークブック (`.twbx` / `.twb`) を解析して
設計書を作り、保守リスクを CI として検査し、人と AI エージェント (Tableau Agent) が一緒に
ダッシュボードを作るときの「事実」を提供するツールです。この文書は、全体の構成と
データの流れ、設計上の約束ごとをまとめたものです。利用方法は [README](../README.md) を参照してください。
(English: [architecture.en.md](architecture.en.md))

## 1. 設計原則

| 原則 | 内容 | 理由 |
|---|---|---|
| 標準ライブラリのみ | `app/twbdoc/` は Python 標準ライブラリだけで動く | 社内の Windows PC にインストールなしで配れる (同梱 Python) |
| 生成 AI を使わない | twbdoc 本体は決定的に動く。文章や修正案は書かない | 結果を再現でき、オフラインでも動き、CI に使える |
| 事実と判断を分ける | twbdoc は事実 (JSON) を出す。説明・提案は Tableau Agent が、認定は人が行う | 役割ごとに責任をはっきりさせる |
| AI の書き込みは提案 | AI が書いたものには出典 (`source: "ai"`) を付け、人が書いたものを上書きしない | 人の判断を守り、AI の出力を後から見分けられるようにする |
| ファイルが正本 | 設定・説明文・台帳は JSON ファイルで、Git で管理できる | 差分・レビュー・履歴をそのまま使える |
| 用語は Tableau 公式ヘルプ表記 | 日英の文言は Tableau のヘルプに合わせる | 利用者が画面と同じ言葉で読める |
| 見た目は modest-ui とテーマ | 部品は同梱の modest-ui の CSS、色・書体は `theme.py` のトークンだけを使う。テーマ (ライト・ダーク・デジタル庁、既定は OS に合わせる) は `<html data-theme>` で切り替え、`.twbdoc.json` の `theme` で上書きできる。Web フォントなし | 利用者の好みと環境に合わせつつ、どのテーマでも読みやすさ (コントラスト比 4.5:1 以上) をそろえ、オフラインでも同じに見せる |

## 2. 全体像

```mermaid
flowchart LR
    subgraph inputs[入力]
        file[保存済みの<br>.twbx / .twb]
        studio[Tableau Studio<br>External Client API<br>未保存の編集を含む]
    end

    subgraph core[twbdoc 本体 app/twbdoc 標準ライブラリのみ]
        loader[loader<br>XML 読み込み]
        parsers[parsers<br>XML → モデル]
        model[(model<br>イミュータブル dataclass)]
        renderers[renderers<br>Markdown / HTML / export JSON]
        ci[ci<br>ルール・差分・レビュー・計画]
        catalog[catalog<br>意味の台帳]
        notes[notes<br>説明文]
        live[live<br>監視・ローカル Web サーバー]
    end

    subgraph files[ファイル Git で管理]
        cfg[.twbdoc.json<br>CI の設定]
        notesf[名前.twbdoc/notes.json<br>説明文]
        cat[twbdoc-catalog.json<br>意味の台帳]
        out[名前.twbdoc/<br>spec・findings・history]
    end

    subgraph users[使う人・道具]
        cli[CLI / bat]
        browser[ブラウザ<br>ライブ画面]
        panel[Studio のパネル<br>ワークスペース拡張機能]
        agent[Tableau Agent<br>スキル]
        human[人<br>レビュー・認定]
    end

    file --> loader
    studio --> live --> loader
    loader --> parsers --> model
    model --> renderers
    model --> ci
    catalog --> ci
    notes --> renderers
    cfg --> ci
    notesf --> notes
    cat --> catalog
    ci --> out
    renderers --> out
    live --> browser
    live --> panel
    cli --> core
    agent -- run_ci.cmd --> cli
    agent -- 下書き apply --> notesf
    agent -- 候補の下書き apply --> cat
    human -- 認定・手直し --> cat
    human -- 手直し --> notesf
```

## 3. モジュール構成

```text
app/
├── twbdoc/                 # 本体 (単体版・Agent 版で共通。版で分岐させない)
│   ├── cli.py              # 設計書生成のコマンドライン、サブコマンドの振り分け
│   ├── commands.py         # check / export / notes / review / fix-plan / catalog / watch / studio-status
│   ├── loader.py           # twbx (zip) / twb → XML。DOCTYPE・ENTITY を拒否する
│   ├── model.py            # 中間モデル (frozen dataclass)
│   ├── parsers/            # XML → モデル (データソース・計算フィールド・シート・ダッシュボード…)
│   ├── renderers/          # モデル → Markdown / HTML / export JSON (章ごと)
│   ├── health.py           # 健康診断 (設計書の章。CI ルールの土台)
│   ├── ci/                 # CI: ルール・設定・差分・レビュー・まとめて直す計画・台帳のルール・アクセシビリティ (a11y_rules.py)
│   ├── notes.py            # 説明文 (notes.json) の読み書き・結合。ダッシュボードに置く説明とキャプションも持つ
│   ├── catalog.py          # 意味の台帳 (twbdoc-catalog.json) の読み書き・検証・結合・式の正規化
│   ├── promotion.py        # 計算の分類 (行レベル・集計・LOD・表計算) と昇格できるかの判定
│   ├── semantic.py         # 認定済み指標をセマンティックレイヤー (dbt) の定義に書き出す
│   ├── edits.py            # 計算フィールドの編集 (重複の統合・式の解説コメント) の XML の書き換え
│   ├── text_edits.py       # キャプションとダッシュボードの説明の XML の書き換え (アクセシビリティ)
│   ├── live/               # Studio の発見と取得、ファイル監視、監視ループ、HTTP + SSE サーバー、編集 (editor.py)、
│   │                       #   Studio のワークブックの保存先 (location.py: .twbx の一時コピーの判定と --location)
│   ├── sampler.py          # サンプル値 (hyper / csv / xlsx)
│   ├── theme.py            # 画面の見た目 (テーマとデザイントークン。部品は assets/modest-ui.css)
│   ├── colors.py           # 色の計算 (コントラスト比・色覚の型ごとの見え方・色差 ΔE00)
│   └── i18n.py             # 日英の訳語
├── skills/                 # Tableau Agent スキル (Agent 版のみ)
│   ├── twbdoc-ci/          # 検査・修正・質問への回答・台帳の参照 (scripts/run_ci.cmd が入口)
│   ├── twbdoc-explain/     # 説明文 (notes.json) の下書き
│   ├── twbdoc-review/      # 公開前レビュー
│   └── twbdoc-a11y/        # アクセシビリティ: ダッシュボードの説明とキャプションの下書き (notes.json)
├── studio_extension/       # Studio のパネル (ワークスペース拡張機能、Agent 版のみ)
└── *.ps1                   # 起動・配布・インストール (UTF-8 BOM 付き)
```

リポジトリ直下の `dev/macos/` は、macOS で開発・検証するためのスクリプト (スキルの起動ファイルは `run_ci.sh`) で、
配布 zip には入りません。

パーサーとレンダラーは **中間モデル** だけでつながっています。新しい要素を足すときは
「parsers に解析、model に型、renderers に出力」の順に足し、CI ルールはモデルだけを入力にします。

## 4. 主な流れ

### 4.1 設計書を作る (generate_doc.bat / `python -m twbdoc book.twbx`)

1. `loader` が twbx を展開し、XML を安全に読む。
2. `parsers` が XML から `Workbook` (モデル) を組み立てる。計算式の内部名 (`[Calculation_123]`) は表示名に置き換えた式も持つ。
3. `renderers` が章ごとに Markdown を書き、HTML に変換する。`notes.json` があれば説明文を差し込み、AI が書いた説明には印を付ける。
   先頭の「相談・引き継ぎ用のまとめ」(`renderers/brief.py`、章番号なし) は、ほかの章と同じモデル・notes・健康診断の結果から
   プレーンテキストを作り、言語 `brief` のコードブロックに入れる。HTML ではコピーボタンと「接続先を含める」が付く。

### 4.2 CI チェック (`check`)

- ルールは `Workbook` を受け取って `Finding` (id・rule・severity・target・message・fix_hint・fix_tools) を返す純関数です。
- `id` はルールと対象から作る **安定 ID** なので、編集しても同じ問題なら同じ ID になります。新規 / 解消の判定と、`.twbdoc.json` での除外に使います。
- `.twbdoc.json` は親フォルダへ遡って探し、ルールごとの重要度の上書き・除外・命名規則・許可する数値を読みます。
- 意味の台帳 (`twbdoc-catalog.json`) が見つかれば、台帳と照らし合わせるルールが加わります (6 章)。
- アクセシビリティのルール (`a11y-*`、`ci/a11y_rules.py`) は、WCAG 2.2 AA と Tableau の推奨に沿って、色・文字・ダッシュボードの構成を見ます。色の割り当ては `parsers/colors.py` が `ColorEncoding` に、文字の色・太字・背景は `parsers/text_styles.py` が `TextStyle` に読み、計算は `colors.py` (標準ライブラリのみ) で行います。しきい値は `.twbdoc.json` の `accessibility` で変えられます。設計書の 13 章 (`renderers/accessibility.py`) も同じ関数を既定のしきい値で使います。
- 終了コード: `--fail-on` 以上の検出があれば 5。GitHub Actions など本来の CI にもそのまま使えます。

### 4.3 Live CI (`watch` / live_ci.bat)

```mermaid
sequenceDiagram
    participant S as Tableau Studio
    participant R as LiveRunner
    participant W as ブラウザ / Studio のパネル
    loop 2 秒ごと
        R->>S: GET /v0/workbook (軽い: 未保存フラグ・シート構成)
        alt 構成が変わった / 5 秒経過
            R->>S: GET /v0/workbook/document (XML)
            R->>R: 解析 → CI → 前回との差分 → 設計書
            R-->>W: SSE (/events) で更新を通知
        end
    end
    W->>R: GET /api/state, /api/lineage, /spec.html
```

- Studio の発見: `%LOCALAPPDATA%\Tableau\Tableau\ExternalApi\<pid>.json` (localhost 以外の URL は無視)。トークンは表示しない。
- 取得は 2 段階です。軽い `/v0/workbook` は毎回、重い XML は構成が変わったときと一定間隔ごとに取ります (計算式の編集はシート一覧に出ないため)。
- 解析できない途中状態でも、前回の結果を残します。
- `notes.json` と台帳は更新時刻を見ていて、変わればワークブックが同じでも作り直します。
- サーバーは `127.0.0.1` だけで待ち受けます。書き込むのは **編集** (4.3.1) で人が適用を押したときだけです。保存済みのワークブックなら `<名前>.twbdoc/` に `spec.md`・`spec.html`・`findings.json`・`history.jsonl` を書きます。
- Studio がなければ、保存済みファイルの更新時刻を監視する方式に切り替えます。
- 画面 (`assets/live.html`) のタブは **監視**・**依存関係**・**設計書**・**編集** です。
  - 監視: 件数の帯 (重要度・直前の変更の新規/解消・推移) の下に、検出 (種類 = `Finding.category` ごとに 1 行、対象はチップ) と変更履歴を上下に並べます。
  - 依存関係: `GET /api/lineage` (`renderers/lineage.py` の `lineage_graph`) のノード (計算フィールド・パラメーター・フィールド・ワークシート) とエッジを、画面の中で SVG に描きます。選んだフィールドの上流・下流と、ワークブック全体を切り替えられます。
  - 変更履歴の新規・解消には `category` を付け、削除した項目は前回の表示名で出します。

#### 4.3.1 編集 (重複の統合・式の解説コメント)

```mermaid
sequenceDiagram
    participant W as ブラウザ / パネル
    participant E as live/editor.py
    participant X as edits.py
    participant S as Tableau Studio
    W->>E: POST /api/edit/preview
    E->>S: GET /v0/workbook/document
    E->>X: set_comment / merge (XML を書き換える)
    E-->>W: 変更前後の要約 (まだ書き込まない)
    W->>E: POST /api/edit/apply (人が適用を押す)
    E->>S: GET document (プレビュー時と同じか確かめる)
    E->>S: POST /v0/workbook/document:validate
    E->>S: POST /v0/workbook/document
    W->>E: POST /api/edit/undo (任意)
    E->>S: POST /v0/workbook:undo
```

- External Client API には計算フィールド専用の編集がないため、ワークブックの XML を書き換えて適用します。
  書き換えは `edits.py` と `text_edits.py` の決定的な関数だけで行い、文章は作りません
  (コメント・説明・キャプションの文面は人の入力か `notes.json`)。
- 説明は、最初のオブジェクト (タイトルなら、その次) がテキストならその文章を置き換え、なければ一番上の縦の
  コンテナーのタイトルの次に、高さを固定したテキストのゾーンを足します (一番上が横並びなら縦のコンテナーで包む)。
  キャプションは文章を書き、ウィンドウに `<card type='caption'>` を足して表示をオンにします。
- 統合は、データソースの定義とワークシートの写しから消す方を取り除き、残りの参照 (式・column-instance・
  シェルフ・フィルターなど) の内部名を付け替えます。データ型・役割・表計算の設定が違うもの、同じワークシートで
  両方を使っているもの、内部名がほかのデータソースと重なるものは統合しません。
- 書き込みの要求は Host・JSON の Content-Type・Origin・画面に埋め込んだトークンを確かめます。
- 元に戻すは、適用のあとにワークブックが変わっていないときだけ受け付けます。

### 4.4 Tableau Agent スキル (Agent 版)

```mermaid
flowchart LR
    user[利用者] -- 依頼 --> agent[Tableau Agent]
    agent -- run_ci.cmd check / export / fix-plan / catalog find --> twbdoc[twbdoc CLI]
    twbdoc -- 事実 JSON --> agent
    agent -- 説明・修正案 --> user
    user -- 承認 --> agent
    agent -- Tableau MCP ツール<br>apply-datasource など --> studio[Tableau Studio]
    studio -- 変更 --> live[Live CI] -- 指摘の解消 --> user
```

- スキルは `scripts/run_ci.cmd` (インストール時に生成) を通して twbdoc を呼びます。PC に `python` が無くても、インストール時に見つけた Python (同梱 Python) で動きます。
- twbdoc は事実を JSON で返すだけで、文章と修正案はスキル (Tableau Agent の AI) が書きます。
- ワークブックの変更は、必ず利用者の承認の後に Tableau MCP ツールで行います。既存の計算フィールドの変更は `get-datasource-xml` → 編集 → `validate-calculated-field` → `apply-datasource` です (`author-calc` は新規作成専用)。

## 5. ファイルと書き手

| ファイル | 場所 | 書く人 | twbdoc の扱い |
|---|---|---|---|
| `.twbdoc.json` | ワークブックのフォルダか上のフォルダ | 人 | CI の設定として読む |
| `<名前>.twbdoc/notes.json` | ワークブックの隣 | AI (下書き) / 人 | `notes apply` で結合。人の項目は AI が上書きしない。式のハッシュで古さを判定 |
| `twbdoc-catalog.json` | プロジェクトのフォルダ | AI (下書き・候補) / 人 (認定・廃止) | `catalog apply` で結合。認定・廃止予定は人だけ |
| `<名前>.twbdoc/spec.*`, `findings.json`, `history.jsonl` | ワークブックの隣 | twbdoc | Live CI の出力。`review` が履歴を読む |

出典 (`source`) は `"ai"` か `"human"` です。人がファイルを手で直したら `"human"` にします。

「ワークブックの隣」「ワークブックのフォルダ」は、Studio では `GET /v0/workbook` の `location` を基準にします。
ただし Studio で .twbx を開くと、`location` は展開した一時コピー (`TableauTemp\<数字>\<名前>.twb`) で、
元の .twbx のパスは API から分かりません。`live/location.py` が一時コピーを判定し、その場合は一時フォルダを
使わずに、利用者が `--location` で指定した .twbx を基準にします (指定が無ければ「分からない」として扱い、案内を出す)。

## 6. 意味の台帳と育てるループ

複数のワークブックに同じ指標が別々に作られると、名前や式がずれていきます。
台帳は、合意した定義を 1 か所にまとめ、ワークブックと照らし合わせるためのものです。

```mermaid
flowchart LR
    find[見つける<br>catalog scan<br>同じ式で名前が違う など] --> cand[候補にする<br>AI が下書き<br>catalog apply]
    cand --> agree[合意する<br>人がレビュー]
    agree --> cert[認定する<br>source: human<br>status: certified]
    cert --> use[作るときに使う<br>catalog find<br>Live CI の指摘]
    use --> find
    cert --> verify[数値を突き合わせる<br>catalog verify]
    verify --> promote[セマンティックレイヤーへ昇格<br>catalog export<br>PR でレビュー]
```

- **式の比較**: 表示名で書いた式を正規化 (空白・大文字小文字・コメント・データソース名を無視) し、
  ほかの計算への参照を展開したハッシュと展開しないハッシュの **どちらかが一致すれば同じ** とみなします。
  参照先の名前を変えただけのワークブックでも誤検出しません。
- **ルール**: 認定済みと同じ式で名前が違う / 台帳と同じ名前で式が違う / 廃止予定を使っている /
  下書き・候補と同じ式 (情報)。複数のワークブックをまたいだ照合は `catalog scan` で行います。
- **状態の遷移**: 下書き → 候補 → 認定 → 廃止予定。認定と廃止予定は人だけが付けられ、
  AI (`source: "ai"`) のまま認定にした台帳は読み込み時にエラーにします。
- **昇格できるか**: 計算を行レベル・集計・LOD 表現・表計算に分け (参照先もたどって重いほう)、
  ビューの文脈で値が変わる式 (表計算、INCLUDE / EXCLUDE、パラメーター・ユーザー関数など) は
  候補から外して理由を示します (`promotion.py`)。

## 7. 2 つの版と配布

| | 単体版 (Standalone) | Agent 版 (Agent) |
|---|---|---|
| 生成 AI | 使わない | Tableau Agent の AI を使う (twbdoc 本体は使わない) |
| 含むもの | 本体・generate_doc.bat・live_ci.bat | 単体版 + スキル・install_skill.bat・Studio のパネル |
| 作り方 | `build_distribution.ps1` | `build_distribution.ps1 -Edition Agent` |

- 共通部分 (`app/twbdoc/`) は版で分岐させません。Agent 版だけのファイルは `build_distribution.ps1` の
  `$AgentOnlyPaths` に並べ、単体版の zip から取り除きます (`release.yml` でも確認)。
- `install_skill.bat` はスキルを `My Tableau Repository\Tableau Agent\skills` に、
  パネルを `My Tableau Repository\Packages` に入れます。

## 8. 拡張のしかた

| 足したいもの | 手順 |
|---|---|
| CI ルール | `ci/` にモデルを入力とする関数を足し、`run_checks` から呼ぶ。`RULE_IDS` に ID を足し、twbdoc-ci スキルの修正方法の表に行を足す (テストが確認する) |
| 設計書の章 | `parsers/` に解析、`model.py` に型、`renderers/` に出力。文言は `i18n` に |
| スキルから使うコマンド | `commands.py` にサブコマンドを足し、`skills/twbdoc-ci/scripts/twbdoc_ci.py` の振り分けを足す |
| 台帳の項目 | `catalog.py` の `CatalogEntry`・`parse_catalog`・`entry_to_dict` を同時に変え、`SCHEMA_VERSION` を検討する |
| 画面の色・書体 | 色は直書きせず `theme.py` のトークンを使う (HTML は `var(--mdst-…)` / `var(--twb-…)`、SVG は `color()` でライトの値)。トークンを足すときは `TOKENS` のすべてのテーマに値を書き、文字の色なら `TEXT_COLORS` にも足す (コントラストをテストが確かめる)。Studio のパネル (`ext/index.html`) は値を直接書くので、`theme.py` と同じ値にする (テストが確認する) |

挙動を変えたら `tests/` にテストを足します。CI は ubuntu / windows × Python 3.10 / 3.12 で動きます。

## 9. 制約と既知の限界

- アクセシビリティの検査は、ワークブックに保存された値だけを見ます。既定のパレットの色は保存されないため検査できません。色覚の型ごとの見え方は近似 (Machado ほか 2009) で、説明文や代替テキストの内容は判定しません。
- 画像の代替テキストは、ワークブックの XML のどこに保存されるかが分かっていないため、書き込みません。
  追加したテキストオブジェクトの高さと位置は近似で、Tableau が置き直します。デバイスレイアウトは変えません。
- External Client API にはイベント通知が無いため、Live CI はポーリングです。
- External Client API と Tableau MCP には計算フィールドの削除が無いため、削除は利用者の手作業です。
- 式の比較は文字列の正規化とハッシュによる決定的な照合です。意味の近さ (別の書き方で同じ計算) の判断は Agent に任せます。
- Tableau の計算には表示の文脈 (表計算・LOD 表現・フィルターの順序) に依存するものがあり、すべてを DWH に持っていけるわけではありません。`promotion.py` が式の字面と参照のたどりで判定しますが、フィルターの順序など式に現れない条件は判定できないため、数値の突き合わせで確かめる前提です。
