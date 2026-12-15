# 福島第一モニタリングの引き継ぎ

2026年12月15日時点。[トップ](https://wouldbe-dev.github.io/fukushima-monitoring/) から各ツールを1回の選択で開ける。画面上部のサイト名でトップに戻る。図は公開資料からの概略で、実測値、補間、流向仮説、収支試算を区別して扱う。

|テーマ|最初に開く画面|主なファイル|次に確かめること|
|---|---|---|---|
|開発・自動更新|[更新状況とCSV](https://wouldbe-dev.github.io/fukushima-monitoring/#7)|portal.html、build_portal.py、build_site.py、publish_to_github.ps1、.github/workflows/publish_dashboard.yml|公開コミットと定期更新元、各原表の最終採水日を比較する。|
|地下水・汚染源|[広域3D](https://wouldbe-dev.github.io/fukushima-monitoring/#coast) ／ [1〜4号機](https://wouldbe-dev.github.io/fukushima-monitoring/#three) ／ [34(6)](https://wouldbe-dev.github.io/fukushima-monitoring/#k346)|coast-template.html、live_flow.py、gw_budget.py、gw-map.js、mono.py、quay.py|34(6)の通水・滞留と雨後の遅れを分ける。過去の集水図と現況の接続を再照合する。|
|港湾・海洋流出|[排水路と護岸](https://wouldbe-dev.github.io/fukushima-monitoring/#budget3d) ／ [放出期間中のH-3](https://wouldbe-dev.github.io/fukushima-monitoring/#returnH3)|compute_port_leakage.py、exchange.py、tracer.py、return_flow.py、gw-audit.js|港口の流向別に濃度を加重できるか調べる。排水路の内数を重複加算しない。|
|個別事象と資料|[No.1-6](https://wouldbe-dev.github.io/fukushima-monitoring/No1-6.html) ／ [仮説台帳](https://wouldbe-dev.github.io/fukushima-monitoring/#5)|No1-6.html、data/research/、hypotheses.csv、fetch_water_points.py|依頼番号ごとの試料処理、実際の採水深度、流入深度、孔内調査を確認する。|

## 更新と検証

1. ルートの [README](README.md) と公開設定を確認する。Python 3.12 に requirements.txt の依存関係を入れ、保存値の再現時にはキャッシュのない作業用複製を用いる。
2. `python build_site.py --out docs` でページとCSVを作る。トップの編集元は portal.html。各画面のリンクはURL末尾の識別子を保つ。ビルド時に月次収支と照合表を検算する。
3. `python -m http.server 8000 --bind 127.0.0.1 --directory docs` で試験できる。広域、詳細、34(6)、港内H-3、排水路収支の各入口と、サイト名で戻れることを確認する。
4. [Actions](https://github.com/wouldbe-dev/fukushima-monitoring/actions) で対象コミットの配信結果を確認する。定期更新は火・金の日本時間7時にActions、8時にWindows側を予定。データ更新用の定型コミットでは再取得を省く。成功しても原表ごとの更新日を別に確認する。
5. 登録済み最新年度の分析計画は fetch_tracer.py が更新。原表の追加と年度切替、雨量・放出日程の対象期間を点検する。保存値の使用と欠測を区別する。

## 再現時の注意

- [調査報告と原資料](coastal-study.md) に2025年度の条件と数値を収録。港内7区画を使う放出前後の比較と、通常の8区画の月次収支を区別する。交換率0.44/日、検出限界未満の半値置換は比較条件。港口案と港内案は足し合わせない。
- [34(6)降雨履歴](https://wouldbe-dev.github.io/fukushima-monitoring/gw-346.csv)、[放出回別比較](https://wouldbe-dev.github.io/fukushima-monitoring/gw-reentry.csv)、[既知流入の感度](https://wouldbe-dev.github.io/fukushima-monitoring/H3-known-check.csv) は再計算される。採水日と公表日を区別し、参照したコミットと設定を記録する。
- 建屋滞留水の漏洩や遮水壁下部からの流出は、残差だけで判断できない。壁経由30 m³/日は比較用で、固定前提にしていない。
