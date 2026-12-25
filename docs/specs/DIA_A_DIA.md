# Día a día (pedido de Santiago, 2026-12-21)

«Más que la salud quiero una rama de AdelIA dedicada a educación, donde vamos día a día, hecha
para papás, orientada en mi bebé: me va diciendo las novedades y yo le voy diciendo.»

Y después, el mismo día: «Quiero que todo el diseño y todo lo pienses para papás. Crea una rama
aparte, no rompas lo que ya estaba.»

Es una zona propia de AdelIA, aparte de Guardar, Historial y Preguntar
(`docs/specs/ADELIA_SIMPLE.md`), que quedan como estaban. No es salud: es crianza. Una pantalla
al día por cada niño, escrita para una madre o un padre por igual.

## Para quién y cómo se ve

Quien la abre tiene un bebé en un brazo y medio minuto. Por eso:

- **La primera pantalla no pide nada.** Su nombre en grande, su edad, lo nuevo de hoy y una idea.
  Cabe entera en un móvil de 390x844 sin desplazar, y `e2e/dia-a-dia.spec.ts` lo mide.
- **Las listas van plegadas** tras una fila que dice cuántas líneas quedan por mirar («4 por
  mirar», «Todo marcado»). Trece líneas a un toque, no trece líneas que pasar cada día. La lista
  cumplida se abre sola mientras no haya nada marcado, que es la primera visita.
- **Lo nuevo de hoy son fechas**: «Hoy cumple 5 meses», «Desde hoy tiene lista nueva», «Faltan 21
  días para la lista de los 6 meses». Nada sobre cómo va el niño.
- **Le habla de tú y en el español de aquí.** Los CDC escriben de usted y en español de América
  («voltea la cabeza», «en el piso», «jala»). Lo que se enseña es una adaptación de AdelIA, frase
  a frase y con el mismo sentido (`milestones_cdc_es.json`); la frase original de los CDC se
  guarda al lado y la página dice «adaptado por AdelIA» junto a la fuente.
- **Ninguna palabra dice quién lee.** Ni «bienvenida» ni «mamá»: la lee igual un padre.
- **No toca el menú.** Su puerta es la primera fila de «Más» en Guardar, y el buscador (⌘K).

## Qué hace

1. **Dice qué edad tiene hoy** («4 meses y 12 días») y, cuando toca, qué lista le corresponde.
2. **Da una idea para hoy.** Una, de su edad. Mañana es otra.
3. **Enseña lo que hace la mayoría a la edad que ya cumplió**, para marcar lo que ya hace.
4. **Enseña lo que viene**: la lista de la edad siguiente.
5. **Guarda lo que ella marca** como una anotación más: sale en Historial («Ya lo hace: se lleva
   las manos a la boca») y se va con su exportación.

Ella le cuenta de dos maneras: marcando una línea, o escribiendo en el campo de Guardar, que es
el único campo de texto de la app («un campo para todo»).

## De dónde sale el contenido

De las páginas «Learn the Signs. Act Early.» de los CDC: 8 edades (2, 4, 6, 9, 12, 15, 18 y 24
meses), 100 hitos y 160 ideas. Cada hito es algo que hace el 75 % o más de los niños a esa edad.

- **Copiado, no tecleado.** El inglés y el español de los propios CDC salen de las páginas
  guardadas con `apps/api/scripts/build_milestones.py`, que se para si las dos lenguas no cuadran.
  Es obra del gobierno de EE. UU., de dominio público. El inglés se enseña tal cual.
- **El español que se enseña es adaptación de AdelIA** (`milestones_cdc_es.json`) y **el francés,
  traducción de AdelIA** (`milestones_cdc_fr.json`), los dos de tú. Van en archivos aparte y la
  página lo dice junto a la fuente. Nadie más los ha revisado.
- **cdc.gov responde 403 a todo lo que no sea un navegador.** Las páginas se bajaron de las
  copias sin modificar de Wayback Machine (noviembre y diciembre de 2026). El script explica cómo.
- **Cinco ideas no se enseñan** (`SKIPPED_IDEAS`): tres dan el teléfono de toxicología de EE. UU.
  y dos dan una cantidad de zumo en onzas. No se reescriben: se quitan enteras.

## Decisiones

Tomadas sin preguntar, cada una con su porqué.

- **Ningún modelo.** Qué lista, qué idea y qué se guarda lo decide el código. No hay nada que
  inventar y no gasta nada.
- **Ningún veredicto.** Una línea sin marcar es una línea que no ha marcado, nunca «no lo hace».
  No hay porcentajes de avance, ni colores, ni «va bien» o «va retrasado».
