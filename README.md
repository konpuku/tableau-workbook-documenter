# twb_doc_generator

*[English](README.en.md)*

Tableau ワークブック (.twbx / .twb) を解析し、設計書 (HTML / Markdown) を自動生成するツールです。

- 完全にローカルで動作します。生成 AI・インターネット接続・追加ライブラリは一切不要です (Python 標準ライブラリのみ。
  生成 AI を使うのは、下記の Agent 版で Tableau Agent と連携する部分だけです)
- 企業の Windows 環境を想定し、bat / PowerShell / Python だけで動作します。Python 未導入の PC 向けの同梱配布にも対応しています
- 日本語と英語に対応しています。実行環境の表示言語を自動判定して出力を切り替え、用語は Tableau 公式ヘルプの表記に統一しています

## どちらの版を使うか

配布用 zip は 2 種類あります。設計書・CI チェック・Live CI の本体は共通で、違いは Tableau Agent との連携の有無だけです。

| | 単体版 (`standalone`) | Agent 版 (`agent`) |
| --- | --- | --- |
| 向いている人 | すべての利用者 (Tableau Studio がなくても使える) | Tableau Studio と Tableau Agent を使える人 (必要なものは下記) |
| 生成 AI | 使わない (外部に何も送らない) | Tableau Agent の AI を使う (twbdoc 本体は使わない) |
| 含まれるもの | `generate_doc.bat` (設計書)、`live_ci.bat` (Live CI) | 単体版 + `install_skill.bat` (Tableau Agent のスキル) |
| Live CI | 保存したファイルを監視 (Tableau Studio があれば未保存の編集も) | 同左 + Tableau Studio の横のパネルに表示 |

迷ったら単体版を使ってください。Agent 版では、スキルを使うときにワークブックの中身
(計算式・フィールド名など) が Tableau Agent を通じて Tableau の生成 AI に渡ります。
**社内で Tableau Agent の利用が認められているか確認してから使ってください。**

### Agent 版に必要なもの

