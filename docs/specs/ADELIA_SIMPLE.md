# AdelIA simple (decisión de Santiago, 2026-11-21)

«Lo simple siempre es lo que gana.» AdelIA empieza por hacer una cosa bien: guardar todo lo
del bebé desde que nace y contestar desde ahí.

## Qué hace

1. **Guardar.** Un solo campo: escribe o dicta («ha tomado 120 ml», «pesa 6,2»), adjunta un
   archivo (informe, cartilla, foto) o graba la consulta. Todo queda fechado y del niño.
2. **Historial.** Todo en una línea de tiempo, desde el nacimiento.
3. **Preguntar.** Cualquier pregunta se busca primero en lo suyo (lo anotado, sus documentos,
   sus grabaciones), con la tendencia: tomas por día, sueño, fiebres, pañales, curva de peso.

Lo demás (corpus de evidencia, plan, banderas rojas) sigue igual por debajo: las banderas rojas
van siempre antes que todo y «¿es normal?» sigue pasando por fuentes.

Desde el 2026-12-21 hay además una zona aparte, que no es de salud sino de crianza: **Día a
día**. Una pantalla al día por niño, escrita para madres y padres, con lo que hace la mayoría a
su edad, una idea para hoy y lo que se marca. No está en el menú, que sigue siendo estos tres: su
puerta es la primera fila de «Más». Tiene su propia especificación: `docs/specs/DIA_A_DIA.md`.

## Lugar seguro (2026-11-24)

Lo mínimo que promete: lo que entra no se pierde y se puede sacar.

| Garantía | Cómo | Prueba |
|---|---|---|
| Lo que sube lo recupera tal cual, aunque la lectura falle | `GET /documents/{id}/file`, fuera del muro de pago; enlace «Abrir el archivo original» | `test_document_original.py`, `e2e/document-original.spec.ts` |
| Una grabación no se pierde si la pestaña se recarga, se cierra o el móvil la mata | Cada segundo de audio también en el dispositivo (`lib/consulta-draft.ts`) hasta que la subida responde 2xx | `e2e/consulta-record.spec.ts` («interrupted recording») |
| Una transcripción fallida no se pierde en silencio | La página dice hasta cuándo se guarda el audio (`audio_until`) y, si ya se borró, lo dice | `test_document_original.py`, `e2e/document-original.spec.ts` |
| Subida a medias no deja nada huérfano; un reinicio no deja nada «procesando» | Compensación del blob y reconciliación al arrancar (ya existían) | `test_documents_upload.py`, `test_document_reconciliation.py` |
| Lo que anota se ve, no solo se pregunta | Historial lista lo anotado, sus documentos y sus grabaciones por día (`GET /history`) | `test_history.py`, `e2e/historial.spec.ts` |

Límites, a propósito: el audio de la consulta no se descarga nunca; la DPIA lo guarda solo hasta
tener el texto (48 h; 7 días si falla). De la consulta queda la transcripción y el resumen.

Copias: el volcado diario de Postgres vive en el mismo servidor. Desde el 2026-11-24 hay además una
copia diaria fuera, cifrada con age antes de salir, en un repo privado de GitHub (base entera y
originales, nunca el audio de las consultas; 30 días): `scripts/adelia_backup.py`,
`docs/BACKUPS.md`. Probada de punta a punta contra GitHub con la base de pruebas (copia, descarga,
descifrado, restauración en una base temporal). Falta instalarla en el servidor: tarea de Santiago.

## Estado (2026-12-15)