- **Bajo la lista ya cumplida va la frase de los CDC**: si hay algo que todavía no hace, o ha
  dejado de hacer algo que hacía, coméntalo con su pediatra sin esperar a la próxima revisión.
  Sale mientras quede una línea sin marcar. La urgencia es la de la fuente («Don't wait») y no se
  ha suavizado. Debajo de todo: estas listas no son una prueba ni sustituyen a su pediatra, que
  también lo dicen los CDC en cada página.
- **Lo que marca es una anotación** (`observations`, tipo `milestone`, con el identificador de la
  línea en `code`, migración `0032_milestones`). El mismo razonamiento que los datos al nacer:
  así Historial, la exportación y el borrado la leen con el código que ya lee todo lo demás.
- **La anotación lleva la fecha de hoy y ninguna hora.** Dice que hoy ya lo hace, no que empezó
  hoy. La madre de un niño de nueve meses que abre la página por primera vez marca veinte líneas
  de golpe y ninguna empezó ese día.
- **Desmarcar borra la anotación.** Fue un toque por error. Una nota que dice lo contrario de lo
  que ella dice ahora es peor que ninguna.
- **Dos toques dejan una anotación** (índice único por niño y línea).
- **Cada niño tiene sus marcas.** Se leen con su identificador exacto, no con `Scope.where`, que
  también devuelve lo que no es de ningún niño.
- **La idea del día la elige el día de vida.** Es la misma todo el día, otra mañana, y no hay que
  guardar cuál tocó. Entre 14 y 23 ideas por edad: en una etapa de tres meses cada una vuelve
  cuatro o cinco veces. Antes de los 2 meses son las de 2 meses, la primera página que tienen los
  CDC.
- **Prematuros: edad corregida hasta los 2 años**, como su crecimiento y como hace la aplicación
  de los propios CDC. La página lo dice («Nació en la semana 32: las listas se leen a su edad
  corregida»). No es una regla clínica; la de la fiebre sigue con la edad de calendario.
- **Desde los 30 meses no enseña listas** y lo dice. La siguiente de los CDC es la de 30 meses y
  AdelIA es para los dos primeros años.
- **Lo que escribe en Guardar no se convierte en hito.** «Ya gatea» sigue siendo la nota que era.
  Ofrecer el tipo nuevo al modelo cambiaría un prompt que no se puede medir aquí (sin claves).
- **Es gratis en la API**, como `GET /today` y `GET /history`: no llama a ningún modelo, las
  listas son públicas y lo marcado es su expediente.
- **El menú sigue siendo de tres.** La primera versión (rama `claude/educacion`) añadía una cuarta
  pestaña y cambiaba los tests que fijaban tres. Esta (rama `claude/papas`) los deja como estaban:
  la puerta es una fila de «Más». El precio es que una pantalla de cada día queda a dos toques.
- **La adaptación al español cambia las palabras, no lo que dicen.** Se quita el usted y lo que
  aquí suena de fuera; no se añade ni se quita ninguna frase. La nota que se guarda al marcar
  lleva la frase adaptada, que es la que leyó.

## Dónde está

| Pieza | Archivo |
|---|---|
| Listas e ideas | `apps/api/adelia/agent/data/milestones_cdc.json`, `milestones_cdc_es.json`, `milestones_cdc_fr.json` |
| Qué toca hoy y qué se guarda | `apps/api/adelia/services/daily.py` |
| `GET /daily`, `POST /daily/milestones` | `apps/api/adelia/routers/daily.py` |
| Migración | `apps/api/alembic/versions/0032_milestones.py` |
| Pantalla | `apps/web/app/[locale]/dashboard/(paid)/dia-a-dia/page.tsx`, `components/daily-checklist.tsx` |
| Pruebas | `tests/test_daily.py`, `tests/test_milestones_data.py`, `tests/test_migration_milestones.py`, `e2e/dia-a-dia.spec.ts` |

## Lo que no hace todavía

- **No avisa.** «Me va diciendo» hoy es abrir la pestaña. Un mensaje diario (Telegram o push) pide
  un planificador que AdelIA no tiene y enviar algo sin que ella lo abra, que es otra decisión.
- **No lee lo que escribe.** «Ya se sienta sola» en Guardar no marca la línea. Se puede hacer por
  regla, línea a línea, con las frases que no disparen con «no se sienta».
- **Preguntar no sabe de hitos.** «¿Qué hace ya?» no devuelve la lista de lo marcado. El tipo está
  en `agent/diary`, falta la regla que lleve la pregunta hasta allí.
- **No va más allá de los CDC.** Sueño, alimentación, límites o juego por edad saldrían del corpus
  (AEP, AEPap, UNICEF), que hoy solo se usa para contestar preguntas.
- **La demo de Lucía no la enseña.** La invitada tiene la pestaña; la landing no la nombra.

## Preguntas para Santiago

Las tres primeras se preguntaron el 21 de diciembre y no hubo respuesta; se eligió lo que va
marcado, y cambiar cualquiera es poco trabajo.

1. ¿A quién le habla? **A madres y padres por igual**, o sobre todo a los padres.
2. ¿Dónde vive? **Zona propia con la puerta en «Más»**, cuarta pestaña (está hecha en
   `claude/educacion`), o una app aparte con su portada.
3. ¿Los textos? **Adaptados a tú y al español de España**, o literales de los CDC.
4. ¿El aviso diario va por Telegram, que ya existe, o por notificación de la app instalada?
5. ¿Quién revisa el español adaptado y el francés?
6. Para un pediatra: ¿la frase bajo la lista cumplida está bien para España, o prefiere remitir a
   la revisión del niño sano que toque?