Tableau の公式ヘルプ ([Use Tableau Agent for Tableau Studio](https://help.tableau.com/current/pro/desktop/en-us/tableau-studio-agent.htm)) によると、
Tableau Studio の Tableau Agent を使うには次のものが必要です。

- Tableau Desktop 2026.3.1 以降で、Tableau Studio が有効であること
- サインインするサイト: Tableau Cloud (Tableau+・Tableau Cloud+・新規サイトのトライアル)、
  または Tableau Server+ 2026.3 以降。サイトロールは Creator 以上
- サイト管理者が、AI in Tableau の設定で「Tableau Agent in Authoring」(Tableau Studio 用) をオンにしていること
- 初回に Anthropic の EULA に同意すること

生成 AI に渡るデータの扱い ([AI in Tableau のデータの扱い](https://help.tableau.com/current/tableau/en-us/tableau_gai_data.htm)、[AI in Tableau and Trust](https://help.tableau.com/current/tableau/en-us/tableau_gai_einstein_trust.htm)):

- Tableau Agent は、会話、データソースのメタデータ (計算式を含む)、ワークブックの中身、ツールの結果を生成 AI に送ります。
  **スキルが実行した twbdoc の結果 (計算式・フィールド名・指摘) も、ツールの結果として渡ります。**
  twbdoc 自身が外部へ送ることはありません。
- Tableau Cloud では、Einstein Trust Layer が個人情報を伏せ、LLM の提供元はデータを保持せず、学習にも使いません。
- Tableau Server では、Einstein Trust Layer を通らず、組織が接続した LLM に直接送られます。扱いは組織と提供元との契約によります。

## 出力言語

Windows の表示言語から自動判定します (日本語環境なら日本語、それ以外は英語)。
明示的に指定する場合:

```powershell
python -m twbdoc book.twbx --lang en     # 英語で出力
python -m twbdoc book.twbx --lang ja     # 日本語で出力
$env:TWBDOC_LANG = 'en'                  # 環境変数でも指定可 (bat 起動時の画面表示にも反映)
```

## 必要環境

- Windows 10/11
- Python 3.10 以上。**Python 未導入の PC でも、後述の「同梱 Python のセットアップ」を行えば動作します**

## 使い方

### 1. ドラッグ&ドロップ

推奨の方法です。`.twbx` または `.twb` ファイルを **`generate_doc.bat` にドラッグ&ドロップ**します。
入力ファイルと同じフォルダに以下の構成で生成されます (`yyyymmdd` は実行日):

```text
<ファイル名>_Documentation_yyyymmdd\
├── <ファイル名>_Documentation.html    # ブラウザで開ける設計書 (推奨。図・目次ジャンプ・ツールチップ対応)
├── <ファイル名>_Documentation.md      # Markdown 版 (VS Code / GitHub 向け)
└── images\
    ├── <ダッシュボード名>.png          # プレビュー画像 (ワークブック内蔵サムネイル)
    └── layout_<ダッシュボード名>.svg   # レイアウト簡略図 (位置・サイズ比率を再現)
```

HTML 版はダブルクリックでブラウザ表示でき、VS Code などがなくても Mermaid 図・
画像・目次ジャンプ・計算式ツールチップが動きます (mermaid.js 同梱、オフライン完結)。
画像も HTML 内に埋め込み済みのため、HTML ファイル単体で共有できます。

設計書と Live CI の画面は、デザインシステム [modest-ui](https://www.npmjs.com/package/mdst-ui)
(白黒・四角い角・1px の線) で表示します。CSS はツールに同梱しています。画面右上の「テーマ」で
次の 4 つから選べ、選んだものはブラウザが覚えます (Live CI と設計書の画面で共通)。

| テーマ | 見た目 |
|---|---|
| OS に合わせる (既定) | Windows の設定に合わせて、ライトかダーク |
| ライト | 白地に黒 |
| ダーク | 濃い灰色の地に白 |
| デジタル庁 | [デジタル庁デザインシステム](https://design.digital.go.jp/) の配色と角丸 (v0.11 までの見た目) |

書体は BIZ UDPゴシック (Windows に標準で入っています) を優先し、無ければ OS の日本語書体で表示します。
Web フォントは読み込まないため、インターネット接続がなくても同じように表示できます。
レイアウト図は画像のため、テーマに関係なくライトの配色です。印刷するとテーマの選択欄は出ません。

既定のテーマと色は `.twbdoc.json` の `theme` で変えられます (チームの色に合わせるときなど)。

```json
{
  "theme": {
    "default": "light",
    "tokens": { "mdst-radius": "4px" },
    "light": { "twb-color-accent": "#0017c1" },
    "dark": { "twb-color-accent": "#9db7f9" }
  }
}
```

- `default`: 最初に表示するテーマ (`auto` / `light` / `dark` / `dads`)。利用者が画面で選んだものが優先です。
- `tokens`: すべてのテーマに効く上書き。`light` / `dark` / `dads`: そのテーマだけの上書き。
- 使えるトークン: `mdst-color-fg` (文字)、`mdst-color-bg` (背景)、`mdst-color-border` (枠線)、
  `mdst-color-muted` (補足の文字)、`mdst-color-subtle` (淡い面)、`mdst-color-focus`、
  `mdst-color-danger` / `-warning` / `-success` / `-info` (重要度)、`twb-color-accent` (選択中・主ボタン)、
  `twb-color-new` (新規)、`twb-color-link` / `twb-color-link-visited`、`mdst-radius` (角丸)、
  `mdst-font-sans` / `mdst-font-mono` (書体)。値は色・長さ・書体名だけです。
- 文字の色を変えるときは、背景とのコントラスト比 4.5:1 以上を保ってください。

プレビュー画像はワークブック保存時に Tableau が埋め込むサムネイル (約 192px) です。
サムネイルを持たないワークブック (保存時の設定による) では PNG なしで生成されます。
レイアウト簡略図はどのワークブックでも twb の定義から生成されます。

### 2. ダブルクリックで一括処理

`generate_doc.bat` をダブルクリックすると、このフォルダと親フォルダにある
`.twbx` / `.twb` を全て処理します。

### 3. コマンドライン

```powershell
cd twb_doc_generator\app
python -m twbdoc "C:\path\to\ワークブック.twbx"
python -m twbdoc book1.twbx book2.twb --output C:\docs  # 複数指定・出力先指定
```

終了コード: `0` = 成功 / `1` = 解析エラー / `2` = 入力エラー / `3` = Python 未検出 (bat/ps1) /
`4` = 同梱 Python の標準ライブラリを読み込めない (bat/ps1。下記「ファイル暗号化ソフトを使っている環境で」を参照)

## 同梱 Python で Python 未導入の PC に配布する

### 方法 1: ビルド済み zip をダウンロード

最も簡単な方法です。[Releases](https://github.com/konpuku/tableau-workbook-documenter/releases) から
Python 同梱版の zip をダウンロードし、展開して配布するだけです。
利用者側でのインストール・ダウンロード・管理者権限は一切不要です。
zip には設計書生成 (`generate_doc.bat`) と Live CI (`live_ci.bat`) が入っています。
Agent 版には、Tableau Agent スキルのインストーラー (`install_skill.bat`) も入っています
(版の違いは「どちらの版を使うか」を参照)。

| アセット | 内容 | サイズ目安 |
| --- | --- | --- |
| `...-standalone-with-python-win64.zip` | 単体版。Python のみ同梱 | 約 12MB |
| `...-standalone-with-python-hyperapi-win64.zip` | 単体版。Python + tableauhyperapi 同梱 (.hyper のサンプル値取得対応) | 約 83MB |
| `...-agent-with-python-win64.zip` | Agent 版。Python のみ同梱 | 約 12MB |
| `...-agent-with-python-hyperapi-win64.zip` | Agent 版。Python + tableauhyperapi 同梱 | 約 83MB |

### 方法 2: 管理者がセットアップして配布

ネットワークに接続できる PC で 1 回だけ以下を実行すると、
インストール不要の Python (python.org の embeddable 版) が `app\python` に配置されます。

```powershell
cd twb_doc_generator\app
.\setup_python.ps1                  # Python 本体のみ
.\setup_python.ps1 -WithHyperApi    # + .hyper のサンプル値取得対応 (約 +225MB)
```

セットアップ後は **ツールのフォルダごとコピーして配布**するだけです。
配布用の zip を自分で作る場合は `.\build_distribution.ps1 [-Edition Standalone|Agent] [-WithHyperApi]`
を実行すると `dist\` に配布用 zip が生成されます (`-Edition` の既定は単体版)。

いずれの方法も再配布は合法です (Python は PSF License、tableauhyperapi は Apache-2.0)。

### ファイル暗号化ソフトを使っている環境で

社内の情報漏洩対策ソフト (ファイル暗号化・DRM) が `.zip` や `.txt` を暗号化する設定になっていると、
同梱 Python が起動できなくなることがあります
(`Fatal Python error: Failed to import encodings module`)。

本ツールでは対策として、同梱 Python から**暗号化対象になりやすい拡張子を排除**しています。

- 標準ライブラリは `pythonXXX.zip` ではなく `python\Lib\` フォルダへ展開して同梱
- ライセンス等の `.txt` は `.dat` にリネーム (中身はテキストのまま。メモ帳等で読めます)

それでも起動できない場合 (終了コード `4`)、`.pyc` や `.dll` まで暗号化対象になっている可能性があります。
**IT 管理者に、ツールのフォルダを暗号化・DRM の対象外にするようご相談ください。**

## Live CI: Tableau Studio の編集をリアルタイムに検査する

Tableau Desktop 2026.3.1 以降の **Tableau Studio** で開いているワークブックを、
**保存しなくても** 数秒ごとに読み取り、設計書と CI チェック結果を自動更新します。
人が編集しても、Tableau Agent (Studio 内のエージェント) が編集しても同じように追従します。

### 準備

1. Tableau Desktop 2026.3.1 以降で、Tableau Studio が使えること
2. Tableau Desktop で **ヘルプ > 設定とパフォーマンス > External Client API Access** をオンにして再起動
3. Python 3.10 以上 (または同梱 Python)

### 監視を始める

`live_ci.bat` をダブルクリックすると、ブラウザでダッシュボード (http://127.0.0.1:8765/) が開きます。

- Tableau Studio に接続できれば、開いているワークブックを監視します (保存前の編集も反映)。
- 接続できない場合 (Tableau Studio が使えない、External Client API が無効など) は、
  ファイル選択ダイアログで選んだ保存済みワークブックを監視します。保存するたびに結果が更新されます。
- `live_ci.bat` に .twbx / .twb をドラッグ&ドロップすると、そのファイルを監視します。
- 接続できるかどうかは `python -m twbdoc studio-status` で確認できます (接続できれば終了コード 0、できなければ 6)。

- **監視**: 上の帯に重要度ごとの件数、直前の変更での新規 / 解消、件数の推移。その下に、検出 (種類ごとに 1 行、
  対象はチップ。チップを押すと内容・ヒント・ボタン) と変更履歴 (変更ごとに 1 行) を上下に並べます
- **依存関係**: 計算フィールドかパラメーターを選ぶと、参照しているフィールド・パラメーター、それを使う計算フィールドと
  ワークシートを図で表示し、計算式も出します。図のフィールドをクリックすると図はそのままで情報だけを切り替え、
  ダブルクリック (または情報欄の「中心にする」) でそのフィールドを中心にします。「全体」でワークブック全体を表示。
  指摘の「依存関係で見る」からも開けます
- **設計書**: 最新の設計書 HTML
- **編集**: 計算フィールドをその場で直す (Tableau Studio に接続しているときだけ。下記)

各指摘の「依頼文をコピー」で、Tableau Agent に貼り付けて直してもらうための依頼文をコピーできます。
幅が 600px 未満のとき (下記のパネルや狭いブラウザ) は、検出と変更履歴を縦に積み、依存関係のフィールドの一覧を
プルダウンにし、設計書はブラウザで開くリンクにします。依存関係の図は、横に収まらなければ上から下に並べ、
情報欄を画面の下に固定します。

**Agent 版: Tableau Studio の横のパネルに表示する** — `install_skill.bat` が、
ライブ画面を表示するワークスペース拡張機能を `ドキュメント\My Tableau Repository\Packages` に登録します。
Tableau Studio の **[拡張機能]** メニューの「twbdoc Live CI」でパネルを開き、`live_ci.bat` を起動すると表示されます
(ポート 8765 の場合。止めている間は起動方法を案内します)。パネルでも **編集** タブを使えます。

### 編集: 計算フィールドと説明をその場で直す

**編集** タブ (または「重複した計算式」「コメントのない長い計算式」「ダッシュボードの説明がない」
「キャプションがない」などの指摘の「編集で直す」) から、Tableau Studio で開いているワークブックを直せます。

- **重複した計算フィールドの統合**: 同じデータソースの中で式が同じ計算フィールドを 1 つにまとめます。
  残す方を選ぶと (初期値は台帳で認定済みの名前、なければ使われている数が多い方)、もう一方を使っている
  ワークシートと計算式を残す方に付け替え、もう一方を削除します。データ型・役割・表計算の設定が違うもの、
  同じワークシートで両方を使っているものは統合しません (Tableau の画面で片方に置き換えてから統合してください)。
- **式の解説コメント**: 計算式の先頭に `//` のコメントで解説を書きます (今の先頭のコメントは置き換えます)。
  文面は入力します。`notes.json` に説明 (人が書いたもの、または twbdoc-explain の下書きを承認したもの) があれば初期値にします。
  twbdoc 自身が文章を作ることはありません。
- **説明とキャプション (アクセシビリティ)**: ダッシュボードの説明と、ワークシートのキャプションを書きます。
  スクリーンリーダーの利用者は、これでビューの内容と使い方を知ります。
  `notes.json` の文章 (twbdoc-a11y スキルの下書きを承認したものなど) を初期値にします。
  - ダッシュボードの説明: 最初のオブジェクト (タイトルなら、その次) がテキストなら、その文章を置き換えます。
    なければ、一番上 (タイトルの次) に高さを固定したテキストオブジェクトを足し、ほかのオブジェクトは少し下に詰まります。
    スマホ用などのデバイスレイアウトは変えません。
  - キャプション: 文章を書き、[ワークシート] > [キャプションを表示] もオンにします。

書き込みは次の手順で行います。

1. **プレビュー**: 変更前と変更後の式、付け替えるワークシートと計算フィールドを表示します。この時点では書き込みません。
2. **適用**: 押したときだけ書き込みます。直前にワークブックを取り直し、プレビューのあとに変わっていれば止めます。
   Tableau の検査 (`document:validate`) でエラーがあれば書き込みません。ワークブックは保存しません。
3. **元に戻す**: 適用の直後なら、画面の「元に戻す」(Tableau の [編集] > [元に戻す] と同じ) で戻せます。

保存済みファイルの監視 (Tableau Studio に接続していないとき) では編集できません。
書き込みの要求は、画面に埋め込んだトークンと同じオリジンを確かめ、ほかのサイトからは受け付けません。

ワークブックの隣の `<名前>.twbdoc/` に `spec.md` / `spec.html` / `findings.json` / `history.jsonl`
を書き出します (未保存のワークブックはカレントフォルダの `twbdoc_live/`)。
`spec.md` をワークブックと一緒に Git 管理すると、変更が差分として残ります。

```bash
cd app
python -m twbdoc watch                  # Studio で開いているワークブックを監視
python -m twbdoc watch book.twbx        # 保存済みファイルを監視 (Studio なし)
python -m twbdoc watch --location book.twbx   # Studio で開いている .twbx を監視 (下記)
python -m twbdoc watch --open --port 8765 --doc-interval 5 --out ./ci
```

#### Tableau Studio で .twbx を開いているとき (`--location`)

Tableau Studio で **.twbx** を開くと、Studio (External Client API) はワークブックの場所として
展開した一時コピー (`...\AppData\Local\Temp\TableauTemp\<数字>\<名前>.twb`) しか返さず、
開いた .twbx のパスは分かりません。一時フォルダは Tableau を閉じると消えるため、twbdoc はそこに書きません。
ワークブックの隣のファイル (`notes.json`・`history.jsonl`・Live CI の出力) と、ワークブックのフォルダから探す
設定 (`.twbdoc.json`)・台帳 (`twbdoc-catalog.json`) を使うには、開いた .twbx のパスを `--location` で指定してください。

```bash
live_ci.bat --location "C:\work\Superstore.twbx"                      # Live CI
python -m twbdoc notes status --studio --location "C:\work\Superstore.twbx"
python -m twbdoc review --studio --location "C:\work\Superstore.twbx"   # 保存済みの .twbx と比べる
```

- 指定が無いとき、`notes status` / `notes apply` はエラーで止まります (`--notes` で notes.json を直接指定しても構いません)。
  `catalog apply` も台帳を作りません。
- `review` / `fix-plan` / `catalog find` などは続けますが、比較の基準と履歴を使わず、設定と台帳はカレントフォルダから探します。
- Live CI は説明 (notes.json) を読まず、出力はカレントフォルダの `twbdoc_live/` に書き、画面とコンソールに案内を出します。
- カレントフォルダや「マイ Tableau リポジトリ」の `Workbooks` に同じ名前の .twbx があれば、案内に候補として表示します
  (自動では使いません)。`.twb` を開いたときと、ファイルを直接指定したとき (`watch book.twbx` など) は指定不要です。
- `export --studio` と `studio-status` の JSON の `temporary_copy` は、場所が一時コピーかどうかを示します。

Tableau は変更イベントを提供しないため、`GET /v0/workbook` を 2 秒ごと、
ワークブック全体の XML (`GET /v0/workbook/document`) を構成変化時と最大 5 秒ごとに取得します。
通信は 127.0.0.1 のみです。ワークブックを変更するのは、下記の **編集** で人が「適用」を押したときだけです。

### CI チェック (check)

```bash
python -m twbdoc check book.twbx                         # テキスト表示
python -m twbdoc check book.twbx --format json -o r.json # JSON (機械可読)
python -m twbdoc check --studio --format md              # 編集中のワークブックを検査
python -m twbdoc check *.twbx --fail-on warning          # 警告以上で終了コード 5
```

終了コード: 0 = 合格 / 1 = 解析エラー / 2 = 入力エラー / 5 = `--fail-on` 以上の検出あり /
6 = Tableau Studio に接続できない。GitHub Actions などの CI にもそのまま組み込めます。

| ルール | 重要度 | 内容 |
|---|---|---|
| `invalid-field` | エラー | シェルフ上の無効なフィールド (Studio の診断 API、`--studio` / watch のみ) |
| `broken-reference` | 警告 | 計算式がワークブック内に存在しないフィールドを参照 |
| `unused-calc` / `unused-parameter` | 警告 | どこからも参照されない計算フィールド / パラメーター |
| `duplicate-formula` | 警告 | 同一の計算式 |
| `extract-row-limit` | 警告 | 抽出に行数制限 |
| `orphan-worksheet` / `unused-datasource` | 情報 | ダッシュボード未配置のシート / 未使用データソース |
| `deep-dependency` / `comment-coverage` | 情報 | 深い依存チェーン / コメント記載率 |
| `default-sheet-name` | 情報 | 「シート 1」など既定名のまま |
| `placeholder-calc-name` | 情報 | 「(コピー)」「計算1」など仮の名前の計算フィールド |
| `uncommented-complex-calc` | 情報 | コメントのない長い計算式 |
| `inconsistent-font-size` | 情報 (基準を決めた場合は警告) | シートのタイトル・ツールヒント・軸タイトル等で、ワークブックの多数派 (または基準) と違うフォントサイズ |
| `inconsistent-font-family` | 情報 (許可リストを決めた場合は警告) | フォント名の大文字・小文字の表記ゆれ、使っているフォントの種類が多すぎる、許可リストにないフォント |
| `naming-convention` | 警告 | チームで決めた命名規則 (`naming`) に合わない名前 |
| `naming-kind-mismatch` | 警告 | 名前が別の種類の規則に合っている (`lod_` なのに式が LOD でない等)。式を変えたときに名前が追従していない |
| `naming-whitespace` | 情報 | 名前の前後の空白・連続した空白・全角スペース (設定不要) |
| `magic-number` | 情報 (同じ数値が複数の計算式にあれば警告) | 比較 (`>` / `=` など) に直書きされた数値。パラメーターか名前の付いた計算フィールドにする |
| `a11y-text-contrast` | 警告 (ツールヒントは情報) | 文字の色と背景のコントラスト比が WCAG 2.2 AA の基準 (4.5:1、大きな文字は 3:1) 未満 |
| `a11y-color-vision` | 警告 | 色の割り当てに、1 型・2 型・3 型の色覚で見分けにくい組がある (赤と緑の連続パレットを含む) |
| `a11y-color-only` | 情報 | 色だけで値を区別している (同じフィールドが形状・ラベル・行や列にない) |
| `a11y-too-many-colors` | 警告 | 1 つのビューの色が多すぎる (既定 10 色を超える) |
| `a11y-small-font` | 警告 | 小さすぎる文字 (既定 9pt 未満) |
| `a11y-filter-control` | 情報 | スライダー・入力欄など、WCAG に適合しないフィルター・パラメーターの表示形式 |
| `a11y-hover-action` | 警告 | マウスを乗せたときだけ動くアクション (キーボード・スクリーンリーダーで使えない) |
| `a11y-reading-order` | 情報 | ダッシュボードの最初のオブジェクトがタイトルでも説明のテキストでもない |
| `a11y-dashboard-description` | 情報 | ダッシュボードに説明のテキストオブジェクトがない |
| `a11y-all-caps-title` | 情報 | すべて大文字のタイトル |
| `a11y-sheet-caption` | 情報 | ダッシュボードに置いたワークシートに、キャプションがない |

ワークブックと同じフォルダ (または親フォルダ) の `.twbdoc.json` でルールを調整できます。

```json
{
  "rules": { "orphan-worksheet": "off", "default-sheet-name": "warning" },
  "ignore": ["unused-calc:3f2a9c1b0d", { "rule": "unused-calc", "target": "検証用フラグ" }],
  "fail_on": "warning",
  "style": {
    "font_families": ["Tableau Book", "Meiryo UI"],
    "font_sizes": { "worksheet-title": 14, "tooltip": 10, "format:axis-title": 9 },
    "max_font_families": 3
  }
}
```

`style` はフォントの基準です。決めていなければ、ワークブック内の多数派を基準にばらつきを指摘します。

- `font_families`: 使ってよいフォント。太さ違い (Tableau Book / Tableau Medium 等) も 1 つずつ書きます。
- `font_sizes`: 役割ごとのサイズ (pt)。役割は `worksheet-title` (シートのタイトル)、`dashboard-title`、
  `tooltip`、`caption`、`format:worksheet` / `format:title` / `format:axis-title` / `format:header` /
  `format:legend-title` / `format:tooltip` / `format:field-labels` / `format:quick-filter-title` (書式設定)。
- `max_font_families`: 許可リストが無いときに許すフォントの種類 (既定 3、太さ違いは同じ種類として数える)。

タイトルは見出し (1 行目) のサイズで、ツールヒント等は最も多くの文字に使われているサイズで比べるため、
副題や強調のためにサイズを変えた部分は指摘しません。ダッシュボードのテキストやマークのラベルは
意図してサイズを変えることが多いため、`font_sizes` で基準を決めない限り対象外です。

#### 命名規則 (`naming`)

種類ごとに正規表現と説明を書きます。説明はそのまま指摘のメッセージに使われます。
種類は `calc` (計算フィールド)、`lod-calc` (LOD 計算)、`table-calc` (表計算)、
`boolean-calc` (ブール型の計算フィールド)、`parameter`、`worksheet`、`dashboard` です。
LOD 計算・表計算・ブール型は、規則を書かなければ `calc` の規則で検査します。
計算フィールドとパラメーターは表示名で検査します。名前を変えても式は内部名で参照しているため、参照は壊れません。

ひな形 1: よく使われる接頭辞 (`c_` / `lod_` / `tc_` / `p_`) をまとめて有効にする

```json
{ "naming": { "preset": "prefix" } }
```

ひな形 2: 並び順を番号で決め、真偽値は `is_` で始める (個別に書いた規則はひな形より優先)

```json
{
  "naming": {
    "calc": { "pattern": "^\\d{2}_", "description": "計算フィールドは 2 桁の番号 + _ で始める (例: 01_売上)" },
    "boolean-calc": { "pattern": "^\\d{2}_is_", "description": "真偽値は 01_is_ のように番号 + is_ で始める" },
    "parameter": { "pattern": "^p_", "description": "パラメーターは p_ で始める" },
    "worksheet": { "pattern": "^(?!Sheet|シート)", "description": "シート名は内容がわかる名前にする" }
  }
}
```

名前が規則に合わず、**別の種類の規則に合っている**場合は `naming-kind-mismatch` になります。
例えば `lod_` で始まるのに式が LOD でない、`c_` で始まるのに LOD 式になっている、などです。
種類を名前に入れる規則は、式を変えたときに名前とずれやすいため、このずれを見つけます。

なお、計算フィールドの名前は Viz の見出し・ツールヒント・凡例にそのまま表示されます。
接頭辞を付ける場合は、閲覧者向けの表示に別名やツールヒントの書き換えが必要になる点に注意してください。

#### 直書きの数値 (`magic_numbers`)

`IF [利益率] > 0.1 THEN ...` のように、比較に直書きされた数値を計算フィールドごとに 1 件で指摘します。
同じ数値が 2 つ以上の計算式に出てくる場合は、変更漏れの恐れがあるため警告になります。
年 (`DATEPART('year', [日付]) = 2024` など) には、相対日付やパラメーターへの書き換えも提案します。

しきい値ではない数値は対象外です: `0` / `1` / `-1` / `100`、関数の引数 (`SPLIT` の何番目、
`LEFT` の文字数、`ROUND` の桁数、`DATEADD` の量など)、掛け算・割り算 (丸めや単位換算)、
表計算の位置 (`INDEX()` / `SIZE()` / `FIRST()` / `LAST()`) との比較、パラメーターとの比較
(`[Parameters].[選択] = 2` のようなリストの選択肢の番号)、文字列・コメントの中の数字。
ほかに指摘しない数値は `allow` に書きます。

```json
{ "magic_numbers": { "allow": [0.5, 12] } }
```

#### アクセシビリティ (`accessibility`)

`a11y-*` のルールは、WCAG 2.2 AA (JIS X 8341-3 と同等) と Tableau 公式ヘルプのアクセシビリティの推奨に
沿って、色・文字・ダッシュボードの構成を機械的に検査します。説明文や代替テキストの内容は判定しません。
しきい値は `accessibility` で変えられます (書かなければ下の値)。

```json
{
  "accessibility": {
    "min_font_size": 9,
    "max_colors": 10,
    "text_contrast": 4.5,
    "large_text_contrast": 3,
    "min_color_difference": 10
  }
}
```

- `min_font_size`: これより小さい文字を指摘します (pt)。Tableau の案内に最小値はないため、既定は 9pt です。
- `max_colors`: 1 つのビューで使ってよい色の数。
- `text_contrast` / `large_text_contrast`: 文字のコントラスト比の基準。大きな文字は 18pt 以上、または太字で 14pt 以上です。
- `min_color_difference`: 2 色を見分けられるとみなす色差 (ΔE00)。色覚の型ごとの見え方は
  Machado ほか (2009) の近似で計算します。

色の割り当て (パレット) は、色を割り当てたり選び直したりしたときだけワークブックに保存されます。
既定のパレットのままの色は検査できません。個別のルールを止めるときは `rules` に `"off"` を書きます。

### ワークブックの構造を JSON で出力する (export)

```bash
python -m twbdoc export book.twbx -o book.json   # 保存済みのワークブック
python -m twbdoc export --studio                 # 編集中のワークブック (標準出力)
```

ほかのツールや Tableau Agent が読むための、機械向けの構造情報です。データソースとフィールド、
計算フィールド (表示名に解決した式と内部名の式の両方)、依存関係 (直接の参照と、たどった先すべて)、
参照元、シートでの使用箇所、パラメーター、フィルター、ダッシュボード、アクションを含みます。
形は `schema_version` (現在 1) で管理し、変えるときは番号を上げます。
生成 AI は使わず、単体版でも使えます。

### Tableau Agent スキル (検出 → 修正提案 → 承認後に修正) — Agent 版のみ

`install_skill.bat` をダブルクリックすると、
`ドキュメント\My Tableau Repository\Tableau Agent\skills` に 4 つのスキル
(**twbdoc-ci**: CI チェック、**twbdoc-explain**: 説明文の作成、**twbdoc-review**: 公開前レビュー、
**twbdoc-a11y**: アクセシビリティ) が入ります。
その後、Tableau Agent のチャットで `/reload-skills` を実行します。
スキルはインストール時に見つけた Python (同梱 Python を優先) で動くため、
Python 未導入の PC でも配布用 zip のまま使えます。「CI チェックして」と頼むと、
エージェントが検出を説明し、修正案 (シート名の変更、計算式へのコメント追加、参照の修正など) を示し、
**承認したものだけ** Tableau MCP のツールで適用して再チェックします。
計算フィールドの削除は API が無いため、手順の案内にとどめます。
コメントのない計算式・命名規則に合わない名前・同じ直書きの数値は、**まとめて提案し、1 回の承認で直します**
(データソースごとに 1 回の書き戻し)。直したあとに再チェックし、指摘が消えたことを確かめます。
「この項目はどこで使われている?」「この計算式は何に依存している?」といった質問には、
`export` の JSON を読んで答えます。

「ダッシュボードと計算式の説明を書いて」と頼むと、**twbdoc-explain** スキルが、
ワークブックとダッシュボードの目的・読み方、計算フィールドの意味、用語集の下書きを作って見せ、
**承認したものだけ**を下記の `notes.json` に保存します。

「アクセシビリティを直して」「キャプションを書いて」と頼むと、**twbdoc-a11y** スキルが、
`a11y-*` の指摘を説明し、ダッシュボードの説明 (目的・見方・フィルターと凡例の使い方・キーボードでの操作) と
ワークシートのキャプションの下書きを作って見せ、**承認したものだけ**を `notes.json` に保存します。
ワークブックへの書き込みは、Live CI の **編集** タブで、プレビューを見てから利用者が「適用」します。
画像の代替テキストは、XML の保存場所が分かっていないため対象外です。

「公開前にレビューして」と頼むと、**twbdoc-review** スキルが、保存済みのファイル (または指定した版) との差分、
直った問題・残っている問題、Live CI の変更履歴から、変更の要約・公開前のチェック項目・
Git のコミットメッセージを書きます。ワークブックは変更しません。

### 公開前レビューとまとめて直す計画 (review / fix-plan)

```bash
python -m twbdoc review --studio                       # 保存済みのファイルとの差分 (JSON)
python -m twbdoc review new.twbx --base old.twbx       # 2 つの版の差分
python -m twbdoc fix-plan --studio                     # まとめて直せる指摘 (JSON)
```

`review` は構造の差分、指摘の新規・解消・残り、Live CI の履歴 (`<名前>.twbdoc\history.jsonl`) を返します。
`fix-plan` は、コメントのない計算式・命名・直書きの数値 (値ごと) を、直す単位にまとめて
内部名・データソース・式と一緒に返します。どちらも事実だけを出し、文章や修正案は書きません
(書くのは Agent 版のスキル)。

### 説明文の取り込み (notes.json)

設計書を作るとき、ワークブックの隣に `<名前>.twbdoc\notes.json` があれば、
その説明文を設計書に載せます (ワークブックの目的と用語集は 1 章、ダッシュボードの目的・読み方は 3 章、
計算フィールドの説明は 8 章)。ファイルがなければ、設計書は今までと同じです。

- AI が書いた説明には「AI による説明」と、内容の確認を促す一文を付けます。
- 各項目の `source` は `"ai"` か `"human"` です。`notes.json` を手で直したら `"human"` に変えてください。
  `"human"` の項目は、スキルが下書きで上書きしません。
- ダッシュボードの `description` (ダッシュボードに置く説明) と、`worksheets` の `caption` (キャプション) は、
  Live CI の編集タブでワークブックに書き込む文章です (アクセシビリティ)。
- 計算フィールドの説明には、書いたときの計算式のハッシュを保存します。
  その後に式が変わると「説明が古い可能性があります」と表示します (コメントや空白だけの変更は対象外)。

```bash
python -m twbdoc notes status book.twbx                      # 説明の有無・古さ (JSON)
python -m twbdoc notes apply book.twbx --draft draft.json    # 下書きを結合して保存
python -m twbdoc notes apply book.twbx --draft draft.json --source human  # 自分で書いた説明
```

`notes apply` は計算式のハッシュを付け、`"human"` の項目を守って結合します
(`--dry-run` で保存せずに結果だけ確認)。twbdoc 本体は生成 AI を使いません。
`--studio` で Tableau Studio の .twbx を使うときは、開いた .twbx のパスを `--location` で指定します
([上記](#tableau-studio-で-twbx-を開いているとき---location))。

### 意味の台帳 (twbdoc-catalog.json) とワークブック横断の照合

複数のワークブックで同じ指標を作っていると、「同じ式なのに名前が違う」「同じ名前なのに式が違う」
といった意味のずれが起きます。プロジェクトのフォルダに **意味の台帳** `twbdoc-catalog.json` を置くと、
合意した指標・ディメンション・用語の定義を 1 か所にまとめ、ワークブックと照らし合わせられます。

```json
{
  "schema_version": 1,
  "entries": [
    {
      "id": "profit_ratio",
      "name": "利益率",
      "kind": "metric",
      "definition": "売上に対する利益の割合",
      "formula": "SUM([利益]) / SUM([売上])",
      "synonyms": ["粗利率"],
      "owner": "営業企画",
      "status": "certified",
      "source": "human"
    }
  ]
}
```

- `kind` は `metric` (指標) / `dimension` (ディメンション) / `term` (用語)。
- `status` は `draft` (下書き) / `candidate` (候補) / `certified` (認定) / `deprecated` (廃止予定)。
  廃止予定には後継の `replaced_by` (id) を書けます。
- `source` は `"ai"` か `"human"`。**認定と廃止予定にできるのは人だけ** です
  (`source: "ai"` のまま `certified` にするとエラー)。
- `formula` は表示名で書いた式です。空白・大文字小文字・コメント・データソース名の違いは無視して比べ、
  ほかの計算への参照は中身の式に展開して比べます (参照先の名前を変えても一致します)。

`check`・`review`・`fix-plan`・Live CI は、ワークブック (Studio で未保存のときと、.twbx を開いていて
`--location` が無いときはカレントフォルダ) から
親フォルダへ遡って台帳を探し (`--catalog` で指定も可)、見つかれば次のルールを加えます。
Live CI は台帳を書き換えると検査し直します。

| ルール | 内容 |
|---|---|
| `catalog-not-using-certified` | 認定済みの指標と同じ式なのに、名前が違う |
| `catalog-definition-conflict` | 台帳の項目と同じ名前なのに、式が違う (認定済みなら警告、それ以外は情報) |
| `catalog-deprecated` | 台帳で廃止予定の指標を使っている |
| `catalog-matches-candidate` | 台帳の下書き・候補と同じ式なのに、名前が違う (情報。名前をそろえて認定を依頼) |

Live CI の見出しには、使っている台帳の件数 (認定済みの件数) を表示します。
台帳のルールの「依頼文をコピー」は、台帳に合わせて直す (台帳そのものは変えない) 依頼文になります。

```bash
python -m twbdoc catalog find 利益率                      # 名前・同義語・説明で台帳を探す (JSON)
python -m twbdoc catalog find --formula "SUM([利益]) / SUM([売上])"  # 式で探す
python -m twbdoc catalog scan <フォルダ>                 # フォルダ配下のワークブックを横断して照合
python -m twbdoc catalog scan <フォルダ> --format json --fail-on warning
python -m twbdoc catalog apply --draft draft.json        # 下書きを台帳に結合 (AI の下書き)
python -m twbdoc catalog apply --draft draft.json --source human  # 人が書いた・認定する
python -m twbdoc catalog apply --from-notes book.twbdoc\notes.json  # notes.json の用語集を取り込む
python -m twbdoc catalog status                          # 状態ごとの件数 (JSON)
python -m twbdoc catalog verify gross_margin --tableau-value 0.231 --target-value 0.231 \
    --condition "2026 年 11 月・全地域" --target "dbt: gross_margin"   # 数値の突き合わせを記録
python -m twbdoc catalog export --model orders --time-dimension order_date -o metrics.yml  # dbt へ書き出し
```

**Agent 版**: twbdoc-ci スキルは、新しい計算フィールドを書く前に `catalog find` で台帳を探し、
認定済みの定義があればそれを使います。無ければ通常どおり書き、承認を得てから台帳に「候補」として登録します
(スキルからは認定・廃止予定にできません)。`catalog find` / `apply` / `status` に `--studio` を付けると、
Tableau Studio で開いているワークブックの保存先から台帳を探します (.twbx は `--location` でパスを指定)。

`catalog scan` は台帳のルールに加えて、ワークブックをまたいで「同じ式で名前が違う」
(`catalog-same-formula`) と「同じ名前で式が違う」(`catalog-same-name`) を探し、
2 冊以上で使われていて台帳にまだ無い式を **台帳の候補** として一覧にします。
候補には計算の分類 (`level`: 行レベル `row`・集計 `aggregate`・LOD 表現 `lod`・表計算 `table_calc`)
を付け、ビューの文脈で値が変わる式 (表計算、INCLUDE / EXCLUDE の LOD 表現、パラメーター・
ユーザー関数・分析の拡張機能・RAWSQL を使う式、それらを参照する式) は、DWH などの
セマンティックレイヤーに移しても同じ値にならないため **昇格できない式** (`not_promotable`) として
理由とともに分けて示します。同じ判定は `export` の各計算フィールドの `promotion` にも載ります。

**セマンティックレイヤーへの昇格**: 認定の前に、台帳の指標と置き換え先 (DWH の指標など) で
同じ条件の数値を比べ、`catalog verify` で台帳に記録します (一致しなければ終了コード 5。記録は残ります)。
`catalog export` は認定済みの指標を dbt Semantic Layer (MetricFlow) の YAML
(`semantic_models` と `metrics`) に書き出します。変換するのは `SUM([売上])` のような単純な集計と、
`SUM([利益]) / SUM([売上])` のような集計同士の割り算 (ratio) だけで、それ以外の式は理由を示して
書き出しません。`--columns` で Tableau のフィールド名と列名の対応表 (JSON ファイルのパス、または `{"売上": "sales_amount"}` のような JSON そのもの) を渡し、
`--require-verified` で数値が一致した指標だけに絞れます。書き出した YAML は PR でレビューする雛形で、
twbdoc は DWH に書き込みません。
`catalog apply` は `"human"` の項目を AI の下書きで上書きせず、AI の下書きの `certified` / `deprecated`、
既存の項目と同じ名前 (同義語を含む) の新しい項目は取り込みません (`--dry-run` で保存せずに確認)。

## 出力される設計書の内容

| 章 | 内容 |
| --- | --- |
| 目次 | 章・節へのリンク付き目次 (GitHub / VS Code のプレビューでジャンプ可能) |
| 相談・引き継ぎ用のまとめ | 先頭に置く、章番号なしの短いまとめ (下記参照) |
| 1. ワークブック概要 | バージョン・作成ビルド・各要素の個数 |
| 2. データソースと前処理 | 接続一覧 (ファイル/サーバー)、データモデル図 (Mermaid 統合図 1 枚: 枠=論理テーブル、点線=リレーションシップ、実線=結合、内枠=ユニオン、キー項目を型付き表示)、リレーションシップ・結合・ユニオンの条件テーブル、フィールド設定の変更 (名前変更・型変更・非表示・地理的役割)、データソースフィルター・抽出フィルター、ライブ/抽出の別。リレーションシップ・結合の定義が残っていないワークブック (抽出専用など) ではテーブル+列一覧の構成図を表示 |
| 3. ダッシュボード構成 | プレビュー画像 (ワークブック内蔵サムネイル)、サイズ、レイアウト構成 (インデント付きリスト + レイアウト簡略図 SVG)。固定サイズのダッシュボードは Tableau の「位置/サイズ」パネルと同じピクセル表記 |
| 4. ダッシュボードアクション | ハイライト / フィルター / URL / セット / パラメーターの各アクション。実行タイミング・ソース (除外シート含む)・ターゲット・対象フィールド |
| 5. ワークシート一覧 | タイトル・使用データソース・使用計算フィールド・使用パラメーター・配置先ダッシュボード |
| 6. フィルター | 共通フィルター (コンテキスト) とワークシートごとのフィルター。対象フィールドと適用内容 (「A、B のみ保持」「X 〜 Y の範囲のみ保持」「C を除外」など) |
| 7. パラメーター | データ型・現在値・許容値 (範囲 / リスト / 自由入力) |
| 8. 計算フィールド | リネージュ (依存関係の Mermaid 図 + 各フィールド詳細へのリンク)、データ型・ロール・GUI コメント・式内コメント (`//`, `/* */`)・参照フィールド・利用先ワークシート・数式 (内部 ID は表示名に自動置換)。未使用フィールドには ⚠ を表示 |
| 9. 表計算設定 | ピルごとの設定 (シート別: 対象ピル・集計・表計算の種類・次を使用して計算) とフィールド既定の設定。「特定のディメンション」は計算順序付きで表示 |
| 10. 別名 | フィールドごとの「元の値 → 別名」対応表 |
| 11. 書式設定 | フォント名・サイズ・色などの GUI 設定 (ワークブック / ワークシート / ダッシュボード別) |
| 12. 健康診断 | 保守リスクの機械チェック: 未使用の計算フィールド/パラメーター、重複した計算式、抽出の行数制限 (⚠ 警告)、ダッシュボード未配置シート、未使用データソース、深い依存チェーン、コメント記載率 (ℹ 情報)。警告数は 1 章の概要にも表示 |
| 13. アクセシビリティ | 色に置いたフィールドの色と、1 型・2 型・3 型の色覚での見え方 (色見本付き)。`a11y-*` の検査結果 (既定のしきい値) |
| 14. テーブル別フィールド一覧 (参考) | 全フィールドの名前・型と、実データからサンプリングした代表値 (下記参照) |

### 相談・引き継ぎ用のまとめ

設計書の先頭に、引き継ぎやアナリティクス部門への相談で最初に渡すまとめを載せます。
Teams・メール・問い合わせにそのまま貼れるプレーンテキストで、ひな形は 2 つです。

- **引き継ぎ用**: 目的・ダッシュボード・データ (接続種別・ライブ/抽出・接続先)・ダッシュボードのフィルターとパラメーター・
  主な計算フィールド (ダッシュボードで使うもの)・注意点 (健康診断の警告)。件数が多いときは「ほか n 件 (設計書の n 章)」と案内します。
- **相談用**: 「相談したいこと」「期待する結果」「試したこと」「対象のダッシュボード・シート」を書く欄と、ワークブックの情報。

HTML 版では、[コピー] でまとめをクリップボードに入れられます。サーバー名やファイルの場所を社外に出したくないときは、
「接続先を含める」を外してからコピーしてください (Markdown 版には常に載ります)。
目的・ダッシュボードの説明・計算フィールドの説明は notes.json から入ります。書いていなければ、目的は「(未記入)」、
ダッシュボードは置いているシート名、計算フィールドは式 (コメントを除いて 1 行に縮めたもの) になります。
Agent 版では、twbdoc-explain スキルで目的や説明を下書きできます。

## フィールドのサンプル値 (14 章)

twbx に同梱されたデータから、フィールドごとに重複を除いた代表値 (最大 5 件) を取得して表示します。
ビジネスユーザーからの「このフィールドに何が入っているか見たい」という質問に設計書だけで答えられます。

| twbx 内のデータ形式 | 取得可否 |
| --- | --- |
| .csv / .txt | ○ (標準ライブラリのみで可) |
| .xlsx | ○ (標準ライブラリのみで可) |
| .hyper (Tableau 抽出) | ○ ただし `pip install tableauhyperapi` が必要 (未導入時は注記を表示) |
| .xls (旧 Excel 形式) | × 非対応 |

- 取得できないフィールドは「(取得不可)」と表示されます (非表示フィールドは抽出データに含まれないため取得不可になります)
- サンプリングしたくない場合 (機密データなど) は `--no-sample` オプションを付けてください

出力は UTF-8 (BOM 付き) のため、メモ帳や Excel でも文字化けしません。
Mermaid 図は GitHub / VS Code などで図として表示されます (非対応ビューアではコードのまま表示)。
リネージュ図には各計算フィールド詳細へのリンク一覧を併記しており、
セキュリティ設定が緩いビューアでは図中のノードをクリックしても移動できます。
GitHub や VS Code の標準プレビューではクリックが効かないため、リンク一覧をお使いください。

## 構成

全体の構成・データの流れ・人と AI の役割分担・拡張のしかたは
[docs/architecture.md](docs/architecture.md) にまとめています。

```text
twb_doc_generator/
├── generate_doc.bat      # 起動用 (ダブルクリック / D&D)。ユーザーが触るのはこれだけ
├── app/                  # ツール本体 (ユーザーが開く必要はありません)
│   ├── generate_doc.ps1  # Python 検出・呼び出し
│   ├── setup_python.ps1  # 同梱 Python のセットアップ (管理者向け・1 回だけ)
│   ├── python/           # 同梱 Python (setup_python.ps1 実行後に生成)
│   └── twbdoc/           # Python パッケージ
│       ├── cli.py        # コマンドライン処理
│       ├── loader.py     # twbx/twb → XML 読み込み
│       ├── model.py      # 中間モデル (イミュータブル dataclass)
│       ├── sampler.py    # サンプル値取得 (hyper/csv/xlsx)
│       ├── parsers/      # XML → モデル (章ごとに分割)
│       └── renderers/    # モデル → Markdown
└── tests/                # pytest (開発時のみ使用)
```

パーサーとレンダラーは中間モデルで分離されているため、
将来のダッシュボード画像埋め込み (`Dashboard.image_path`、レンダラー実装済み) や
HTML など別形式の出力も追加しやすい構造です。

## 開発時のテスト実行

```powershell
pip install pytest pytest-cov   # 開発環境のみ
python -m pytest tests/ --cov=twbdoc
```

## 用語

用語は日英とも Tableau 公式ヘルプの表記に合わせています
(例:「次を使用して計算」/ Compute Using、「合計に対する割合」/ Percent of Total、
「URL に移動」/ Go to URL、「数値 (整数)」/ Number (whole))。
設計書の記述と Tableau Desktop の画面表示が一致するため、対応付けが容易です。

## ライセンス

MIT License。[LICENSE](LICENSE) を参照してください。

画面の部品の CSS は modest-ui v2.1.1 (MIT License, Copyright (c) 2026 Marcus Michaels) を同梱しています
(`app/twbdoc/assets/modest-ui.css`。ライセンスの全文はファイルの先頭)。
テーマ「デジタル庁」の色・書体の値は、デジタル庁デザインシステムのコードスニペット
([design-system-example-components-html](https://github.com/digital-go-jp/design-system-example-components-html), MIT License, Copyright (c) 2025 デジタル庁) の
デザイントークンを使っています (`app/twbdoc/theme.py`)。

## 参考

- [modest-ui (mdst-ui)](https://www.npmjs.com/package/mdst-ui)
- [デジタル庁デザインシステム](https://design.digital.go.jp/)
- [Tableau Document Schemas (公式 XSD)](https://github.com/tableau/tableau-document-schemas)
- [Tableau ヘルプ (日本語)](https://help.tableau.com/current/pro/desktop/ja-jp/default.htm)
- [Tableau Help (English)](https://help.tableau.com/current/pro/desktop/en-us/default.htm)
