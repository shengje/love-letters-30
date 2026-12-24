# 三十封信 love-letters-30

30 天兩人任務卡，兩支手機共享同一份紀錄。
- 線上：https://love-letters-30.sjh-tw.workers.dev
- 原始碼 repo：https://github.com/shengje/love-letters-30（push main 自動部署）
- 架構：Cloudflare Worker（網站 + API 同一個，HTML 內嵌）+ D1 `love-letters-30`（records 表）
- 保護：共用密碼（Worker secret `ACCESS_CODE`，本機備份在 `.access-code`，mode 600，勿提交/勿公開）
- 前端：`src/original.html` 是用戶原始檔；`src/index.html` 是共享同步版（`patch_frontend.py` 產生，勿直接改 original）
- 改版流程：改 `src/index.html` → 推上 GitHub `shengje/love-letters-30` main → Workers Builds 自動跑 `python3 build_worker.py` + `npx wrangler deploy`（比照 MuseGym）
- 備援：`python3 deploy.py` 可直接用 API 部署（重跑會重用密碼與 D1），Builds 掛掉時用
- 同步行為：紀錄存 D1；手機 localStorage 只當離線快取＋待送佇列；每 30 秒/回前景自動拉最新；同一封信兩人同時改會擋下後到者並載入最新；舊版 localStorage 紀錄首次開啟自動搬上伺服器
- 部署日：2026-12-24，實測 home/health/401/寫入/刪除/manifest/icon/sw 全通
