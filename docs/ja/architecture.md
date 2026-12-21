# データ構造と詳細フロー

[中文](../architecture.md) · [English](../en/architecture.md) · **日本語** · [トップ](../../README.ja.md)

## 役割分担

ホストモデルは理解、取捨選択、表現を担当し、ツールは保存、位置の特定、明示されたデータ形式や参照範囲の検査を担当します。意味の正しさを一括判定するスコアは設けていません。機械的な手がかり、CA 判断、検索関連度、内省の証拠、圧縮時の保護条件は、それぞれ別のデータとして扱います。

## 新しい経験が残るまで

```mermaid
flowchart TD
    Log[ホストの JSONL ログ] --> Parse[ユーザー・アシスタントの発話を解析<br/>直接入力とツール経由の引用を区別]
    Parse --> Merge[セッションの出典ごとに統合・重複排除]
    Merge --> Exclusion[合言葉に応じて記録対象を切り替える<br/>明示的な除外範囲]
    Exclusion -->|保存可能| Archive[HouseDay ごとに原文保存<br/>日界は05:00]
    Exclusion -->|除外・未終了区間| Omit[今回の保存から除外]
    Archive --> Signals[shirushi の機械的手がかり]
    Signals --> Judgment[隣接ターンを読み<br/>判断・再読結果・不確実性を記録]
    Judgment --> Diary[日別の要約]
    Judgment --> Current[対象項目と現在の理解]
    Judgment --> Episodes[残す経験]
    Diary --> Input[新しい段落・編集草稿]
    Current --> Input
    Episodes --> Input
    Input --> Lang[append / diary の言語検査]
    Lang -->|問題なし・今回確認済み| Guards[バージョン・構造・保護対象の検査]
    Lang -->|疑わしい表記| Return[位置を返して書き込みを保留]
    Return --> Input
    Guards --> Commit[バックアップ・Base64 エンコード・アトミックな書き込み]
    Commit --> Rebuild[出典ごとにカタログと索引を更新]
```

`HouseDay` は日本時間の05:00で区切る日です。実装上の規則であり、JSON の設定では変更できません。記録を停止・再開する合言葉は、対象となるユーザー入力全体と照合します。クライアント、提供事業者、他のバックアップからメッセージを削除する機能ではありません。

### 主な記録形式

以下は実際の記憶を使わずに作成した書式例です。フィールド名はパーサーが認識する構文の一部なので、翻訳せずに使ってください。

**現在の理解の項目**：見出しと別名を手がかりに対象を探し、説明と発話の引用に理解と根拠を記録します。理解の更新履歴も各項目の中に保存します。

```markdown
## もの
### 例の対象
- 別名：青い箱、収納箱
- 説明：机の横に置く箱。
- 日付：2026-10-30
```

**蓄積した経験**：`## むかし`、`## すこし前`、`## このごろ` が3層で、内部は日付で整理します。`（ねゆき）` と `（いけび）` は指定元が異なる保持マーカーです。保持・追記・圧縮の制約は `Memory/Strobe.hs`、`FadePolicy.hs`、`Store/EditPlan.hs` が扱います。

**会話の振り返り**：`## ひととき` がセッションのブロック、`###` が位置を示し、`判：`、`再読：`、`しるし：` に初回の判断、再読結果、手がかりの検証結果を保存します。判断を書くのはモデルです。ツールは保存済みの判断を読み、誤りと判定した手がかりによる加点が残らないようにします。

**再構築可能なカタログ**：出典、日、セッション、話者、区間の位置、内容のフィンガープリントを記録し、対象項目を別名の出現位置と結びます。カタログは新たな事実の出典でも、すべての関連を因果関係として扱う知識グラフでもありません。

## 3つの想起経路の合流

```mermaid
flowchart TD
    Start["会話開始"] --> Wake["mezame<br/>最近の記録と用事"]
    Need["モデルからの検索"] --> Search["omoide<br/>字句・ハイブリッド検索"]
    Need --> Key["yuugao<br/>find / quote → show → turn"]
    Prompt["新しい発言"] --> Hook["taguri_hook<br/>目録と除外範囲を確認"]
    Hook --> Alias["別名の時系列"]
    Hook --> Entries["夕顔と内省の候補"]
    Alias --> Gate["経路ごとに提示を判定"]
    Entries --> Gate
    Wake --> Context["今回の文脈"]
    Search --> Context
    Key --> Context
    Gate --> Context
    Context --> Reply["出典を確かめて使うか決める"]
```

