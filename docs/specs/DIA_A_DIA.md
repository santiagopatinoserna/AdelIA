# Día a día (pedido de Santiago, 2026-12-21)

«Más que la salud quiero una rama de AdelIA dedicada a educación, donde vamos día a día, hecha
para papás, orientada en mi bebé: me va diciendo las novedades y yo le voy diciendo.»

Y después, el mismo día: «Quiero que todo el diseño y todo lo pienses para papás. Crea una rama
aparte, no rompas lo que ya estaba.»

Es una zona propia de AdelIA, aparte de Guardar (hoy «Anotar»), Historial y Preguntar
(`docs/specs/ADELIA_SIMPLE.md`), que quedan como estaban. No es salud: es crianza. Una pantalla
al día por cada niño, escrita para una madre o un padre por igual.

Y dos cosas más, después: «Hazlo completo, moderno, fácil de utilizar, para los papás saber qué
jugar hoy, qué ya sabe, qué le falta por aprender», y un asistente con recordatorios («tomar agua,
etc.») para padres «algo perdidos con los bebés», porque «la mamá dice que todo es su carga
mental».

## Para quién y cómo se ve

Quien la abre tiene un bebé en un brazo y medio minuto. Es una sola página que se lee de arriba
abajo, sin pestañas:

1. **Su nombre en grande y su edad.** El día que cumple meses la edad lo dice («Hoy cumple 7
   meses»), y el día que le toca una lista nueva, una línea. La cuenta atrás hasta la siguiente
   lista ya no sale: la lleva el título de la lista plegada («Lo que viene: a los 9 meses»).
2. **Dos cifras**: cuántas cosas ya sabe y cuántas quedan por aprender. Son botones: estrechan la
   lista a lo suyo y llevan a ella; un chip («Por aprender ✕») la devuelve entera.
3. **«¿A qué jugamos hoy?»**: un juego, con «Otro juego».
4. **«Para hoy»**: los recordatorios en una caja, las vacunas sin anotar en una línea, y un solo
   campo para añadir otro. La hora y «todos los días» salen al empezar a escribir.
5. **Una sola lista de su edad**, por áreas plegadas. Cada área dice cuántas lleva («1 de 3»), con
   un punto por línea, y se abre con un toque. Dentro, lo que ya hace va relleno, con un círculo
   marcado; lo demás es un círculo vacío. Debajo, la frase de los CDC y «Anotar algo nuevo», que
   lleva al panel.
6. Plegada, la lista de la edad siguiente. Al final, un consejo.

- **La primera versión iba en tres pestañas y no se entendía** (Santiago, 2026-12-25): dos de sus
  tres preguntas quedaban a un toque, tras una etiqueta y un número. Ahora nada está escondido
  salvo la lista de la edad siguiente.
- **La primera pantalla no pide nada.** Nombre, edad, las dos cifras y el juego caben en un móvil
  de 390x844 sin desplazar, y `e2e/dia-a-dia.spec.ts` lo mide.
- **Las cifras se mueven al marcar; las líneas no.** Una línea se queda donde está y cambia de
  lista al volver a estrecharla: si se fuera bajo el pulgar no se podría desmarcar tras un desliz.
- **«Por aprender» no es un veredicto**, y la lista lo dice bajo su título: «Sin marcar no quiere
  decir que no lo haga.» (Hasta el 26 de diciembre empezaba por «Toca lo que ya hace», que
  explicaba el control y se quitó.)
- **Se ha mirado.** Dos revisiones sobre capturas (claro, oscuro, móvil y escritorio) con la guía
  de diseño `impeccable`; lo que encontraron está corregido o anotado abajo.
- **Le habla de tú y en el español de aquí.** Los CDC escriben de usted y en español de América
  («voltea la cabeza», «en el piso», «jala»). Lo que se enseña es una adaptación de AdelIA, frase
  a frase y con el mismo sentido (`milestones_cdc_es.json`); la frase original de los CDC se
  guarda al lado y la página dice «adaptado por AdelIA» junto a la fuente.
- **Ninguna palabra dice quién lee.** Ni «bienvenida» ni «mamá»: la lee igual un padre.
- **Es la cuarta pestaña** desde el 26 de diciembre (`MENOS_LEER_2026-12.md`): bajo «Más» había
  que saber que estaba. También la abre el buscador (⌘K).

## Qué hace

1. **Dice qué edad tiene hoy** («4 meses y 12 días») y, cuando toca, qué lista le corresponde.
2. **Propone a qué jugar hoy.** Las ideas de los CDC para su edad se separan en dos
   (`CARE_IDEAS`, leídas una a una): las que son algo que hacer con el niño (cucú, boca abajo, un
   libro, una pelota) son juegos; las de comer, dormir, calmar, pantallas o cuidarse son consejos.
   El día de vida elige el primero; «Otro juego» recorre los demás.
3. **Lleva la lista de lo que hay que hacer hoy** (`services/reminders`). Cualquiera de los dos
   apunta «baño», «vitamina D a las 9:00» o «cita con la pediatra», de un día o de todos los
   días, y quien abre la pantalla lo ve y lo marca. Lo de un día sigue ahí hasta que alguien lo
   marca. Con hora y Telegram conectado llega al móvil a esa hora, una vez; sin Telegram está en
   la pantalla y la pantalla lo dice. En la misma lista salen las vacunas sin anotar, contadas
   como las cuenta Guardar.
