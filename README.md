# AI-Router-Local

依頼の大きさに合わせて、作業を担当するモデルを切り替える、エージェント用のスキルです。
GitHub Copilot（CLI とアプリ）と Microsoft Scout で使えます。

*English: an agent skill that picks models by the size of the request, has a second model check the result with quoted evidence, and records usage so you can review the routing later. Changes to the routing are applied only after you approve them.*

## 作った理由

モデルによって、得意なことも、速さも、料金も違います。
短い要約に最上位のモデルを使うのは無駄が大きく、顧客に出す資料を最も軽いモデルだけで仕上げるのは不安です。
かといって、依頼のたびに人間がモデルを選ぶのは面倒で、続きません。

このスキルは、依頼の大きさを見て、どのモデルにどの作業を任せるかを決めます。
決め方は、ファイル一つ（`routing.json`）にまとめてあります。

## どう動くか

依頼は、次の5つのプロファイルのどれかで進みます。
名前を指定して呼べますし、指定しなければエージェントが選びます。

- **Quick**：エージェント本人だけで答える。
- **Standard**：本人が作り、別のモデルが検証する。
- **Deep**：計画、設計、作成、検証の順に、それぞれ別のモデルに任せる。
- **Review**：変更はせず、読んで検証するだけ。
- **Critical**：Deep に加えて、最上位のモデルに追加で見てもらう。ユーザーの承認を得てから行う。

各プロファイルで、どの工程をどのモデルが担当するかを、図にすると次のとおりです。
点線の工程は、必要なときだけ入ります。

```mermaid
flowchart LR
  subgraph C["Critical"]
    c1["Deep の全工程"] --> c2["追加レビュー<br/>Astra<br/>承認を得てから"]
  end
  subgraph R["Review"]
    r1["検証だけ<br/>変更はしない"]
  end
  subgraph D["Deep"]
    d1["計画<br/>Carbon"] --> d2["設計<br/>Opus 5.5"] --> d3["作る<br/>Sonnet 5.5"] --> d4["検証<br/>Neon と Astra を交互"]
    d4 -.->|必要なとき| d5["意味の確認<br/>Opus 5.5"]
    d5 -.->|重要なとき| d6["深掘り<br/>Carbon"]
  end
  subgraph S["Standard"]
    s1["作る<br/>Sonnet 5.5"] --> s2["検証<br/>Neon と Astra を交互"]
  end
  subgraph Q["Quick"]
    q1["本人だけで答える"]
  end
```

たとえば、README の要約を Standard で頼むと、次のように進みます。
本人（既定は Claude Sonnet 5.5）が3行に要約し、サブエージェントとして呼んだ別のモデル（Gemini Neon）が、要約が正しいかを確かめます。
実際に Copilot CLI とアプリで試したときも、この分担で動きました。

```mermaid
sequenceDiagram
  actor U as あなた
  participant P as 本人（Sonnet 5.5）
  participant V as 検証役（Neon）
  participant L as 記録
  U->>P: Standard で README を3行で要約して
  P->>P: routing.json を読み、担当を決める
  P->>P: 要約を作る
  P->>V: 要約と元のファイルを渡し、検証を頼む
  V-->>P: 指摘（原文の引用つき）、または指摘なし
  P->>P: 引用を、実物と照らし合わせる
  P-->>U: 結果と、有効だった指摘の数
  P->>L: 使ったモデルと所要時間を記録する
```

### 検証のしかた

作った本人が自分の出力を点検しても、見落としは減りません。
そこで検証は、別のモデルに頼みます。

検証役には、指摘のたびに対象の原文を一字一句引用するよう求めます。
引用できない指摘は、無効として扱います。
作り話の指摘を、機械的に落とすためです。

検証役が「確かだ」と自己評価していても、それだけでは信用しません。
重大度の高い指摘は、本人が実物で確かめてから直します。
依頼文の型は `core/VERIFY_PROMPT.md` にあります。

