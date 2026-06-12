# V6.3 Railway Fast Report Only

Ky version është për Railway kur subjektet kanë volum të madh.

Ndryshime kryesore:
- Punon report-only: nuk ruan Invoices/Bills në databazë dhe nuk mban historik importesh.
- Background job mbetet aktiv, që të mos ketë timeout në browser.
- Nuk shkruan çdo request XML në disk; ruan vetëm response XML ZIP dhe raportet.
- `Max faqe XML = 0` do të thotë maksimum / pa limit sipas konfigurimit.
- `Limit FIC/artikuj = 0` do të thotë pa limit vetëm kur aktivizohet raporti me artikuj.

Përdorimi i rekomanduar në Railway:
1. Për raport mujor normal: mos aktivizo artikuj/FIC.
2. Për artikuj: bëje me periudha më të shkurtra ose kur ke pak fatura.
3. Për debug request XML vendos env `SAVE_REQUEST_XML=1`; normalisht lëre bosh/0.
