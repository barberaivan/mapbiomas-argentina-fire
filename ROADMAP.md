# ROADMAP

**What to do next, in order.** This file is the *when*; `collection-01/docs/NN-*.md` are the *how*.
Read it at the start of every session, before planning anything.

**How to use it**

- Work top-down. `Now` is in flight, `Next` is ordered and its blockers are named, `Later` is
  scheduled but not yet startable.
- Each item says whether it is **run** (execute what exists) or **edit → run** (code must change
  first). That distinction is the whole point of the file — several things below look like a re-run
  and are not.
- **Update this file as you go**: tick an item when it lands, and delete it on the next pass. Git
  history is the archive; a long done-list costs every future session context it could spend on the
  work.
- [`BACKLOG.md`](BACKLOG.md) is the *unscheduled* pile, per topic, with the post-mortems. An item
  moves BACKLOG → ROADMAP when it is scheduled, never the other way.

**Dates.** MapBiomas Argentina col-3 (with fire col-1) launches **24 Sep 2026**. 

## Now

**Validation: re-checking the high-weight "burned" answers.** *Manual review, then run.* The low
PA (~17–23 % in `validation/docs/design.md`) rests on a few S2/S3 points with large weights.
- [x] E3: Iván re-checked the 17 S3 "burned" answers; 4 hold. PA rises to 27 / 30 / 33 %.
- [ ] E2: re-check one full fire-year of the 66 S2 "burned" answers; do the other two depending
  on how long one takes. Then recompute PA and adjusted area with both reviews.
- [x] `05_stehman_export.py` applies `ceo_data/review/*.csv`; `design.md`'s status table shows CEO
  and reviewed side by side. Ramón: copy the review CSVs in, re-run `05` → `07 --compute` → `08`.

The review tables, the analysis scripts and the full notes (`NOTES.md`) are in Iván's private
validation folder, not in the repo: they reveal the map.

## Next

**Ordenar y limpiar el repo — el plan vive en [`collection-01/docs/DOCS-CLEANUP.md`](collection-01/docs/DOCS-CLEANUP.md)**: el orden de las fases, la plantilla, a dónde va cada archivo y el protocolo de sesión.
El braindump que lo originó está absorbido en §1 de ese plan; la versión original queda en el
historial de git.

**Subir `mapbiomas-arg-fire-stats.xlsx` a la web — coordinar con Gonzalo y Luna.** *Run* (no hay
código que tocar): el archivo está en `collection-01/data/statistics/`, con nueve hojas desde el
2 dic (se sumaron tres por provincia). Lo arma `statistics/excel_workbook.R`; qué es cada hoja,
en `statistics/docs/statistics.md` "Excel table for the web page". Ya le dijimos a GeoFuego que
se publica "en breve".

## After

- **Comunicar problema de leyenda**:

Arreglada la leyenda de nivel 2 de la red (17 sep). Falta avisarles.

`00_Tools/Legends.js::lulc_argentina_nivel2` **de la red** traía los valores de los códigos
11, 12 y 63 corridos un lugar respecto de sus claves, y `statistics/legends.py` lo copió
verbatim, así que estaba en **todas nuestras tablas de nivel 2**.

| código | decía | **es** | % de lo quemado |
|---|---|---|---|
| 11 | Mosaicos de arbustos y herbaceas | **Herbaceas Inundables** | 21,2 |
| 12 | Herbaceas Inundables | **Herbaceas** | 21,7 |
| 63 | Herbaceas | **Mosaicos de arbustos y herbaceas** | 4,1 |

**Hecho**: corregido **de los dos lados** (collection-01/statistics/docs/statistics.md §5.10.1), que es lo que importa, porque el
join numerador-denominador es POR NOMBRE y arreglar uno solo los habría emparejado mal sin que
ninguna compuerta lo viera. `legends.py` para el denominador (nuestro, decodifica por código)
y `factsheet_tables.R::fix_n2()` al leer los CSV del toolkit (que llegan con el nombre ya
decodificado por ese mismo archivo). **No se re-exportó nada de GEE**: los `_raw` estaban en
disco, los nueve `--check` re-decodifican sin red y pasan, `factsheet_tables.R` tarda 4,5 s.
Los cuatro cuadernos re-renderizados.

**Ningún número se movió, y el nivel 1 no se tocó** (las tres son la misma familia): el 25 % de
bosque del factsheet y todo el bloque de bosques de §5.9 están intactos. Cambió la etiqueta de
la mitad de nivel 2. Control después del arreglo: Pampa 62 % *Herbaceas*, Delta 75 %
*Herbaceas Inundables*, Puna 51 % *Mosaicos*.

**Avisarle a la red.** El archivo es de ellos y lo lee todo país que decodifique la leyenda
argentina. Conviene mirar si la misma rotación está en el bloque de otro país.
