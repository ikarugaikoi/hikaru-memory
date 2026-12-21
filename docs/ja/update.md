# 記憶から当時の会話をたどる

[中文](../update.md) · [English](../en/update.md) · **日本語** · [機器を使う七つの例](devices.md) · [トップ](../../README.ja.md)

元の発言にどのように注記が付くかは、[あの本屋、何曜日が休みだっけ？](corrections.md)を参照してください。

[設定手順](setup.md)に沿って独立した環境を作り、プロジェクトのルートで実行します。検索には NumPy が必要です。字面で探す場合は埋め込みモデルをダウンロードせずに試せます。

```sh
python3 scripts/hikaru fuutou ami
python3 scripts/hikaru _koyori --rebuild
python3 scripts/hikaru _dedokoro build
python3 scripts/hikaru yuugao quote "ミント" --side user
python3 scripts/hikaru _ayame_recall status
python3 scripts/hikaru _note_read --summary
```

新しい環境の記録は空です。「ミント」は検索語の例です。出典をたどるには、保存済みの会話に `fuutou mark YYYY-MM-DD` で利用者の参加が記録され、夕顔に有効な項目があることが必要です。訂正情報が足りない場合、索引が古い場合や除外時間に重なる場合は候補を見送ります。索引を作り直したら鍵も取り直してください。

| 目的 | 使い方 |
| --- | --- |
| 現在の理解を確認 | `fuutou ami` でつながりを見て、`fuutou komoku 標題` で標題や別名から開きます。同名の候補も確認できます |
| 原話を開く | 検索結果の括弧内の鍵を `yuugao show 鍵` に渡します。端の鍵から `yuugao turn 鍵 mae` で前へ、`ato` で後ろへ進みます。字面の検索では `user`、`assistant`、`both` を指定できます |
| 意味で探す | モデルを設定し、`yuugao build` の後に `yuugao find 検索語` を実行します。補正用の語の対は各自で用意します。似た項目は原話で確かめます |
| 自動想起 | たぐりは時系列、類似候補、訂正、除外範囲を参照します。通常の受け渡しは `.tools/index/koyori/deliver.on`、夕顔は別に `.tools/index/yuugao-geom/deliver.on` で有効にします。あやめは `_ayame_recall mode off` が初期値です。`observe`、`deliver` に切り替える前に状態を確認し、索引としきい値を用意します |
| 長文の続き | 同じ会話で `mezame` に表示された番号を `mezame 2` のように渡します。単独の UTF-8 ファイルは `tsugigami ファイル 2` で読めます |
| 書き込みの競合 | `fuutou close yuugao` が古い草稿を拒んだら、`fuutou reopen yuugao` で編集済みの版を残して最新版を取り直します。手で統合してから閉じてください |
| 経過時間 | `doko --hook` にホストの UserPromptSubmit JSON を渡すと、東京の現在時刻と確認できた前の発言時刻を表示します。履歴が不明なら現在時刻だけです。機器を切っていても使えます |
| 表現の繰り返し | [表現のフィードバック](voice-feedback.md)は続きのページで開幕の処理を繰り返しません。出典と同様に除外範囲を再確認します |

### 再訪の集計

`.tools/index/koyori/note-read.on` を作ると記録が始まり、取り除くと新しい記録が止まります。既存のデータベースは `.local/state/taguri/reads-v2.sqlite3` に残ります。位置の識別子、種類、時刻などを位置と経路ごとに直近 20 件まで保存します。個人用のデータとして扱ってください。集計は `python3 scripts/hikaru _note_read --summary` で確認できます。

`timeline_emitted` は文脈に渡した時系列の項目、`similar_candidate` は渡さなかったものも含む類似候補、`omoide_result` は明示的な検索結果です。同じ架空の項目が各経路で二回ずつ出た場合、経路ごとにイベント 2、位置 1、再訪した位置 1 になります。回答での利用までは分かりません。経路ごとの動作状況は別に `_taguri_state` で確認します。

### OwnTime

状態は `owntime status` で確認します。作品の仮置き、再試行、復旧通知はこの環境の作業・状態ディレクトリを使います。自律的な実行には手順書、資料、Claude CLI、認証情報が必要です。`claude_executable` に絶対パスを指定できます。トークンは `.local/config/oauth-token` に置きます。実行前にモデルに渡す内容と費用を確認してください。定期実行は登録されません。

## 機器の接続は任意

