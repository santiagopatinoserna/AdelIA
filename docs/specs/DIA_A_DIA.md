# Día a día (pedido de Santiago, 2026-12-21)

«Más que la salud quiero una rama de AdelIA dedicada a educación, donde vamos día a día, hecha
para papás, orientada en mi bebé: me va diciendo las novedades y yo le voy diciendo.»

Es la cuarta cosa que hace AdelIA, junto a Guardar, Historial y Preguntar
(`docs/specs/ADELIA_SIMPLE.md`). No es salud: es crianza. Una pantalla al día por cada niño.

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

- **Palabra por palabra.** En inglés y en el español de los propios CDC, que revisaron dos
  pediatras. No se escribe a mano: `apps/api/scripts/build_milestones.py` lo copia de las páginas
  guardadas y se para si las dos lenguas no cuadran. Es obra del gobierno de EE. UU., de dominio
  público.
- **El francés es traducción de AdelIA** (`milestones_cdc_fr.json`, de tú). Va en un archivo
  aparte y la página lo dice junto a la fuente. Nadie más lo ha revisado.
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
- **Cuarta pestaña.** El 15 de diciembre el menú se quedó en tres porque las otras dos eran
  puertas repetidas a Guardar. Esta no repite ninguna, y una pantalla que se abre cada día tiene
  que estar bajo el pulgar. En francés se llama «Au quotidien»: «Jour après jour» no cabe en un
  cuarto de la barra a 390 px.
- **Se cita la frase de los CDC tal cual**, de usted y con sus palabras («voltea», «piso»),
  aunque la app hable de tú. Una traducción oficial revisada por pediatras vale más que una
  adaptación nuestra.

## Dónde está

| Pieza | Archivo |
|---|---|
| Listas e ideas | `apps/api/adelia/agent/data/milestones_cdc.json`, `milestones_cdc_fr.json` |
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

1. ¿El aviso diario va por Telegram, que ya existe, o por notificación de la app instalada?
2. ¿La cuarta pestaña se queda, o Día a día pasa a ser lo primero que se ve al entrar?
3. ¿Las ideas de usted de los CDC se dejan así o se pasan a tú? Pasarlas es reescribir la fuente.
4. ¿Quién revisa el francés?
5. Para un pediatra: ¿la frase bajo la lista cumplida está bien para España, o prefiere remitir a
   la revisión del niño sano que toque?