4. **Enseña lo que ya sabe y lo que le queda**, con las listas de los CDC, para marcar.
5. **Guarda lo que se marca** como una anotación más: sale en Historial con una marca en vez de la
   hora (✓ se lleva las manos a la boca; «Ya lo hace:» queda para el lector de pantalla) y se va
   con la exportación, igual que los recordatorios.

Dos reglas de los recordatorios, las dos en código:

- **Una señal de alarma no se apunta.** El texto pasa por `clinical/red_flags` antes de guardarse:
  «no respira bien» se rechaza y la pantalla manda a Preguntar.
- **Agua antes de los 6 meses.** Un recordatorio que dice «agua» para un bebé de menos de 6 meses
  se guarda (puede ser el vaso de quien lo escribe) y lleva debajo la frase de los CDC: antes de
  los 6 meses, más o menos, solo leche materna o de fórmula. Es el único consejo que da.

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
- **El menú es de cuatro desde el 26 de diciembre.** La primera versión (rama `claude/educacion`)
  añadía una cuarta pestaña; la segunda (`claude/papas`) dejó el menú en tres y la puerta en una
  fila de «Más», al precio de que una pantalla de cada día quedara a dos toques y escondida. Con
  «se usa sin leer» (`MENOS_LEER_2026-12.md`) se paga el otro precio: la barra tiene cuatro
  pestañas, la nueva al final para que las otras tres sigan donde el pulgar las conoce.
- **La adaptación al español cambia las palabras, no lo que dicen.** Se quita el usted y lo que
  aquí suena de fuera; no se añade ni se quita ninguna frase. La nota que se guarda al marcar
  lleva la frase adaptada, que es la que leyó.

## Dónde está

| Pieza | Archivo |
|---|---|
| Listas e ideas | `apps/api/adelia/agent/data/milestones_cdc.json`, `milestones_cdc_es.json`, `milestones_cdc_fr.json` |
| Qué toca hoy y qué se guarda | `apps/api/adelia/services/daily.py` |
| Recordatorios | `apps/api/adelia/services/reminders.py`, bucle `_reminders_by_telegram` en `main.py` |
| `GET /daily`, `POST /daily/milestones`, `/daily/reminders` | `apps/api/adelia/routers/daily.py` |
| Migraciones | `apps/api/alembic/versions/0032_milestones.py`, `0033_reminders.py` |
| Pantalla | `apps/web/app/[locale]/dashboard/(paid)/dia-a-dia/page.tsx`, `components/daily-board.tsx` |
| Pruebas | `tests/test_daily.py`, `tests/test_milestones_data.py`, `tests/test_migration_milestones.py`, `tests/test_reminders.py`, `tests/test_migration_reminders.py`, `e2e/dia-a-dia.spec.ts` |

## Lo que no hace todavía

- **No hay dos cuentas sobre un mismo niño.** La carga se reparte hoy porque la lista está escrita
  y la ve quien entra, pero entra una sola cuenta: no se sabe quién marcó qué ni se asigna una
  tarea a uno de los dos. Hace falta invitar a la otra persona al perfil, que toca `Scope`.
- **El aviso solo va por Telegram**, y solo si el recordatorio tiene hora. No hay notificación de
  la app instalada (push), ni un mensaje diario con el juego del día.
- **No hay voz.** Ni lee en voz alta ni escucha. Tampoco analiza la voz o el llanto del bebé, que
  sería un juicio sobre el niño que nada aquí respalda.
- **No recuerda cosas por su cuenta.** Solo las vacunas sin anotar. Lo demás lo escribe un padre.
- **No lee lo que escribe.** «Ya se sienta sola» en Guardar no marca la línea.
- **Preguntar no sabe de hitos ni de recordatorios.**
- **No va más allá de los CDC.** Sueño, alimentación, límites o juego por edad saldrían del corpus
  (AEP, AEPap, UNICEF), que hoy solo se usa para contestar preguntas.
- **La demo de Lucía no la enseña.** La invitada tiene la pantalla; la landing no la nombra.

## Preguntas para Santiago

Las tres primeras se preguntaron el 21 de diciembre y no hubo respuesta; se eligió lo que va
marcado, y cambiar cualquiera es poco trabajo.

1. ¿A quién le habla? **A madres y padres por igual**, o sobre todo a los padres.
2. ¿Dónde vive? **Zona propia con la puerta en «Más»**, cuarta pestaña (está hecha en
   `claude/educacion`), o una app aparte con su portada. Resuelta el 26 de diciembre: cuarta
   pestaña.
3. ¿Los textos? **Adaptados a tú y al español de España**, o literales de los CDC.
4. Los avisos van por Telegram, que ya existía. ¿Hace falta además la notificación de la app
   instalada?
7. «Voz y entonaciones»: ¿que la app lea en voz alta y escuche, o el tono con que habla?
8. ¿Cada uno con su cuenta sobre el mismo niño, para ver quién hizo qué?
5. ¿Quién revisa el español adaptado y el francés?
6. Para un pediatra: ¿la frase bajo la lista cumplida está bien para España, o prefiere remitir a
   la revisión del niño sano que toque?
