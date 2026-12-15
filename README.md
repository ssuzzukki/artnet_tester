# artnet_tester
Art-Netで動作する機器のテストのためのアプリケーション.
artnet_sender をベースに, 1chずつではなく **灯体単位** で操作できるようにしたものです.

- 灯体単位の制御 (16bit チャンネル, 複数灯体の一括操作, プリセット)
- GDTF ファイルのインポート
- テスト用パターン (Fixture Chase / Color Cycle / Dimmer Fade / Pan/Tilt Sweep / Channel Chase)
- 512ch のチャンネルモニタ (直接編集可)
- 状態の JSON インポート/エクスポート

外部ライブラリには依存しません (Python 3.12+ / tkinter のみ).

## 起動
` uv run artnet_tester `

## テスト
` uv run python -m unittest discover -s tests `

## 画面上部 (共通)
| 項目 | 説明 |
| :--- | :--- |
| `Target IP` / `Apply` | 送信先IPを設定. ポートは 6454. ブロードキャストアドレス (例: `2.255.255.255`, `192.168.1.255`) も指定できます |
| `Output` | チェックを外すと送信を一時停止します (値は保持) |
| `BLACKOUT` | 実行中のパターンを止め, 全Universeの全チャンネルを 0 にします |
| `Import JSON` / `Export JSON` | 状態の読み込み/書き出し (後述) |
| `■ Stop` / `Keep` (下部バー) | パターン実行中だけ表示. `Stop` は開始前の値に戻して停止 (`Esc` キーでも可), `Keep` は今の値を残して停止 |

送信は 40Hz で, 値が一度でも設定された (または灯体がパッチされた) Universe をすべて送ります. ArtDMX の Sequence 番号は Universe ごとに 1〜255 で循環します.

## Fixtures タブ
### 灯体の追加 (パッチ)
`+ Add` で灯体タイプ・名前・Universe・開始アドレスを指定して追加します.
- `Count` に 2 以上を入れると連続したアドレスでまとめて追加します (`Address Step` 空欄ならフットプリント分ずつずらす).
- 名前を空欄にすると `型名 番号` が自動で付きます.
- アドレスが他の灯体と重なる場合は確認が出ます. 重複している灯体は一覧で赤字になります.
- ダブルクリックで編集, `Delete` キーでパッチから削除 (送信中の値は残ります). 右クリックメニューからも操作できます.

### 灯体タイプ
組み込みタイプ: Generic Dimmer / RGB / RGBW / Dimmer RGB / Dimmer RGBW / RGBWAUV / Moving Head.

`New Type` で独自タイプを作れます. チャンネルをカンマ区切りで並べ, 16bit は `/16` を付けます.
```
Dimmer, R, G, B, W, Strobe
Pan/16, Tilt/16, Dimmer, Shutter, Color Wheel, Gobo
```
`Dimmer, R, G, B, W, A, UV, WW, CW, C, M, Y, Pan, Tilt, Strobe, Zoom, Focus, Gobo, ...` といった名前は属性として認識され, Highlight や色ボタン, パターンで使われます.

### GDTF インポート
`GDTF...` で `.gdtf` ファイルを選ぶと, ファイル内の **DMXモードごとに** 1つの灯体タイプとして登録されます (`メーカー 型名 / モード名`).
- 16/24/32bit チャンネル, デフォルト値 (InitialFunction / ChannelFunction の Default), Highlight 値に対応
- ChannelFunction / ChannelSet は各チャンネルのメニュー (★) からプリセットとして選べます (例: Shutter の Open / Strobe Fast)
- GeometryReference (ピクセルバー等のマルチセル) は展開されます
- DMX Break 2 以降のチャンネルは未対応のためスキップされ, 警告が表示されます

### 灯体の操作
一覧で灯体を選ぶと, 右側にそのタイプの全チャンネルのフェーダが表示されます.
- 複数選択 (Ctrl/Shift+クリック, Ctrl+A) すると, **同じチャンネルを持つ灯体すべてに同じ値** が送られます.
- フェーダはドラッグ, マウスホイール, 下の入力欄で操作. 入力欄横の ▼ (プリセットがあれば ★) で 0 / Default / Full / プリセットを選べます.
- 16bit チャンネルは 0〜65535 で操作し, 粗/細の2chに分けて送信されます.

上部のボタンは選択中の灯体に対して働きます.
| ボタン | 動作 |
| :--- | :--- |
| `Highlight` | 見つけやすい状態にする (GDTF の Highlight 値, なければ Dimmer・色を最大, 他はデフォルト) |
| `Full` / `Off` | 明るさだけを最大/0 にする (Dimmer が無い灯体は RGB 等を明るさとして扱う) |
| `Home` | 全チャンネルをデフォルト値にする |
| `Zero` | 全チャンネルを 0 にする |
| 色ボタン (R G B W C M Y A UV) | RGB / W / A / UV / CMY を持つ灯体を指定色にする. Dimmer がある灯体は Dimmer も最大にする |