[七つの例](devices.md)を用意しました。設定とビルドの後、次の二つは実行予定だけを表示します。三つ目は架空の入力を生成します。

```sh
python3 scripts/hikaru mezamashi --dry-run 8:30
python3 scripts/hikaru nemonogatari --dry-run
python3 templates/device_demo.py bed
```

初期設定では無効です。空のテスト環境で [設定例](../../templates/devices.example.json) を `settings.local.json` の `devices` に入れ、三つの Python のパスを絶対パスに置き換え、`devices.enabled` を有効にします。例のプログラムは引数を表示するだけです。試した後は無効に戻します。指定したプログラムは自分の権限でプロジェクトのルートから実行され、引数配列の末尾に操作が付きます。信頼できるものだけを指定してください。

```sh
python3 templates/device_demo.py bed | python3 scripts/hikaru toko --update
python3 scripts/hikaru toko
python3 scripts/hikaru mezamashi watch --by 8:30
```

- **睡眠**　`toko --update` に標準入力で JSON を渡します。`minutes` には一分の開始 Unix 秒 `t`、フレーム数 `n`、対象の割合 `ft`、距離区分 `rb`、動きの指標 `om` と `p90` を時刻順に入れます。就寝の目安 `bedtime` は任意の Unix 秒です。機器に合わせて調整してください。数分の一致で在床・離床を、静かな状態の継続から入眠を推定します。欠測や古い情報では表示を控えます。`.local/state/toko.json` に残すのは推定状態と時刻の情報だけです。
- **照明**　`akari` は `on/off/up/down/8/eco` を渡します。`sleep` は 7〜12 秒後に消灯します。待機中に別プロセスで `cancel` を実行すると取り消せます。
- **物語**　`nemonogatari` は同じ待ち時間で消灯と `play` を実行します。`--no-akari` で照明を省き、`now` で状態を確認し、`stop` で物語だけを止めます。合成、再生、在庫管理は外部で用意します。絶対パスの `story_root/bin/ukeire` を用意すれば OwnTime から `zaiko` と `uketoru ディレクトリ ファイル ID 題名` を渡せます。差し戻しの印は `story_root/検査/ID.txt` です。
- **目覚まし**　`mezamashi` は `H:MM`、`watch --by H:MM`、`watch`、`status`、`cancel` を外部プログラムに渡します。時刻の管理、発話、在床を再確認しての声かけは外部で行います。`.local/state/kesa/YYYY-MM-DD.txt` に短い覚え書きを置くと `kesa` が会話ごとの重複を防ぎます。日付の境は東京時間の朝 5 時です。
- **スマホと環境**　`doko_recv` はトークンを設定して別途起動します。[場所の例](../../templates/doko_places.example.json)を参考に `.local/config/doko_places.json` を用意し、OwnTime 用に `home_wifi` を指定します。ジオフェンスは任意です。`omron_read` には対応機器が、`kehai` の再生情報には `.local/lib/mediaremote-adapter` が必要です。音量だけから音源は特定できません。

機器側のサービスは各自で用意してください。合成データによる検証の範囲は[検証記録](validation.md)にあります。

## 端末データの保存と利用

任意の多角形判定には `.local/config/region.json` を使います。`rings` は多角形の配列で、各多角形は `[緯度, 経度]` の点列です。区域名の接頭辞は `devices.region_prefix` で、初期値は `region` です。移行時は手元で既存の多角形ファイルを新しい場所にコピーし、以前の接頭辞を設定してください。

- `.local/state/doko.json` には現在と直前のネットワークや区域の情報、時刻、直近最大5件のイベント概要が残ります。BSSID、電池残量、充電状態を含む場合があります。端末から届いた緯度と経度は判定にだけ使い、このファイルには保存しません。
- `.local/state/toko.json` には推定結果と時刻情報が残ります。5分を過ぎると参照しなくなりますが、ファイルは残ります。端末連携を有効にすると、`doko --hook` が場所の説明や在床の推定をモデルに渡すことがあります。地名には一般的な呼び名をお勧めします。
- `kesa` は当日のメモ本文をモデルに渡すことがあります。東京時間の午前5時に日付が切り替わり、次の通常実行時または `kesa --keshi` 実行時に古い日付のメモを削除します。

`scripts/hikaru` 経由では、`devices.enabled` を無効にすると、新たな端末操作と上記の端末情報の追加が止まります。時刻の通知は引き続き使えます。起動済みの受信プロセスは別途停止してください。ローカルの状態や対話サービスの既存の記録は残ります。