### 項目から元の発言を読む

`yuugao find` はベクトル索引から意味の近い項目を最大四件返します。`yuugao quote` はベクトル索引なしで、参照できる発言から同じ表現を探せます。発言者は `--side user` または `--side assistant` で絞れます。

| 返される鍵 | `yuugao show` のたどり方 |
| --- | --- |
| `版:番号` | 索引の版と入力を確かめ、項目名から引用箇所を探します。項目があっても出典を確認できない場合があります |
| `スナップショット:U番号` | 出典のスナップショットを照合し、参照できる範囲で発言を特定します |

`show` に鍵をまとめて渡すと、既定で合計 1,600 字まで読みます。前後の発言とともに原文を示し、該当する訂正を添えます。先頭の鍵で `yuugao turn 鍵 mae`、末尾の鍵で `yuugao turn 鍵 ato` とすると前後を読めます。古い鍵は検索し直して取り直します。`_dedokoro` が出典を特定し、`_kaiwa` が前後の会話を組み立てます。

### 自動提示と再訪集計

時系列では曖昧な別名、一般的すぎる表現、直近の話題を除き、以前の会話から短い抜粋を最大一件渡します。`.tools/index/` の下で、時系列は `koyori/deliver.on`、夕顔の候補は `yuugao-geom/deliver.on` で個別に設定します。内省候補は `_ayame_recall mode` で `off`、`observe`、`deliver` から選べます。

表現や意味が似ているだけでは、その記憶が現在の会話で役立つとは限りません。「前回この語が出た」だけでは同じ対象とも限りません。モデルが対象、時刻、文脈を確かめる余地を残します。

集中度の計算では1日を1文書として扱います。文字列の出現頻度に対する出現日数を求め、コーパス内の基準分布で補正します。一般的な使用頻度が不明な別名や、出現回数が少ない別名には、誤って除外しないための例外を設けています。自動連想のトリガー選別だけに使い、元の運用環境で選んだ閾値が他の人の記録でも最適とは限りません。

`_note_read --summary` は時系列から渡した抜粋、類似候補、`omoide` の検索結果を別々に数えます。類似候補には観測だけのものもあります。`revisited` は各経路で二度以上現れた位置の数です。一つの位置につき経路ごとに直近 20 件まで残ります。初期設定では集計しません。[設定と保存先](update.md)も参照してください。

## 発言時刻と機器の情報

```mermaid
flowchart TD
    Turn["UserPromptSubmit"] --> Clock["doko --hook<br/>現在と確認できた前回の時刻"]
    Phone["スマホの Wi-Fi と任意のジオフェンス"] --> Place["doko_recv"]
    Bed["分単位の在床データ"] --> Estimate["toko --update"]
    Place -.-> Optional["有効で参照できる情報"]
    Estimate -.-> Optional
    Optional -.-> Clock
    Clock --> Context["今回の会話"]
    Memo["目覚ましの当日メモ"] -.-> Kesa["kesa"]
    Kesa -.-> Context
```

点線は任意の入力です。`doko --hook` は日本時間を使います。前の発言時刻が不明なときや時系列が合わないときは、時刻欄に現在時刻だけを出します。機器連携を有効にすると、場所や在床の手がかりも添えられます。`toko` の推定は五分を過ぎると使いません。`kesa` は会話ごとに重複を防ぎ、日本時間の朝五時に日付を切り替えます。

機器の操作は別経路です。`mezamashi`、`akari`、`nemonogatari` が設定済みのプログラムを呼びます。`--dry-run` では予定だけを表示します。再び起こすかどうかは外部の目覚ましが決めます。[機器の接続方法](update.md)と[七つの日常の例](devices.md)も参照してください。

## 理解の更新と記憶の圧縮

会話開始時と保存時には Haskell の更新処理を直接呼び出します。検索や出典の索引作成では `_misekechi.py` から `hikaru-misekechi` を呼び、同じ規則で履歴と原文をたどり、注記を付けます。自動で届ける際は `_taguri_revision.py` が出典と除外期間を確認します。[具体例と日付の扱い](corrections.md)も参照してください。