## Monitor タブ
指定した Universe の 512ch をグリッド表示します. 値が大きいほど緑が明るくなり, セル上端の色帯はパッチされた灯体を表します. マウスを乗せると灯体名・チャンネル名が表示されます.
- クリック/ドラッグで選択, Shift+クリックで範囲追加, Ctrl+クリックで個別に追加/解除
- 入力欄に値を入れて `Set` (または Enter), `Full` / `Zero` で選択チャンネルに反映
- ホイールで ±1 (Shift+ホイールで ±10), ダブルクリックで 0 ⇔ 255 切替
- `All Full` / `All Zero` で Universe 全体を 255 / 0 に

## Patterns タブ
| パターン | 内容 |
| :--- | :--- |
| Fixture Chase | 灯体を1台ずつ Highlight し他を消灯. パッチや配線の確認に |
| Color Cycle | チェックした色を順番に表示. LED の各色の確認に |
| Dimmer Fade | 0 → Full → 0 を繰り返す. 調光カーブやちらつきの確認に |
| Pan/Tilt Sweep | 中心から Pan/Tilt を揺らす. 可動範囲やモーターの確認に |
| Channel Chase | 指定範囲の DMX チャンネルを1chずつ点灯. 未知の機器のチャンネル割り当て調査に |

Fixture 系パターンの対象は「選択中の灯体」か「全灯体」から選べます.
パターン開始時の出力を記憶しておき, 下部バーの `Stop` で開始前の状態に戻します. `Keep` やフェーダ・モニタの手動操作では, その時点の値を残して停止します. 同時に実行できるパターンは1つです.

## 設定ファイル (JSON) の記述規則
文字コードは **UTF-8**. 未知のキーはタイポ防止のためエラーになります. 数値は整数のみ有効です.

### ルートオブジェクト
| キー | 型 | 必須 | デフォルト | 説明 |
| :--- | :--- | :--- | :--- | :--- |
| `version` | integer | 任意 | `1` | ファイル形式のバージョン (現在 `1`) |
| `target_ip` | string | 任意 | `"127.0.0.1"` | 送信先IPv4アドレス |
| `fixture_types` | array | 任意 | `[]` | 独自/GDTF の灯体タイプ定義 (組み込みタイプは書かなくても使えます) |
| `fixtures` | array | 任意 | `[]` | パッチした灯体 |
| `dmx` | object | 任意 | `{}` | 送信値. `{"Universe": {"チャンネル": 値}}` の形で, 0 のチャンネルは省略可 |

### `fixture_types` の各要素
| キー | 型 | 必須 | 説明 |
| :--- | :--- | :--- | :--- |
| `name` | string | **必須** | 型名 |
| `manufacturer` | string | 任意 | メーカー名 |
| `mode` | string | 任意 | モード名 |
| `source` | string | 任意 | `"custom"` または `"gdtf"` |
| `channels` | array | **必須** | チャンネル定義 (下表) |

タイプは `メーカー 型名 / モード` (空の部分は省略) という ID で参照されます.

### `channels` の各要素
| キー | 型 | 必須 | 説明 |
| :--- | :--- | :--- | :--- |
| `name` | string | **必須** | 表示名 |
| `attribute` | string | 任意 | GDTF 属性名 (`Dimmer`, `ColorAdd_R`, `Pan` など). 省略時は名前から推定 |
| `offsets` | integer[] | **必須** | 灯体内の相対アドレス (1始まり). 16bit なら `[1, 2]` (粗, 細の順) |
| `default` | integer | 任意 | デフォルト値 (チャンネルの分解能での値, 16bit なら 0〜65535) |
| `highlight` | integer | 任意 | Highlight 時の値 |
| `presets` | array | 任意 | `{"name": 文字列, "value": 整数}` の配列 |

### `fixtures` の各要素
| キー | 型 | 必須 | 説明 |
| :--- | :--- | :--- | :--- |
| `type` | string | **必須** | 灯体タイプ ID (組み込みなら `"Generic Dimmer RGB"` など) |
| `name` | string | 任意 | 表示名 (省略時はタイプ ID) |
| `universe` | integer | 任意 | `0`〜`32767` (デフォルト `0`) |
| `address` | integer | 任意 | 開始アドレス `1`〜`512` (デフォルト `1`). フットプリントが 512 を超える指定はエラー |

### 記述例
```json
{
  "version": 1,
  "target_ip": "192.168.1.50",
  "fixture_types": [
    {
      "name": "My Par",
      "channels": [
        { "name": "Dimmer", "offsets": [1] },
        { "name": "R", "offsets": [2] },
        { "name": "G", "offsets": [3] },
        { "name": "B", "offsets": [4] },
        { "name": "Strobe", "attribute": "Shutter1", "offsets": [5],
          "presets": [{ "name": "Open", "value": 0 }, { "name": "Strobe", "value": 128 }] }
      ]
    }
  ],
  "fixtures": [
    { "name": "Par 1", "type": "My Par", "universe": 0, "address": 1 },
    { "name": "Par 2", "type": "My Par", "universe": 0, "address": 6 },
    { "name": "Wash 1", "type": "Generic Dimmer RGBW", "universe": 1, "address": 1 }
  ],
  "dmx": {
    "0": { "1": 255, "2": 255 }
  }
}
```
