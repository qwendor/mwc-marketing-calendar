# MWC Marketing Calendar

Static site for Men's Wellness Centers' social content calendar and daily Postiz reports.
Live at https://mwc-marketing-calendar.pages.dev/ (Cloudflare Pages, redeploys on every push to main)

- `index.html`: the whole page (calendar, statics, footage, reports, rules).
- `img/`: post pictures. `data/report.js`: report numbers, rebuilt every morning by `.github/workflows/daily-report.yml`. Do not copy an older file over it.
- Editing guide: see HANDOFF.md in the project folder (`/mnt/project-files/mwc-site/HANDOFF.md`).