Los cinco puntos del «Orden» están hechos en la rama `night/cc-fable` (encima de las PR #83 a #86),
con las correcciones de la revisión independiente del 15 de diciembre en un sexto grupo que se
fusiona con ellos y lo que Santiago decidió ese día sobre las 39 preguntas en un séptimo. Sin
fusionar y sin desplegar. La columna «Medido» es la primera pantalla de un
móvil de 390x844 (`apps/web/scripts/redesign/simple.shots.ts`): palabras que lee y controles que
puede tocar, antes y después. La barra de arriba y el menú se cuentan aparte.

| Pieza | Estado | Medido a 390 px |
|---|---|---|
| Anotar desde el panel (`record`, tarjeta de confirmación) | Hecho, en producción | |
| Subir archivos (OCR, extracción) y grabar consulta (Voxtral) | Hecho; la subida también desde el clip del campo | |
| Preguntar a lo anotado, con tendencia y gráfica (`agent/diary.py`) | Hecho (PR #83). Peso, talla y perímetro con su percentil OMS; todo lo cuenta el código | Respuesta a «¿Cuánto ha comido esta semana?»: 65 palabras, 5 controles |
| Historial con lo anotado | Hecho (PR #86): lo anotado, sus documentos y sus grabaciones por día, del niño elegido, mes a mes hasta el mes en que nació (`GET /history`). La primera vez lleva al campo de Guardar | 56 palabras y 6 controles → 50 y 3 |
| Datos del nacimiento | Hecho: peso, talla, perímetro y semanas en el alta (plegado, opcional); talla y perímetro como tipos; una revisión entera en una tarjeta; edad corregida en prematuros | Alta: 63 palabras y 5 controles → 52 y 6 (82 y 10 con «Datos al nacer» abierto) |
| Curvas OMS 0-24 meses | Hecho: peso, longitud (PR #85) y perímetro craneal, niños y niñas, con el método de la OMS (L, M y S de cada día de vida): el número es el suyo, no una aproximación | |
| Adjuntar y dictar desde el mismo campo | Hecho: clip para archivos y micro con Voxtral; el texto dictado no se envía solo y AdelIA no guarda el audio. El mismo micro en Modo Consulta | Panel: 104 palabras y 6 controles, igual antes y después |
| Menos superficie | Hecho: el menú es Guardar, Historial y Preguntar; lo demás bajo «Más» o apagado, sin borrar ninguna página. «Hoy» es una línea con lo pendiente y el detalle está en `/dashboard/hoy` | Guardar con siete vacunas sin anotar: 104 y 6 → 34 y 6 (93 y 5 antes de la línea). Barra y menú: 7 palabras y 7 elementos → 5 y 5 |
| Demo | Hecho: Lucía llega con una semana de anotaciones y la primera pregunta de la landing la contesta el código con su tendencia | Landing: 116 palabras y 11 controles → 115 y 11 (la primera sugerencia es más corta y la tercera entra en pantalla; el titular es otro y debajo dice que no sustituye a su pediatra) |

## Orden

1. Historial: lo anotado, sus documentos y sus grabaciones en una sola lista, por niño. Hecho (#86).
2. Desde el nacimiento: peso, talla, perímetro y semanas al nacer en el onboarding; anotar con
   fecha pasada («al nacer pesó 3,2»); talla y perímetro como tipos; tablas OMS completas. Hecho.
3. Un campo para todo: clip para archivos y micro con Voxtral en el campo del panel. Hecho.
4. Quitar antes de añadir: el menú se queda en Guardar, Historial y Preguntar; lo demás, bajo
   «Más» o apagado. Hecho. Desde el 26 de diciembre son cuatro: «Guardar» se llama «Anotar» y
   Día a día es la cuarta pestaña (`MENOS_LEER_2026-12.md`).
5. Demo: Lucía con una semana de anotaciones, para que «¿cuánto ha comido?» se vea en la landing.
   Hecho.

## Decisiones (14 y 15 de diciembre de 2026)

Tomadas sin poder preguntar, cada una con su porqué, salvo las de la última sección, que son de
Santiago. Lo que falta por decidir no está aquí: está en la lista de preguntas que acompaña a las PR.

### Desde el nacimiento

- **Los datos al nacer son anotaciones, no columnas del perfil.** Una anotación por medida, el día
  que nació, sin hora, con origen `profile`. Así la curva, «¿cuánto pesaba?» e Historial los leen
  con el código que ya lee todo lo demás, y entran solos en la exportación y en el borrado. Las
  semanas de gestación sí van en el perfil: no son una medida, cambian cómo se leen las otras.
- **Solo el crecimiento usa la edad corregida.** Si nació antes de la semana 37, sus percentiles
  se leen desde la fecha en que se la esperaba, hasta los 24 meses, y la respuesta lo dice. La
  regla de fiebre en menores de 3 meses y el resto de reglas clínicas siguen con la edad de
  calendario: son más prudentes así y no se ha tocado ninguna.
- **Antes de la fecha prevista de parto no hay percentil.** Las tablas de la OMS empiezan en el
  nacimiento a término; la herramienta explica por qué no da el número en vez de inventarlo.
- **«talla 68» sin unidad no es una longitud**: es una talla de ropa. Con «cm» o con «mide» sí.
- **«ha engordado 300 g» no es un peso.** Y el suelo del peso baja a 0,3 kg para que quepa un
  prematuro.
- **Perímetro craneal de las tablas de percentiles de la OMS** (cdn.who.int), la misma publicación
  que peso y longitud. Ni tablas z ni webs de terceros.
- **El percentil se calcula como lo calcula la OMS**: L, M y S del día exacto de vida, y la normal.
  La primera versión interpolaba en línea recta entre meses y entre las cinco líneas impresas, y se
  iba hasta 10 puntos cerca del nacimiento. La longitud llega al día 730: después la tabla de la
  OMS es de talla de pie, 0,7 cm menos, y nadie ha dicho cómo se midió.
- **«Edad corregida» va en cada percentil que la usa**, no en la línea: una curva que pasa de los
  dos años tiene de las dos clases.
- **Corregir la fecha de nacimiento mueve lo que midió al nacer**, lo del alta y lo que escribió
  ella («al nacer pesó 3,2 kg»), en la misma transacción. Una fecha futura no entra por ninguna
  ruta: dejaría al bebé sin edad y sin la regla de fiebre en menores de 3 meses.
- **En el alta va plegado y es opcional.** Quien tiene el informe del alta a mano lo abre; quien
  no, ve una línea. Se quitó la pista bajo la fecha, que repetía el subtítulo.

### Un campo para todo

- **El micro del panel es Voxtral, no el reconocimiento del navegador.** El del navegador enviaba
  su voz a un tercero que no figura en la política de privacidad y no existía en Firefox.
- **Lo dictado no se envía solo.** Aparece en el campo; ella lo lee, lo corrige y lo envía. Un
  número mal oído en una toma o en una fiebre se corrige antes de guardarse, no después.
- **El audio del dictado no se guarda en ningún sitio**: ni blob, ni fila, ni fichero temporal, ni
  log. Solo queda el texto que ella envía. El navegador para a los dos minutos y la API, que no
  se fía del navegador, rechaza más de 2 MB o de 150 segundos: lee la duración del propio audio.
- **Media hora de dictado al día por cuenta**, cinco minutos la invitada de la demo y dos horas
  entre todas las invitadas. Son unos diez céntimos por cuenta y día como mucho. La cuenta vive en
  memoria, no en `usage_counters`: esa tabla promete no saber de quién es cada llamada.
- **El campo sigue teniendo tres controles.** Vacío, el último es el micro; con texto, «Enviar».
  Un cuarto botón de 44 px cortaba la pista del campo a 360 px en los tres idiomas. El precio:
  para dictar hay que empezar con el campo vacío.
- **El clip usa la subida que ya existía**, al niño que tiene abierto, y lo dice en una línea
  sobre el campo con el enlace al documento. No hay una segunda bóveda ni un segundo flujo.

- **Un solo micro en la app con cuenta.** Modo Consulta usaba el del navegador; ahora usa el del
  panel (`hooks/use-voxtral-dictation.ts`). Sirve para que ella repita lo que le han dicho; grabar
  la visita sigue siendo otra pantalla, con su consentimiento. El de la demo pública se queda en el
  navegador, porque no hay cuenta y ese audio no debe llegar al servidor, y la política lo dice.
- **La política habla por cada uno.** AdelIA no guarda lo dictado y borra la consulta en 48 horas;
  Mistral, que transcribe las dos cosas, puede guardarlas hasta 30 días para vigilar abusos.

### Quitar antes de añadir

- **Preguntar es el panel en modo pregunta, no la página de chat.** Solo el agente del panel lee
  lo anotado y devuelve la tendencia; el chat no tiene esa capacidad.
- **Ruta propia (`/dashboard/preguntar`) y no un parámetro.** En esta versión de Next una
  navegación que solo cambia parámetros no siempre se confirma (vercel/next.js#83386, ya visto en
  los meses de Historial), y `?ask` ya es de la pregunta que llega de la landing.
- **La regla de «Más»: se queda lo que guarda algo suyo o hace algo por ella** (preparar la visita,
  Modo Consulta, cuestionario, importar, perfiles familiares, el chat anterior con sus
  conversaciones). Lo que solo consulta (genómica, ensayos, fármacos, códigos, valores de
  referencia) queda apagado: la página sigue respondiendo, sin ningún enlace que lleve a ella.
- **Nada se borró**: ni una página ni una clave de los catálogos. Recuperar una puerta es una línea.
- **Ajustes es el engranaje de la barra de arriba en todos los anchos.** Exportar y borrar los
  datos tienen que estar a un toque desde cualquier pantalla, y ya no hay pestaña de Ajustes.
- **Se quita el botón «Subir archivo» de la barra.** La puerta es el clip del campo. La página de
  subida sigue detrás de la tarjeta «Sube el último informe» de Historial, hasta el primero.
- **La pregunta de la landing se sigue contestando en Guardar (`/dashboard`).** El recorrido de la
  invitada no cambia.
- **Las preguntas de ejemplo viven en Preguntar**, las dos primeras sobre lo suyo. Guardar ya no
  lleva ninguna.
- **«my baby» y «mon bébé» se leen por regla** como pregunta sobre lo anotado. Antes iban al
  clasificador y, sin él, a las fuentes.
- **La etiqueta de las pestañas pasa de 10 a 12 px**: con tres hay sitio.

### Demo

- **La semana son los siete días anteriores a hoy, ninguno de hoy.** La respuesta es la misma a
  cualquier hora (a las 8 de la mañana no hay un último día con una sola toma) y «hoy» queda para
  lo que anote la visitante, que aparece encima de la semana de Lucía.
- **Seis tomas al día, la última a las 20:30.** La nota de sueño de las 21:30 sigue siendo la más
  reciente, que es la que enseña «Hoy con Lucía».
- **El total del día baja de 860 a 760 ml en cinco días**, que es de lo que habla la tercera
  sugerencia («Está comiendo menos»). Y un peso de 6,8 kg el día de la consulta grabada, para que
  «¿Cómo va su peso?» tenga dos puntos con los 6,4 kg del informe. Son valores verosímiles, no una
  pauta.
- **Las anotaciones no se le dan nunca a un modelo.** El expediente que lee el prompt de la demo
  sigue siendo el de antes. Con 42 tomas delante un modelo las sumaría, y las cuentas son del
  código.
- **La primera sugerencia de la landing pasa a ser «¿Cuánto ha comido esta semana?»**, la misma
  frase que ofrece Preguntar, en lugar de la pregunta del reflujo. Sustituye y no se añade: siguen
  siendo tres. La del reflujo queda como ejemplo por edad en Preguntar.
- **Sin espacio de invitada, la landing contesta lo mismo.** `/demo/ask` pasa la pregunta por el
  mismo grafo (banderas rojas primero) y le presta la lectura de las anotaciones: las mismas
  palabras y la misma tarjeta que ve la invitada, con un test que las compara.
- **Esa respuesta no gasta el presupuesto diario de la demo.** No llama a ningún modelo, así que
  no cuenta contra el techo y se sigue dando cuando el techo se ha alcanzado. Para que ninguna
  redacción sea una forma de saltarse el techo, el cobro pasó a cada paso que cuesta (búsqueda,
  traducción, redacción, clasificador): lo paga el primero al que se llegue.
- **Título propio: «Lo que hay anotado».** Una cuenta de sus notas no es «Tu plan» ni una respuesta
  de las fuentes, y no cita nada porque no se ha buscado nada.
- **Historial enseña cada toma en su línea, sin agrupar.** Es lo que verá una madre que anote toma
  a toma; agruparlas sería cambiar Historial, no la demo.
- **El eje de la gráfica cuenta tiempo real.** Al comparar las dos lecturas apareció una hora de
  diferencia entre una nota guardada y un peso de informe al cruzar el cambio de hora. Corregido.

### La revisión del 15 de diciembre

- **Un número no es fiebre si lleva centímetros detrás**, o si es el valor de perímetro craneal (o
  cefálico), PC, talla, mide o longitud y en todo el mensaje no hay ninguna palabra de fiebre. Todo
  lo demás dispara como antes: ante la duda, dispara. También «perímetro 38,5» a secas. Los nombres
  completos en inglés y en francés valen como los españoles desde la decisión 42.
- **Solo los nombres completos preguntan por el perímetro craneal** («¿se ha golpeado la cabeza?»
  no). Se conserva «périmètre crânien», que es como lo llama la propia app en francés.
- **Un peso por debajo de 1,5 kg solo vale en los primeros 60 días.** «Cerca del día en que nació»
  pedía un número y este es una elección, no una cifra clínica: deja sitio a un prematuro ingresado
  y fuera a «0,5 kg» de fruta de un niño de un año. Si nació antes de la semana 37, los 60 días
  cuentan desde la fecha prevista (decisión 43).
- **Un hijo que no existe es un error, nunca «toda la cuenta».** El chat contesta 404 como el panel,
  y un fallo de la base de datos no ensancha la lectura.
- **Una consulta recuperada sin su hijo pregunta de quién es.** No se sube nada hasta que lo elija;
  mientras, sigue en el dispositivo.
- **Sin niño por defecto se elige al nacido antes**, no al perfil creado antes, que puede ser «Mi
  perfil».
- **Con un solo hijo, los pesos de informes sin perfil vuelven a su curva.** Si hubo un hermano,
  aunque se haya borrado, se quedan fuera: pueden ser suyos.
- **Las copias se podan con el reloj de GitHub** y tres por noche como mucho. Si los dos relojes no
  coinciden se publica la copia y no se borra nada.

### Las 39 preguntas (decidido por Santiago el 15 de diciembre)

El número es el de la lista de preguntas. «Elegido al hacerlo» es lo que la decisión no decía y
hubo que resolver al escribir el código.

Se quedan como estaban:

- **1. Guardar y Preguntar son dos pantallas.** Cada una invita a una cosa; lo que se escriba se
  trata igual en las dos.
- **2. «¿Cuánto ha comido esta semana?» abre las sugerencias de la landing.** Enseña lo que AdelIA
  hace con lo anotado; las otras dos siguen siendo de las guías.
- **4. El chat anterior sigue bajo «Más».** Guarda las conversaciones de quien lo usó.
- **5. Ajustes es un engranaje**, con `aria-label` en los tres idiomas: quien no ve el icono oye su
  nombre. Ya lo tenía y tiene test.
- **9. Con texto escrito, en el sitio del micro está «Enviar».** Un cuarto botón corta la pista a
  360 px.
- **10. El dictado de la landing es el del navegador.** Sin cuenta, ese audio no debe llegar al
  servidor. La política y la DPIA lo dicen desde la revisión.
- **12. La ficha de Lucía en la landing no enseña la semana.** La respuesta sí, y la ficha sería más
  texto.
- **13. El eje de las barras empieza en cero.** Es el honesto; la bajada la dicen los números.
- **14. La pregunta sobre lo anotado no gasta el presupuesto de la demo.** No llama a un modelo.
- **15. La regla de fiebre usa la edad de calendario.** Es la que usan las guías, y cambiar un
  umbral clínico pide a un pediatra. **Pregunta para un pediatra:** en un prematuro de 4 meses con 2
  de edad corregida, ¿la regla de los menores de 3 meses debería mirar la corregida?
- **16. La talla y el perímetro de los informes no entran en la curva.** Para más adelante.
- **17. Un audio que sube ella es un documento suyo**: se queda y entra en las copias. Solo tiene
  fecha de borrado el de «Grabar la consulta».
- **20. Cerrar sesión no borra la consulta que quedó sin subir.** Es la única copia. Borrar la
  cuenta sí la borra.
- **22. Una consulta puede subirse dos veces** si la respuesta se pierde por el camino. Pide un
  identificador de subida: para más adelante.
- **39. No hay script para las e2e en local.** Basta con `docs/HANDOFF_CLAUDE_CODE.md`.

Se cambian, lo que ve la madre:

- **3. El titular dice lo que hace AdelIA y que es una IA**: «La IA que guarda todo lo de tu bebé
  desde que nació.» Debajo, que responde con lo suyo y con las guías, con la fuente, y que no
  sustituye a su pediatra. La primera versión de esta decisión («Todo lo de tu bebé, desde que
  nació, en un solo sitio.») quitó «IA», y con ella el aviso que el Reglamento europeo de IA (art.
  50) pide para quien habla con una: ni esa palabra ni la frase del pediatra salen de la primera
  pantalla, y `mother-first-page.spec.ts` lo exige. El título, la descripción y la imagen para
  compartir salen de las mismas frases. Elegido al hacerlo: en el móvil el titular baja a 26 px y,
  en inglés y en francés, la frase de debajo es más corta que la decidida. Con la entera el campo
  acababa en 394 y 388 px, y el tope es 380. La entera está en la descripción de la página.
- **3. La landing en francés trata de «tu» de principio a fin**, como la app. La única excepción es
  la respuesta citada de otro chatbot (`vsGptAnswer`), que son sus palabras.
- **6. La pestaña en francés es «Noter».** «Garder» suena a guardería.
- **7. Historial, la primera vez, lleva al campo de Guardar.** El primer día hay una toma o un peso,
  no un PDF. La tarjeta «Sube el último informe» no sale si el niño ya tiene algún documento, de
  cualquier mes; la invitada los tiene. Elegido al hacerlo: en su lugar sale la siguiente tarjeta de
  la rueda, no un hueco.
- **8. Los accesos directos de la app son los tres del menú**, con las mismas palabras.
- **11. «Hoy» es una línea en Guardar con lo pendiente y un enlace** («7 vacunas pendientes»,
  «Ver»). Siete dosis sin anotar eran ocho líneas de nombres encima del campo. Elegido al hacerlo:
  primero las vacunas y después el «No olvides» de su plan; la última medida no es algo pendiente y
  solo ocupa la línea si no hay nada más, como con Lucía. La línea dice lo primero, no un resumen de
  todo. El detalle es una página (`/dashboard/hoy`), con las dosis en lista por visita, y solo se
  llega desde esa línea. Cuenta dosis: las que no están anotadas, que pueden estar puestas.
- **21. El borrador de una grabación va por cuenta.** Otra cuenta en el mismo navegador no borra el
  de la primera ni lo ve. Elegido al hacerlo: a los 7 días se borra sea de quien sea, como antes.
- **23. Una consulta recuperada lleva la hora en que empezó a grabarse** (`recorded_at`), del reloj
  del dispositivo. Nunca futura ni anterior al nacimiento; si no vale, la de la subida. Elegido al
  hacerlo: solo se envía cuando la subida llega tarde, y sin fecha de nacimiento no se usa, porque
  no hay con qué comprobarla.
- **25. El aviso distingue «se cortó» de «la terminaste y no se subió».** A quien la terminó, lo
  primero le hace pensar que perdió una parte.

Se cambian, las cuentas y las fechas:

- **26. Un recuento no se suma a las tomas que cuenta.** El número del día es el mayor entre las
  tomas sueltas y el recuento más alto; los ml, la suma de las sueltas.
- **27. «Ayer» es solo ayer en Madrid.** Si no hay nada anotado, lo dice, en vez de contestar con
  hoy.
- **28. «Hace N días» y «hace N semanas», también con «que», son una fecha.** Elegido al hacerlo:
  «hace 3 días que tiene 38,5» sigue siendo de hoy, porque es una duración y no un día. Lo decide el
  verbo.
- **29. Una hora suelta es el momento pasado más reciente de sus dos lecturas**, también las 12.
  Elegido al hacerlo: «esta mañana a las 8» no es una hora suelta, manda la parte del día; y en un
  día nombrado la hora se queda como la escribió.
- **31. Lo que midió al nacer se anota una vez.** Repetirlo enseña «Ya está anotado». Elegido al
  hacerlo: un número distinto es una corrección; la tarjeta dice cuál había, y su sí cambia esa
  anotación en vez de crear otra.
- **33. Una anotación sin niño solo cuenta con un hijo único**, en todas las sumas, las curvas,
  «Hoy» y las vacunas pendientes (`Scope.where_counted`). Con hermanos no es de ninguno. Documentos
  e Historial no cambian: verla en una lista es mejor que no verla.
- **34. Una conversación es del niño de su primer turno.** Con otro niño empieza una nueva. Elegido
  al hacerlo: el modelo tampoco recibe lo hablado del primero al preguntar por el segundo.

Se cambian, lo que no se ve:

- **18. Las consultas antiguas reciben fecha de borrado al desplegar** (migración
  `0031_old_consultation_audio`): 48 horas si están transcritas, 7 días si no, desde que corre. Así
  se cumple la política sin tocar producción a mano. Volver atrás no devuelve un audio ya borrado, y
  la migración lo dice.
- **35. CI instala `age`**, para que los cuatro tests de copias corran allí. El lint sigue el
  último.
- **36. El monitor avisa si la copia ve originales que faltan**, una vez y otra si el número cambia.
  Contarlo en un registro que nadie lee no es un aviso.
- **37. La subida corta al pasar de 50 MB**, sin tener el archivo entero en memoria.
- **38. Las e2e no dejan nada en el equipo de quien las pasa.** `document-original.spec.ts` borra lo
  que crea, y las capturas van con los demás resultados (`test-results`): las de
  `guest-journey.spec.ts`, las de `today-card.spec.ts` y las de las cuatro specs antiguas que aún
  escribían en `~/dev/adelia-design`. `ask-helper.spec.ts` comprueba que ninguna vuelva a hacerlo.

Las cuatro que abrió el grupo 6, decididas al revisar este:

- **42. Los nombres completos del perímetro craneal en inglés y en francés se tratan como los
  españoles**: «head circumference», «périmètre crânien», «périmètre céphalique» y «tour de tête».
  «Head circumference 38.5» a un mes es una medida; mandar a urgencias por ella enseña a no hacer
  caso del aviso. «Perímetro 38,5» a secas sigue disparando, y cualquier palabra de fiebre en el
  mensaje también. Elegido al hacerlo: entre esas palabras entran las de calor en inglés y francés
  («hot», «warm», «burning», «chaud», «brûlant»), que en español ya estaban; y lo que el aviso deja
  de parar se anota como perímetro también en esos idiomas.
- **43. Un peso de menos de 1,5 kg vale los primeros 60 días, o hasta 60 días después de la fecha
  prevista si nació antes de la semana 37.** Un bebé de 28 semanas puede seguir por debajo el día 90
  y la unidad lo pesa a diario. Sin las semanas en el perfil se lee como nacido a término. Vale para
  la tarjeta, para su «Sí» y para los pesos de los informes.
- **44. El techo del dictado se queda en memoria.** Hay un solo proceso de la API, así que una
  memoria tiene la cuenta de todos, y lo dictado por cada cuenta no se escribe en ningún sitio. Un
  reinicio la pone a cero, y se acepta. `test_ratelimit.py` comprueba que la imagen arranca un solo
  proceso: con dos, cada uno daría su media hora.
- **45. `/profesionales` y la política dicen lo mismo del audio de una consulta**: se borra en
  cuanto se transcribe, como máximo a las 48 horas, y a los 7 días si la transcripción falla. Un
  test compara las dos páginas entre sí y con los plazos del código, en los tres idiomas.