```mermaid
flowchart LR
  A["検証役の指摘"] --> B{"原文を引用<br/>しているか"}
  B -->|いいえ| X["無効<br/>直さない"]
  B -->|はい| C{"本人が実物で<br/>同じ箇所を<br/>見つけたか"}
  C -->|いいえ| X
  C -->|はい| Y["有効<br/>直す"]
  X --> Z["件数を記録"]
  Y --> Z
```

### 実績の記録と、見直しの提案

使うたびに、どのモデルが何秒かかったか、検証の指摘が有効だったかを、記録します。
記録するのはメタデータだけで、依頼文、ファイルのパス、成果物の中身は書きません。

記録がたまると、週に1回の集計で、割り当ての見直しを提案します。
たとえば「この工程は、別のモデルのほうが速く、品質も変わらない」といった内容です。
提案を受け入れるかどうかは、人間が決めます。
承認しなければ、`routing.json` は書き換わりません。

```mermaid
flowchart LR
  A["依頼を実行"] --> B["実績を記録<br/>collect.py"]
  A --> H["人の反応を記録<br/>log_reaction.py"]
  B --> C["週次レポート<br/>report.py"]
  B --> D["見直しの提案<br/>propose.py"]
  H --> D
  D --> E{"人が承認するか"}
  E -->|はい| F["バックアップを取って反映<br/>apply_change.py"]
  E -->|いいえ| G["変更しない"]
  F --> R["routing.json"]
  R -.->|次の依頼から使われる| A
```

## 試してみる

### GitHub Copilot で使う

Copilot 版のスキル名は `orca` です（Scout 版の名前は orchestrator のままです）。

**GitHub から入れる（GitHub CLI の `gh skill`）**

```
gh skill install c-nova/AI-Router-Local orca --agent github-copilot --scope user
```

`--scope user` で、自分のすべてのプロジェクトで使えます。更新は `gh skill update` です。

**リポジトリを開いて使う**

このリポジトリを Copilot CLI か Copilot アプリで開くと、`.github/skills/orca/` にあるスキルが見つかります。
手で入れるときは、`skills/orca/` を `~/.copilot/skills/orca/` にコピーします。

そのうえで、次のように頼みます。

```
orca スキルを使い、Standard で README.md を3行で要約して。
検証は別のモデルのサブエージェントに頼んで。
```

### Microsoft Scout で使う

`dist/scout/orchestrator-skill/` に、Scout 用の一式があります。
導入は、同梱の `install.sh` を実行して、README.md の手順に従います。
Scout では、週次の集計を自動で動かせます。

### モデルを変えたいとき

既定のモデルは、`routing.json` に書いてあります。
契約や環境によって、使えないモデルがあるかもしれません。
その場合は、使えるモデルの名前に書き換えてください。

## フォルダの構成

```
core/            Copilot 版と Scout 版が共有する部分（スクリプト、routing.json、検証の型、設計書）
adapters/        版ごとに違う部分（SKILL.md、導入手順）
tools/build.py   core と adapters から、2つの版を作る
```

`.github/skills/orca/`、`skills/orca/`、`dist/` は、`tools/build.py` が作るファイルです。
直接は編集せず、`core/` か `adapters/` を直してから、次の手順で作り直します。

```
python3 tools/build.py          # 版を作り直す
python3 tools/build.py --check  # 作り直し忘れがないか確かめる
```

Python 3.9 以上が必要です。標準ライブラリだけで動きます。
実績の記録は、各自の環境の `data/` に置かれ、Git には入りません。

## まだ分かっていないこと

- モデルの割り当ては、2026年12月の比較に基づく暫定の値です。比較は各1回だけなので、どのモデルが検証役として優れているかは、まだ言えません。
- Copilot CLI とアプリでの動作確認も、各1回です。再現するかどうかは、確かめていません（`TESTLOG.md`）。
- 実績の集計は、エージェントが保存するセッション記録の形式に頼っています。形式が変わると、警告を出して止まります。
- 費用は、トークン数に入力単価を掛けただけの目安です。実際の請求額とは一致しません。

## ライセンス

[MIT](LICENSE)
