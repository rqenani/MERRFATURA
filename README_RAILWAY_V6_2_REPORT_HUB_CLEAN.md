# Qenani Fiscal Accounting Hub V6.2 — Report Hub Clean

Ky version pastron UI dhe e kthen fokusin te raportet, jo te historiku/importet apo arkiva e faturave.

## Ndryshime kryesore

- U hoq historiku i importeve nga UI.
- U hoqën Shitje/Invoices dhe Blerje/Bills nga menuja kryesore, që paneli të mos duket si arkiv faturash bosh.
- Fokusi kryesor: Gjenero raport dhe Shkarkimet.
- Certifikata mbetet vetëm te Settings/Certifikata.
- Max faqe XML = 0 në UI, që do të thotë maksimum automatik.
- Limit FIC/artikuj = 0 në UI, që do të thotë pa limit kur aktivizohet FIC.
- Background job mbetet aktiv për të shmangur timeout dhe “Përgjigje jo JSON”.
- Funksionet e forta nuk janë hequr: monedha, kursi, ALL/monedhë, SupplyDateOrPeriod, TVSH, korrigjuese, XML ZIP dhe Excel.

## Përdorimi

1. Zgjidh ndërmarrjen nga switch-i.
2. Shko te Gjenero raport.
3. Lër XML-first për volum të madh.
4. Përdor Raport me artikuj/FIC vetëm kur duhet.
5. Shkarko file-t te Shkarkimet.
