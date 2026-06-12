# Qenani Fiscal Accounting Hub V6.4 — Artikuj/FIC Batch Fast

Ky version është bërë për rastin kur raporti DUHET me artikuj.

Ndryshimet kryesore:
- Raporti me artikuj/FIC punon në background job.
- FIC merret me batch/paralel, default 4 punë njëherësh.
- Limit FIC/artikuj default = 0, pra pa limit.
- Nuk ruhen mijëra XML detajesh në disk, për të mos ngadalësuar Railway.
- Krijon Excel të pjesshëm gjatë procesit çdo 100 FIC, që përdoruesi të marrë diçka edhe nëse Tatimet vonojnë.
- Shfaq progres: FIC të kontrolluar, total FIC, rreshta artikujsh.

Variables opsionale në Railway:
- FIC_WORKERS=4  (mund ta ulësh 2 ose rrisësh deri 8)
- FIC_BATCH_EXPORT_EVERY=100
- FIC_SAVE_DETAIL_XML=0
- SOAP_DETAIL_READ_TIMEOUT=420
- SOAP_DETAIL_RETRIES=2

Rekomandim:
- Për 100-300 fatura: FIC_WORKERS=4.
- Për 1000+ fatura: FIC_WORKERS=3 ose 4.
- Mos aktivizo FIC_SAVE_DETAIL_XML, përveç debug.