```mermaid
flowchart TD
    Evidence[新しい会話・資料・反例] --> Interpret[変化の種類をモデルが判断]
    Interpret --> Revision[読み違い・変化・証拠の食い違い・条件差]
    Revision --> Fields[更新 ID・直前のバージョン・根拠<br/>範囲・旧記述の位置]
    Fields --> Check[構文と参照の検査]
    Check --> Notes[現在の理解を保存]
    Notes --> Readback[開始時や検索で更新履歴に紐づく旧記述を読む]
    Readback --> Annotate[原文に理解の更新注記を付ける]
    Episodes[蓄積した経験] --> Plan[容量・日付・保護対象を計算]
    Notes --> Protect[有効な理解の更新に伴う保護範囲]
    Protect --> Plan
    Plan --> Summarize[モデルが対象部分を圧縮]
    Summarize --> Commit[書き戻し時に保護制約を再確認]
    Raw[会話原文] --> Evidence
```

書き込み保護は、全ファイルを永久に不変にすることではありません。経験の追加、通常の更新、局所的な表記修復、圧縮には別の入口があります。`--force` は通常の言語チェックを一括で無効化する引数ではありません。`--lang-ok` はその呼び出しの言語確認だけに作用し、コアのバージョン検査や内容保護は飛ばせません。

編集中にほかのプロセスが記録を更新すると、`fuutou close yuugao` は上書きを拒みます。`fuutou reopen yuugao` で草稿を残して最新版を取り直し、手元で差分を統合してから再度閉じます。

## 自主活動と内省

```mermaid
flowchart TD
    Trigger[設定した時間帯・在席情報] --> State[OwnTime 状態機械]
    State --> Value[関心・馴染み度・飽和度・負担<br/>候補価値を計算]
    Value --> Select[Softmax による候補提案<br/>資料の偏りの調整と活動予算]
    Select --> Agent[独立したツール使用ループ]
    Agent --> Report[関心・負担・継続意向を報告]
    Report --> Continue[価値比較と漏洩型の証拠蓄積<br/>継続・再選択・終了]
    Continue --> State
    Agent --> Read[資料を読む・検索]
    Agent --> Make[執筆・小規模プログラムの実験]
    Read --> Landing[landing.json と footprint.md]
    Make --> Landing
    Landing --> Validate[実行内容と進捗を記録<br/>活動結果を確認]
    Validate --> Footsteps[日別の活動記録]
    Footsteps --> Me[自分の活動についての内省]
    CA[後続の応答に基づく会話の判断] --> Us[相互行為についての内省]
    Me --> Roots[証拠の出所を重複排除<br/>派生内容は新たな支持にしない]
    Us --> Roots
    Roots --> Candidate[反例によって更新できる候補]
    Candidate --> Search[必要に応じて読み返す]
    Validate --> Stored
    Validate -.-> Pending["保存待ちの作品 ID を記録"]
    Pending --> Retry["活動結果を確かめて再保存"]
    Retry --> Stored["保存済みの作品"]
    Stored -.-> Adapter["任意の物語受け入れ先"]
```

規則に従って状態が変化する活動状態機械と、モデルによる判断を組み合わせています。`_ayame.py` の出典分類や候補生成は外部モデルを呼びます。空のテンプレートだけでは、元の運用環境のペルソナ、読書計画、スケジュールは再現されません。完全なフィールド定義は `OwnTime/Reflection.hs`、`Michikusa.hs`、`Records.hs`、`Types.hs`、`Tokimori.hs` を参照してください。

**作品の保存と引き渡し**　`Omoigusa.hs` が保存待ちの作品 ID を `pieces.pending` に残します。再試行時に `landing.json` を読み直し、確認の必要なものは保留します。再試行は `Tokimori.hs` が調整します。`story_root` を設定すれば、条件を満たす物語を `bin/ukeire` 経由で外部に渡せます。作品の保存と再生は別の処理です。

活動価値、抽選、継続・終了の蓄積、検索、集中度、証拠の集計は[数理モデルとパラメータ](mechanisms.md)にまとめています。
